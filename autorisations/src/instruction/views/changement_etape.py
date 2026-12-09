from datetime import datetime
from functools import wraps
import logging
import os
from django.shortcuts import redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.urls import reverse
from django.db import transaction
from django.db.models import Q
from document_generation.services.tracking.queue import enabled as fiche_suivi_active
from document_generation.services import tracking_cycle
import smbclient
from autorisations.models.models_instruction import AvisManifSportive, Dossier, DossierManifSportive, DossierManifestationLiaison, EtapeDossier, EtatDossier, DossierAction, Action
from autorisations.models.models_utilisateurs import ContactExterne, DossierEnvoiActe, DossierIntermediaireSignature, DossierPublicationRAA, DossierRelecteurQualite, DossierSignataire, EmailOutbox, GroupeinstructeurInstructeur, Instructeur, DossierInstructeur, DossierValideur, TypeContactExterne
from DS.call_DS import accepter_dossier_ds, get_msg_DS, passer_en_instruction_ds,classer_sans_suite_ds, refuser_dossier_ds, repasser_en_instruction_ds
from autorisations import settings
from autorisations.models.models_avis import Avis, DossierAvis
from autorisations.utils.nas_fonctions import _normalize_unc_path, copier_dossier_smb, creer_dossier_sur_nas, ecrire_file_sur_nas, supprimer_dossier_smb_recursif
from declaration_manifestations.get_methods import ajouter_pj_avis, get_access_token, rendre_avis
from instruction.utils.dm import _get_contexte_dossier_dm, _soumettre_avis_dm, reception_charger_contexte_avis_dm, reception_lire_donnees_formulaire_avis_dm, reception_preparer_emplacements_dossier_dm, reception_rendre_avis_et_mettre_a_jour_dm, reception_traiter_fichier_avis_dm, reception_verifier_acces_et_fichiers_avis_dm, user_est_autorise_a_agir_reception_manif_sportive
from instruction.utils.avis_dm_utils import get_avis_dm_le_plus_recent
from instruction.utils.document_utils import (
    est_projet_acte_ou_rapport, get_type_acte,
    get_projets_work_manquants,
    get_projet_acte_source,
    normaliser_emplacement,
    reprendre_numero_projet_acte,
    numero_document, filtre_meme_acte, valider_reference_acte,
)
from instruction.utils.dossier_utils import enregistrer_motif_decision, get_dossier_or_redirect, redirect_error, safe_enregistrer_action, safe_update_etape, safe_update_etat, set_dossier_role
from instruction.utils.dossier_utils import get_actions_possibles
from instruction.templatetags.group_tags import est_autorise_a_changer_etape, est_concerne_par_le_dossier, peut_annuler_en_instruction_comme_receptionniste
from instruction.utils.files_utils import generate_unique_filename, sanitiser_nom_fichier, valider_fichiers_dm
from instruction.utils.utilisateurs_utils import envoyer_copie_document_par_mail, get_instructeur_or_redirect
from notifications.service import compute_dedupe_key, create_EmailOutbox, envoi_mail
from instruction.services.messagerie_service import envoyer_message_ds, prepare_temp_file, enregistrer_message_bdd
from django.views.decorators.http import require_POST
from django.utils import timezone
from autorisations.models.models_documents import Document, DocumentFormat, DocumentNature, DocumentStatut, DossierDocument, DossierManifSportiveDocument
from django.contrib import messages
from django.core.files.uploadedfile import SimpleUploadedFile
from pathlib import Path
from django.core.validators import validate_email
from django.core.exceptions import ValidationError

from synchronisation.utils.fichiers import get_nom_disponible



logger = logging.getLogger('ORM_DJANGO')
loggerDS = logging.getLogger("API_DS")


def _verifier_fichiers_generes_actes(request, dossier):
    # Import différé : le module de génération reste limité au développement.
    from django.conf import settings as django_settings
    if django_settings.ENVIRONMENT != 'dev':
        return None
    from django.db import DatabaseError
    from document_generation.services.files.act_file_guard import act_file_status, blocked_message
    from document_generation.services.files.act_integration import find_generated_act, replacement_candidate
    try:
        status = act_file_status(dossier)
        if not status['blocked'] and request is not None:
            report_filename = (request.POST.get('piece_jointe_rapport_ca_work') or '').strip()
            if report_filename:
                from document_generation.services.files.report_file_guard import validate_generated_report
                validate_generated_report(dossier, report_filename)
            request._generated_act = find_generated_act(dossier, request.POST.get('piece_jointe_work', ''), request.POST.get('nature_document'))
            from document_generation.services.files.manual_act import validate_transition
            request._manual_preparation = validate_transition(request, dossier)
            if request._manual_preparation is None and request._generated_act is None:
                raise ValidationError('Préparez d’abord un numéro dans « Préparer un projet d’acte », ou sélectionnez un fichier généré avec un numéro attribué, avant de déclarer le projet d’acte.')
            if request._generated_act is not None:
                previous = replacement_candidate(request._generated_act, dossier)
                if previous is not None and str(previous.pk) != request.POST.get('generated_act_replace_id', ''):
                    raise ValidationError('Confirmez explicitement le remplacement du projet précédent avant de poursuivre.')
    except ValidationError as exc:
        return redirect_error(request, ' '.join(exc.messages))
    except DatabaseError:
        logger.exception('Contrôle générations actes indisponible dossier=%s', dossier.numero)
        return redirect_error(request, 'Vérification de l’historique des générations impossible. Contactez l’administrateur.')
    if status['blocked']:
        return redirect_error(request, blocked_message(status))
    return None


def _integrer_fichier_acte_genere(dossier, filename, nature, statut, file_format, *, request=None):
    from django.conf import settings as django_settings
    if django_settings.ENVIRONMENT != 'dev':
        return None
    from document_generation.services.files.act_integration import integrate_generated_act
    generated = integrate_generated_act(dossier, filename, nature, statut, file_format,
        replace_document_id=request.POST.get('generated_act_replace_id') if request else None,
        user=request.user if request else None)
    if request is not None:
        from document_generation.services.files.manual_act import integrate_preparation
        return integrate_preparation(request, dossier, filename, nature, statut, file_format, generated=generated)
    return generated


def _deposer_acte_sur_dm(request, resultat_dm, document, fichier, root_folder):
    if not document.id_nature.autorise_dm:
        messages.info(request, "L’avis a été traité sur DM, mais ce type d’acte n’est pas autorisé au dépôt sur DM (configuration du back-office).")
        return None
    return reception_traiter_fichier_avis_dm(
        request, fichier=fichier, token=resultat_dm["token"] or get_access_token(),
        avis_id=resultat_dm["avis_id"], dossier_dm=resultat_dm["dossier_dm"],
        root_folder=root_folder, nouvel_emplacement=resultat_dm["dossier_dm"].emplacement,
        sous_dossier_cible="Annexes/Instruction/", nature_document=document.id_nature.nature,
        description_document="Acte envoyé sur Déclaration Manifestations.",
        message_erreur_metier="L’acte a été transmis sur DM. Contactez le support si besoin.",
        logger=logger, document_source=document,
    )


def bloquer_avancement_si_projet_work_manquant(view_func):
    """Bloque une action d'avancement avant tout effet de bord externe."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        dossier = Dossier.objects.filter(id_ds=request.POST.get("dossierId")).first()
        if dossier:
            projets_manquants = get_projets_work_manquants(dossier)
            if projets_manquants:
                titres = ", ".join(document.titre for document in projets_manquants)
                messages.error(
                    request,
                    "Impossible de faire avancer l’instruction : réassociez d’abord "
                    f"le ou les fichiers renommés dans Work ({titres}).",
                )
                return _redirect_instruction_dossier(dossier)
        return view_func(request, *args, **kwargs)

    return wrapper


@login_required
@require_POST
def reassocier_document_work(request):
    """Réassocie explicitement un projet renommé dans le répertoire Work."""
    dossier = get_object_or_404(Dossier, pk=request.POST.get("dossier_id"))
    document = get_object_or_404(
        Document.objects.select_related("id_nature", "id_format"),
        pk=request.POST.get("document_id"),
    )

    if not est_concerne_par_le_dossier(request.user, dossier):
        return JsonResponse(
            {"success": False, "error": "Vous n’êtes pas autorisé à modifier ce dossier."},
            status=403,
        )

    if not DossierDocument.objects.filter(
        id_dossier=dossier, id_document=document
    ).exists():
        return JsonResponse(
            {"success": False, "error": "Ce document n’appartient pas au dossier."},
            status=400,
        )

    if not est_projet_acte_ou_rapport(document):
        return JsonResponse(
            {"success": False, "error": "Ce type de document ne peut pas être réassocié."},
            status=400,
        )

    emplacement_work = normaliser_emplacement(f"{dossier.emplacement}/Work/")
    if normaliser_emplacement(document.emplacement) != emplacement_work:
        return JsonResponse(
            {"success": False, "error": "Ce document n’est pas enregistré dans Work."},
            status=400,
        )

    nom_fichier = (request.POST.get("nom_fichier") or "").strip()
    if (
        not nom_fichier
        or "/" in nom_fichier
        or "\\" in nom_fichier
        or Path(nom_fichier).name != nom_fichier
    ):
        return JsonResponse(
            {"success": False, "error": "Le fichier sélectionné est invalide."},
            status=400,
        )

    extension = Path(nom_fichier).suffix.lower().lstrip(".")
    if extension not in {"doc", "docx", "odt"}:
        return JsonResponse(
            {"success": False, "error": "Sélectionnez un document Word ou ODT."},
            status=400,
        )

    racine_nas = os.environ.get("NAS_ROOT", "")
    ancien_chemin = os.path.join(racine_nas, document.emplacement, document.titre).replace("\\", "/")
    nouveau_chemin = os.path.join(racine_nas, document.emplacement, nom_fichier).replace("\\", "/")

    if smbclient.path.exists(ancien_chemin):
        return JsonResponse(
            {"success": False, "error": "Le fichier d’origine existe encore dans Work."},
            status=409,
        )
    if not smbclient.path.isfile(nouveau_chemin):
        return JsonResponse(
            {"success": False, "error": "Le fichier sélectionné est introuvable dans Work."},
            status=400,
        )

    if DossierDocument.objects.filter(
        id_dossier=dossier,
        id_document__emplacement=document.emplacement,
        id_document__titre__iexact=nom_fichier,
    ).exclude(id_document=document).exists():
        return JsonResponse(
            {"success": False, "error": "Ce fichier est déjà associé à un autre document du dossier."},
            status=409,
        )

    document_format = DocumentFormat.objects.filter(format__iexact=extension).first()
    if document_format is None:
        return JsonResponse(
            {"success": False, "error": f"Le format .{extension} n’est pas configuré en BDD."},
            status=400,
        )

    ancien_titre = document.titre
    with transaction.atomic():
        document.titre = nom_fichier
        document.id_format = document_format
        document.save(update_fields=["titre", "id_format"])

    logger.info(
        "[DOSSIER %s] Projet %s réassocié de '%s' vers '%s' par %s.",
        dossier.numero,
        document.id,
        ancien_titre,
        nom_fichier,
        request.user,
    )
    return JsonResponse({"success": True, "titre": nom_fichier})


def _enregistrer_motif_decision_sans_bloquer(request, dossier, motivation, type_decision):
    """La décision externe reste acquise même si sa copie locale échoue."""
    if not (motivation or "").strip():
        return
    try:
        enregistrer_motif_decision(
            dossier,
            request.user.email,
            motivation,
            type_decision,
        )
    except Exception as exc:
        logger.error(
            f"[DOSSIER {dossier.numero}] Motif de décision '{type_decision}' "
            f"non enregistré localement : {exc}"
        )
        messages.warning(
            request,
            "La décision a bien été traitée, mais son motif n'a pas pu être affiché dans AGIDA.",
        )


def _redirect_instruction_dossier(dossier):
    return redirect(reverse("instruction_dossier", kwargs={"num_dossier": dossier.numero}))


def _source_numero_partagee(request, dossier, nature):
    if request.POST.get("projet_acte_identique") != "on":
        return None
    if not Instructeur.objects.filter(
        email__iexact=(request.user.email or "").strip()
    ).exists():
        raise ValidationError(
            "Vous devez disposer d’un profil instructeur pour utiliser le numéro d’un projet d’acte existant."
        )
    source_id = request.POST.get("projet_acte_source_id")
    if not source_id:
        raise ValidationError(
            "Sélectionnez un projet d’acte existant ou décochez l’option."
        )
    return get_projet_acte_source(source_id, dossier, nature=nature)


def _appliquer_numero_partage(request, dossier, document, nature, *, ancien_numero):
    source = _source_numero_partagee(request, dossier, nature)
    if source:
        reprendre_numero_projet_acte(
            document, source, dossier, request.user, ancien_numero=ancien_numero,
        )
    elif document and getattr(document.id_nature, "numerotation_manuelle", False) is True:
        reference = valider_reference_acte(request.POST.get("numero_reference"))
        partagee = document.numero_reference and document.numero_reference != reference and (
            document.id_document_reference_id or DossierDocument.objects.filter(
                filtre_meme_acte(document)).exclude(id_dossier=dossier).exists()
        )
        if partagee:
            raise ValidationError("Cette référence provient d’un autre dossier. Reprenez un autre projet ou créez un nouveau projet pour changer de référence.")
        document.numero_reference = reference
        document.save(update_fields=["numero_reference"])


def _verifier_reference_acte(request, nature):
    if getattr(request, '_manual_preparation', None) is not None:
        return None
    if getattr(request, '_generated_act', None) is not None:
        return None
    if getattr(nature, "numerotation_manuelle", False) is True and request.POST.get("projet_acte_identique") != "on":
        try:
            valider_reference_acte(request.POST.get("numero_reference"))
        except ValidationError as erreur:
            return redirect_error(request, erreur.message)
    return None


@require_POST
@login_required
def remplacer_numero_projet_acte(request):
    if not Instructeur.objects.filter(
        email__iexact=(request.user.email or "").strip()
    ).exists():
        logger.warning(
            f"[PROJET ACTE] User {request.user} sans profil instructeur a tenté "
            "d'utiliser le numéro d'un projet d'acte existant."
        )
        return redirect_error(
            request,
            "Vous devez disposer d’un profil instructeur pour utiliser le numéro d’un projet d’acte existant.",
        )

    dossier = get_object_or_404(Dossier, id=request.POST.get("dossier_id"))
    document = get_object_or_404(
        Document.objects.select_related("id_nature"),
        id=request.POST.get("document_id"),
    )
    if dossier.id_etape_dossier.etape not in {
        "Avis à envoyer",
        "En attente réponse d'avis",
        "À valider avant signature",
        "En relecture qualité",
        "En attente de signature",
    }:
        return redirect_error(
            request,
            "Le numéro du projet d’acte ne peut pas être remplacé à cette étape.",
        )
    if not DossierDocument.objects.filter(
        id_dossier=dossier,
        id_document=document,
    ).exists():
        return redirect_error(
            request,
            "Le projet d’acte n’appartient pas à ce dossier.",
        )
    if DossierDocument.objects.filter(
        filtre_meme_acte(document),
        id_document__id_statut__statut__in=[
            "À valider",
            "À relire",
            "À signer",
            "À envoyer",
            "Envoyé",
        ],
    ).exclude(id_dossier=dossier).exists():
        return redirect_error(
            request,
            "Ce projet d’acte est déjà utilisé par un ou plusieurs autres dossiers.",
        )
    try:
        source = get_projet_acte_source(
            request.POST.get("source_document_id"),
            dossier,
            nature=document.id_nature.nature,
        )
        reprendre_numero_projet_acte(
            document,
            source,
            dossier,
            request.user,
        )
    except ValidationError as exc:
        return redirect_error(request, f"❌ {exc.message}")
    except Exception:
        logger.exception("[DOSSIER %s] Échec du remplacement du numéro d’acte.", dossier.numero)
        return redirect_error(
            request,
            "Le numéro n’a pas pu être remplacé et historisé. Contactez le support.",
        )

    logger.info(
        f"[DOSSIER {dossier.numero}] Numéro du projet d'acte {document.id} "
        f"remplacé par {numero_document(source)} depuis le document {source.id} "
        f"par {request.user}."
    )
    messages.success(
        request,
        f"Le numéro du projet d’acte est maintenant {numero_document(source)}. "
        "Le fichier Word du dossier n’a pas été modifié.",
    )
    return _redirect_instruction_dossier(dossier)


def _archiver_justificatif_classement(
    dossier,
    fichier,
    format_obj,
    nature_obj,
    user,
    type_decision,
):
    """Archive sur le NAS le justificatif déjà transmis avec la décision DN."""
    prefixe_description = {
        "acceptation": "Justificatif de l'acceptation",
    }.get(type_decision, f"Justificatif du {type_decision}")
    anciens_justificatifs = [
        liaison.id_document
        for liaison in (
            DossierDocument.objects
            .filter(
                id_dossier=dossier,
                id_document__description__startswith=prefixe_description,
            )
            .select_related("id_document")
        )
    ]
    anciens_chemins = [
        os.path.join(os.getenv("NAS_ROOT", ""), document.emplacement, document.titre)
        for document in anciens_justificatifs
    ]

    repertoire_relatif = normaliser_emplacement(
        os.path.join(dossier.emplacement, "Annexes", "Decisions")
    )
    repertoire_absolu = os.path.join(os.getenv("NAS_ROOT", ""), repertoire_relatif)
    nom_fichier = sanitiser_nom_fichier(fichier.name) or "justificatif"
    _, chemin_absolu = generate_unique_filename(
        repertoire_absolu,
        repertoire_relatif,
        nom_fichier,
    )
    titre = os.path.basename(chemin_absolu)

    fichier.seek(0)
    if not ecrire_file_sur_nas(fichier, chemin_absolu):
        raise OSError("Le justificatif n'a pas pu être écrit sur le NAS.")

    try:
        with transaction.atomic():
            document = Document.objects.create(
                id_format=format_obj,
                id_nature=nature_obj,
                titre=titre,
                emplacement=repertoire_relatif,
                description=(
                    f"{prefixe_description} du dossier {dossier.numero}, "
                    f"ajouté par {user}"
                ),
            )
            DossierDocument.objects.create(id_dossier=dossier, id_document=document)
            if anciens_justificatifs:
                DossierDocument.objects.filter(
                    id_dossier=dossier,
                    id_document__in=anciens_justificatifs,
                ).delete()
                Document.objects.filter(
                    id__in=[ancien.id for ancien in anciens_justificatifs]
                ).delete()
    except Exception:
        try:
            if smbclient.path.exists(chemin_absolu):
                smbclient.remove(chemin_absolu)
        except Exception as cleanup_error:
            logger.warning(
                f"[DOSSIER {dossier.numero}] Impossible de supprimer le justificatif orphelin "
                f"{chemin_absolu} : {cleanup_error}"
            )
        raise

    for ancien_chemin in anciens_chemins:
        try:
            if smbclient.path.exists(ancien_chemin):
                smbclient.remove(ancien_chemin)
        except Exception as cleanup_error:
            logger.warning(
                f"[DOSSIER {dossier.numero}] Ancien justificatif non supprimé du NAS "
                f"{ancien_chemin} : {cleanup_error}"
            )


def _envoyer_annexes_decision_sur_ds(*, dossier, instructeur, annexes, user_email):
    """Envoie et archive chaque annexe comme un message distinct sur DN."""
    for annexe in annexes:
        chemin_temporaire = None
        body = "Annexe jointe avec l’acte."
        try:
            chemin_temporaire = prepare_temp_file(annexe)
            if not chemin_temporaire:
                return f"Impossible de préparer l’annexe « {annexe.name} » pour son envoi."

            result = envoyer_message_ds(
                dossier.id_ds,
                instructeur,
                body,
                annexe,
                annexe.content_type,
                chemin_temporaire,
                dossier.numero,
            )
            message_ds = (result or {}).get("data", {}).get("dossierEnvoyerMessage", {}).get("message")
            if not message_ds or not message_ds.get("id"):
                logger.error(
                    f"[DOSSIER {dossier.numero}] Échec de l'envoi de l'annexe de décision "
                    f"'{annexe.name}' sur Démarche Numérique : {result}"
                )
                return f"L’annexe « {annexe.name} » n’a pas pu être envoyée sur Démarche Numérique."

            message_id_ds = message_ds["id"]
            try:
                url_ds = get_msg_DS(int(dossier.numero), message_id_ds)
            except Exception as exc:
                logger.warning(
                    f"[DOSSIER {dossier.numero}] URL DN introuvable pour l'annexe "
                    f"'{annexe.name}' du message {message_id_ds} : {exc}"
                )
                url_ds = None

            enregistrer_message_bdd(
                dossier,
                user_email,
                body,
                annexe,
                id_ds=message_id_ds,
                url_ds=url_ds,
            )
        except Exception as exc:
            logger.error(
                f"[DOSSIER {dossier.numero}] Erreur lors de l'envoi ou de l'archivage "
                f"de l'annexe de décision '{annexe.name}' : {exc}"
            )
            return f"Erreur lors du traitement de l’annexe « {annexe.name} ». Contactez le support."
        finally:
            if chemin_temporaire and os.path.exists(chemin_temporaire):
                try:
                    os.remove(chemin_temporaire)
                except OSError as exc:
                    logger.warning(f"Impossible de supprimer le fichier temporaire {chemin_temporaire} : {exc}")

    return None


@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def passer_en_pre_instruction(request):

    # --- Récupération dossier ---
    dossier_id_ds = request.POST.get("dossierId")
    dossier, err = get_dossier_or_redirect(request, etape="PASSAGE PRE-INSTRUCTION", id_ds=dossier_id_ds)
    if err:
        return err

    
    # --- Vérification Instructeur ---
    instructeur_connecte, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Passage en pré-instruction")
    if err:
        return err


    # IDs des instructeurs affectés à ce dossier
    instructeurs_dossier_ids_qs = DossierInstructeur.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    if not instructeurs_dossier_ids_qs.exists():
        request.session["preinstruction_message"] = "Vous devez assigner un instructeur au dossier pour pouvoir le passer en pré-instruction."
        return redirect(reverse("preinstruction_dossier", kwargs={"numero": dossier.numero}))

    instructeurs_dossier_ids = set(instructeurs_dossier_ids_qs)

    # --- Vérification du groupe instructeur ---
    groupe = dossier.id_groupeinstructeur
    if not groupe:
        request.session["preinstruction_message"] = "Aucun groupe instructeur n’est défini pour ce dossier. Contactez le support."
        return redirect(reverse("preinstruction_dossier", kwargs={"numero": dossier.numero}))

    instructeurs_groupe_ids = set(
        GroupeinstructeurInstructeur.objects.filter(id_groupeinstructeur=groupe)
        .values_list("id_instructeur", flat=True)
    )

    # --- Vérification instructeur du groupe en cours associé au dossier ---
    intersection = instructeurs_dossier_ids & instructeurs_groupe_ids
    if not intersection:
        request.session["preinstruction_message"] = ("Le dossier n’est associé à aucun instructeur appartenant au groupe instructeur.")
        return redirect(reverse("preinstruction_dossier", kwargs={"numero": dossier.numero}))
    

    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "En pré-instruction", request, break_si_erreur=True)
    if err:
        return err
    

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur_connecte, action="Passage en pré-instruction", request=request)


    request.session.pop("preinstruction_message", None)
    return redirect(reverse("instruction_dossier", kwargs={"num_dossier": dossier.numero}))



@require_POST
@login_required
def demander_des_complements(request):

    numero = request.POST.get("numero_dossier")
    body = request.POST.get("body")
    fichier = request.FILES.get("piece_jointe")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, etape="DEMANDE DE COMPLÉMENTS", numero=numero)
    if err:
        return err


    # --- Vérification Instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Demande de compléments")
    if err:
        return err


    # --- Vérification données obligatoires ---
    if not body:
        logger.error(f"[DOSSIER {numero}] Demande de compléments par {request.user} : body manquant ")
        return redirect_error(request, f"Vous devez préciser votre demande de compléments. Contactez le support.")
    
    if not dossier.id_ds :
        logger.error(f"[DOSSIER {numero}] Demande de compléments par {request.user} : Le dossier n'a pas de id_ds. (id_ds = {dossier.id_ds})")
        return redirect_error(request, f"L'ID du dossier Démarche Numérique est introuvable. Contactez le support.")
    

    tmp_file_path = None
    try:
        if fichier:
            tmp_file_path = prepare_temp_file(fichier)
            result = envoyer_message_ds(dossier.id_ds, instructeur, body, fichier, fichier.content_type, tmp_file_path, numero, correction=True)
        else:
            result = envoyer_message_ds(dossier.id_ds, instructeur, body, num_dossier=numero, correction=True)

        # --- Vérification réponse DS ---
        if not result or "data" not in result or "dossierEnvoyerMessage" not in result["data"] :
            logger.error(f"[DOSSIER {numero}] Demande de compléments par {request.user} : Echec demande complément sur DS — Réponse API : {result}")
            return redirect_error(request, f"Échec de la demande de compléments sur Démarche Numérique. Contactez le support.")
        

        if result.get("data"):
            id_ds_msg = result["data"]["dossierEnvoyerMessage"]["message"]["id"]
            try:
                url_ds = get_msg_DS(int(numero), id_ds_msg) if fichier else None
            except Exception as e:
                logger.warning(f"[DOSSIER {numero}] Demande de compléments par {request.user} : Impossible de récupérer l’URL DS du message {id_ds_msg} (on continue quand même) : {e}")


             # --- Enregistrement du message en BDD ---
            try:
                enregistrer_message_bdd(dossier, request.user.email, body, fichier, id_ds=id_ds_msg, url_ds=url_ds)
            except Exception as e:
                logger.error(f"[DOSSIER {numero}] Demande de compléments par {request.user} : Erreur lors de l’enregistrement du message en base : {e}")
                return redirect_error(request, f"Erreur lors de l’enregistrement du message en base. Contactez le support.")

            
            # --- Mise à jour Étape ---
            safe_update_etape(dossier, "En attente de compléments", request, break_si_erreur=False) # On continue si Erreur

            # --- Mise à jour État ---
            safe_update_etat(dossier, "en_construction", request, break_si_erreur=False) # On continue si Erreur
           
            # --- Enregistrer Action ---
            safe_enregistrer_action(dossier, instructeur, action="Demande de compléments", request=request)

    finally:
        # --- Nettoyage fichier temporaire ---
        if tmp_file_path and os.path.exists(tmp_file_path):
            os.remove(tmp_file_path)

    return redirect(reverse('instruction_dossier_messagerie', args=[dossier.numero]))



@require_POST
@login_required
def dossier_non_soumis_a_autorisation(request):
    """
    Classe un Dossier comme 'Non soumis à autorisation'
    """

    dossier_id_ds = request.POST.get("dossierId")
    motivation = request.POST.get("motivation", "").strip()
    justificatif = request.FILES.get("justificatif")
    format_justificatif = None
    nature_justificatif = None


    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, etape="NON SOUMIS À AUTO", id_ds=dossier_id_ds)
    if err:
        return err
    

    # --- Motivation requise ---
    if not motivation and dossier.present_sur_ds :
        logger.warning(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} : Justification manquante.")
        return redirect_error(request, f"Une justification est requise pour classer le dossier comme 'Non soumis à autorisation'.")

    if justificatif and dossier.present_sur_ds:
        if justificatif.size > 10 * 1024 * 1024:
            return redirect_error(
                request,
                "Le justificatif dépasse la taille maximale autorisée de 10 Mo.",
            )

        extension = os.path.splitext(justificatif.name)[1].lstrip(".").lower()
        format_justificatif = DocumentFormat.objects.filter(format__iexact=extension).first()
        if not format_justificatif:
            return redirect_error(
                request,
                f"Le format du justificatif « {extension or 'sans extension'} » n'est pas reconnu.",
            )

        nature_justificatif = DocumentNature.objects.filter(
            nature__iexact="Annexe instructeur"
        ).first()
        if not nature_justificatif:
            logger.error(
                f"[DOSSIER {dossier.numero}] Nature 'Annexe instructeur' introuvable "
                "pour archiver le justificatif du classement sans suite."
            )
            return redirect_error(
                request,
                "Impossible de préparer l'archivage du justificatif. Contactez le support.",
            )
    

    # --- Vérification Instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Classer comme 'Non soumis à autorisation'")
    if err:
        return err



    # ==========================================
    # --- Actions côté Démarche Numérique ---
    # ==========================================
    if dossier.present_sur_ds :

        # --- PASSAGE EN INSTRUCTION SUR DS ---
        # Si Etat Dossier en construction + Etape Dossier en pré-instruction ou à affecter
        if dossier.id_etat_dossier.nom == "en_construction" and dossier.id_etape_dossier.etape in ["En pré-instruction", "À affecter"]:
            result = passer_en_instruction_ds(dossier.id_ds, instructeur)
            if not result.get("success"):
                logger.error(f"[DOSSIER {dossier.numero}] Erreur lors du passage en instruction DS par {request.user} : {result.get('message')}")
                return redirect_error(request, f"Erreur lors du passage en instruction sur Démarche Numérique. Contactez le support.")


        # --- CLASSEMENT SANS SUITE SUR DS ---
        result = classer_sans_suite_ds(
            dossier.id_ds,
            instructeur,
            motivation,
            justificatif,
        )
        if not result.get("success"):
            logger.error(f"[DOSSIER {dossier.numero}] Échec du classement sans suite DS par {request.user} : {result.get('message')}")
            return redirect_error(request, f"Erreur lors du classement sans suite sur Démarche Numérique. Contactez le support.")

        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "non_soumis"
        )

        if justificatif:
            try:
                _archiver_justificatif_classement(
                    dossier,
                    justificatif,
                    format_justificatif,
                    nature_justificatif,
                    request.user,
                    type_decision="classement sans suite",
                )
            except Exception as e:
                logger.error(
                    f"[DOSSIER {dossier.numero}] Le classement sans suite a réussi sur DN, "
                    f"mais son justificatif n'a pas pu être archivé localement : {e}"
                )
                messages.warning(
                    request,
                    "Le dossier a été classé sans suite sur Démarche Numérique, mais le "
                    "justificatif n'a pas pu être archivé sur la page du dossier.",
                )


    # ========================
    # --- Actions côté BDD ---
    # ========================

    # --- Mise à jour Étape ---
    safe_update_etape(dossier, "Non soumis à autorisation", request, break_si_erreur=False) # On continue si Erreur
    
    # --- Mise à jour État ---
    if dossier.present_sur_ds :
        safe_update_etat(dossier, "sans_suite", request, break_si_erreur=False) # On continue si Erreur

    # Maj Date Fin Instruction
    try:
        dossier.date_fin_instruction = timezone.now()
        dossier.save()
    except Exception as e:
        logger.warning(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} - Erreur MAJ date_fin_instruction à {timezone.now()} : {e}")
        # on continue

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, action="Classé sans suite", request=request)
    if not dossier.present_sur_ds:
        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "non_soumis"
        )



    # ==============================================
    # --- DOSSIER DECLARATION MANIFESTATIONS LIÉ --- 
    # ==============================================
    try :
        """
        if dossier.id_demarche.type.lower() == 'manifestations sportives':
            # Vérification si liaison existante
            liaison_dossDN = DossierManifestationLiaison.objects.filter(id_dossier=dossier).first()

            if liaison_dossDN :
                dossier_dm_id = liaison_dossDN.id_dossier_manif.id

                # Récupération du dossier DM
                dossier_dm = DossierManifSportive.objects.filter(id=dossier_dm_id).first()
                if not dossier_dm:
                    logger.error(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} - "
                                f"Dossier Déclaration Manifestations (id={dossier_dm_id}) introuvable en base.")
                    return redirect_error(request, "Le dossier a bien été classé comme non soumis introuvable sur Démarche Numérique, "
                                "mais un problème est survenu lors du classement sur Déclaration Manifestations. Contactez le support.")
                
                num_dossier_dm = dossier_dm.numero_dossier_declaration_manifestations

                # Récupération de l'avis associé
                avis_dm = get_avis_dm_le_plus_recent(dossier_dm)
                if not avis_dm:
                    logger.error(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} - "
                                f"Aucun Avis DM associé au Dossier DM {num_dossier_dm}.")

                    return redirect_error(request, "Le dossier a bien été classé comme non soumis sur Démarche Numérique, "
                                f"mais l'avis n'a pas pu être rendu sur Déclaration Manifestations pour le dossier n° {num_dossier_dm} (aucun avis associé en base). Contactez le support.")
        
                avis_id = avis_dm.id_avis_manif_sportive


                if avis_dm.date_reponse :
                    # ------------------
                    # AVIS DM DEJA RENDU
                    # ------------------
                    logger.warning(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} - "
                                   f"Avis (avis_id={avis_id}) déjà soumis sur DM.")
                    
                    messages.info(request, f"Aucun changement sur Déclaration Manifestations, un avis '{avis_dm.reponse_avis}' a déjà été rendu.")
                    
                    if not dossier_dm.archive :
                        dossier_dm.archive = True
                        dossier_dm.save(update_fields=["archive"])
                
                else :
                    # -------------------------------------
                    # CLASSER LE DOSSIER COMME NON CONCERNÉ
                    # -------------------------------------
                    # Récupération du token API
                    token = get_access_token()
                    
                    if not motivation :
                        motivation = ""

                    # 0-None, 1-favorable, 2-défavorable, 3-non concerné  (lève exception si erreur)
                    response_avis = rendre_avis(token, avis_id, 3, motivation)
                    logger.info(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} - "
                                f"Avis 'non concerné' soumis avec succès sur DM (avis_id={avis_id}). Réponse API : {response_avis}")

                    # ------------------
                    # MAJ Avis DM en BDD
                    # ------------------
                    avis_dm.date_reponse = timezone.now()
                    avis_dm.reponse_avis = "non concerné"
                    avis_dm.prescriptions = motivation
                    avis_dm.save(update_fields=["date_reponse", "prescriptions", "reponse_avis"])
                    logger.info(f"Avis DM {avis_id} mis à jour en base.")

                    # ---------------------
                    # MAJ Dossier DM en BDD
                    # ---------------------
                    etape_cible = EtapeDossier.objects.get(etape="Non soumis à autorisation")
                    dossier_dm.archive = True
                    dossier_dm.id_etape = etape_cible
                    dossier_dm.save(update_fields=["archive", "id_etape"])
                    logger.info(f"Dossier DM {num_dossier_dm} mis à jour en base (etape : {etape_cible.etape}, archive : True)")
        """

        # ----------------------------------
        # Récupération Dossier DM et Avis DM
        # ----------------------------------
        contexte_dm, erreur = _get_contexte_dossier_dm(
            dossier=dossier,
            request=request,
            logger=logger,
            action_log="Classement comme 'Non soumis à autorisation'",
            message_succes_dn="Le dossier a bien été classé comme non soumis sur Démarche Numérique",
            message_erreur_dm="une erreur est survenue lors du classement sur Déclaration Manifestations",
        )
        if erreur:
            return erreur

        # -------------------------------------
        # Rendre l'avis sur DM + maj de la base
        # -------------------------------------
        
        if contexte_dm:
            resultat_dm, erreur = _soumettre_avis_dm(
                dossier=dossier,
                request=request,
                logger=logger,
                action_log="Classement comme 'Non soumis à autorisation'",
                message_succes_dn="Le dossier a bien été classé comme non soumis sur Démarche Numérique",
                contexte_dm=contexte_dm,
                code_avis_dm=3,  # 0-None, 1-favorable, 2-défavorable, 3-non concerné
                libelle_avis_dm="non concerné",
                etape_cible_label="Non soumis à autorisation",
                motivation=motivation,
            )
            if erreur:
                return erreur


    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Classement comme 'Non soumis à autorisation' par {request.user} - "
                                f"Erreur lors de la soumission de l'avis en 'non concerné' sur Déclaration Manifestations : {e}")
        
        return redirect_error(request, "Le dossier a bien été classé comme non soumis sur Démarche Numérique, mais une erreur est survenue lors de la "
                                "soumission de l'avis sur Déclaration Manifestations. Contactez le support.")
        

    return redirect(reverse('instruction_dossier', kwargs={'num_dossier': dossier.numero}))



"""
@require_POST
@login_required
def refuse_le_dossier(request):

    dossier_id_ds = request.POST.get("dossierId")
    motivation = request.POST.get("motivation", "").strip()

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, etape="REFUS DOSSIER", id_ds=dossier_id_ds)
    if err:
        return err

    # --- Vérification Instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Refuser le dossier")
    if err:
        return err
    
    
    # --- Vérification justification ---
    # if not motivation and dossier.present_sur_ds:
    #     logger.warning(f"[DOSSIER {dossier.numero}] User {request.user} a tenté de refuser le dossier sans justification.")
    #     return redirect_error(request, f"Une justification est requise pour refuser le dossier.")
    

    # ==========================================
    # --- Actions côté Démarche Numérique ---
    # ==========================================
    if dossier.present_sur_ds :

        # Si l'étape est 'En pré-instruction' et l'état 'en_construction' --> passer l'état à en_instruction
        if dossier.id_etat_dossier.nom == 'en_construction' and dossier.id_etape_dossier.etape == 'En pré-instruction' :

            # Passage en instruction sur DS
            result = passer_en_instruction_ds(dossier.id_ds, instructeur)
            if not result.get("success"):
                logger.error(f"[DOSSIER {dossier.numero}] Erreur lors du passage en instruction DS par {request.user} : {result.get('message')}")
                return redirect_error(request, f"Erreur lors du passage en instruction sur Démarche Numérique. Contactez le support.")

        # Refus du dossier sur DS
        result = refuser_dossier_ds(dossier.id_ds, instructeur, motivation)
        if not result.get("success"):
            logger.error(f"[DOSSIER {dossier.numero}] Échec du refus DS : {result.get('message')}")
            return redirect_error(request, f"Erreur lors du refus sur Démarche Numérique. Contactez le support.")


    # ========================
    # --- Actions côté BDD ---
    # ========================

    # --- Mise à jour Étape ---
    safe_update_etape(dossier, "Refusé", request, break_si_erreur=False) # On continue si Erreur

    # --- Mise à jour État ---
    if dossier.present_sur_ds :
        safe_update_etat(dossier, "refuse", request, break_si_erreur=False) # On continue si Erreur

    # Maj Date Fin Instruction
    try:
        dossier.date_fin_instruction = timezone.now()
        dossier.save()
    except Exception as e:
        logger.warning(f"[DOSSIER {dossier.numero}] Refus par {request.user} - Erreur MAJ date_fin_instruction à {timezone.now()} : {e}")
        # on continue

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, action="Classé comme refusé", request=request)
    

    return redirect(reverse('instruction_dossier', kwargs={'num_dossier': dossier.numero}))

"""



@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def passer_en_instruction(request):

    dossier_id_ds = request.POST.get("dossierId")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "PASSAGE EN INSTRUCTION", id_ds=dossier_id_ds)
    if err: 
        return err

    # --- Vérification instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Passage en instruction")
    if err: 
        return err

    # etat_actuel_dossier = get_object_or_404(EtatDossier, id=dossier.id_etat_dossier_id)
    

    # Passage en instruction sur DS
    if dossier.present_sur_ds and dossier.id_etat_dossier.nom.lower() != "en_instruction" :
        result = passer_en_instruction_ds(dossier.id_ds, instructeur)

        if not result.get("success"):
                logger.error(f"[DOSSIER {dossier.numero}] Erreur lors du passage en instruction DS par {request.user} : {result.get('message')}")
                return redirect_error(request, f"Erreur lors du passage en instruction sur Démarche Numérique. Contactez le support.")
        

    # --- Mise à jour Étape ---
    safe_update_etape(dossier, "En instruction", request, break_si_erreur=False) # On continue si Erreur

    # --- Mise à jour État ---
    safe_update_etat(dossier, "en_instruction", request, break_si_erreur=False) # On continue si Erreur

    
    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, action="Passage en instruction", request=request)


    # Maj Date Fin Instruction
    try:
        dossier.date_debut_instruction = timezone.now()
        dossier.save()
    except Exception as e:
        logger.warning(f"[DOSSIER {dossier.numero}] Passage en Instruction par {request.user} Erreur MAJ date_debut_instruction à {timezone.now()} : {e}")

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
def faire_valider_une_demande_d_avis(request):

    dossier_id_ds = request.POST.get("dossierId")
    nature = request.POST.get("nature_document")
    validant = request.POST.get("choix-validant") #Objet Instructeur
    # fichier = request.FILES.get("piece_jointe")
    nom_fichier = (request.POST.get("piece_jointe_work") or "").strip()
    nom_fichier_rapport_ca = (request.POST.get("piece_jointe_rapport_ca_work") or "").strip()
    ids_selectionnes = request.POST.getlist("avis_selectionnes")
    
    # ========================
    # ---   VERIFICATION   ---
    # ========================
    if not dossier_id_ds :
        return redirect_error(request, "❌ L'id du dossier est manquant. Contactez le support.")
    
    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "VALIDATION AVANT DEMANDE AVIS", id_ds=dossier_id_ds)
    if err: 
        return err
    
    if not nature :
        return redirect_error(request, "❌ La nature du projet d'acte est manquante. Contactez le support.")

    else :
        # --- Récupération nature ---
        nature_obj = get_type_acte(nature, nouveau=True)
        if not nature_obj:
            logger.error(f"[DOSSIER {dossier.numero}] User {request.user} : Aucune nature Document trouvée pour '{nature}'")
            return redirect_error(request, f"❌ Le nature de document '{nature}' n'a pas été trouvée en base. Contactez le support.")
    
    if not nom_fichier :
        return redirect_error(request, "❌ Le projet d'acte n'a pas été sélectionné.")
    if nature_obj.rapport_ca_obligatoire and nom_fichier == nom_fichier_rapport_ca:
        return redirect_error(request, "❌ Le projet d’acte et le rapport CA doivent être deux documents différents.")

    # Rapport CA obligatoire pour une Délibération CA
    if nature_obj.rapport_ca_obligatoire and not nom_fichier_rapport_ca:
        return redirect_error(request, "❌ Le projet de rapport du CA n'a pas été sélectionné.")
    
    else :

        # --- Extension ---
        extension = Path(nom_fichier).suffix.lower()
        if extension not in {".doc", ".docx", ".odt"} :
            return redirect_error(request, f"❌ Le fichier joint doit etre .doc ou .docx ou .odt --> Type de fichier non autorisé : {extension}.")
        
        # --- Récupération format ---
        format_obj = DocumentFormat.objects.filter(format=extension.lstrip('.')).first()
        if not format_obj:
            logger.error(f"[DOSSIER {dossier.numero}] User {request.user} : Aucun format Document trouvé pour '{extension}'")
            return redirect_error(request, f"❌ Le format de document '{extension}' n'a pas été trouvé en base. Contactez le support.")
        
        

        # --- Récupération statut ---
        statut_obj = DocumentStatut.objects.filter(statut="À valider").first()
        if not statut_obj:
            logger.error(f"[DOSSIER {dossier.numero}] User {request.user} : Statut 'À valider' introuvable dans DocumentStatut")
            return redirect_error(request, "❌ Le statut 'À valider' n'a pas été trouvé en base. Contactez le support.")

    if not validant :
        return redirect_error(request, "❌ Envoi pour validation avant demande d'avis : Aucun validant sélectionné.")

    else :
        # --- Récupération validant ---
        validant_obj = Instructeur.objects.filter(id=validant).first()
        if not validant_obj:
            logger.error(f"[DOSSIER {dossier.numero}] User {request.user} : Aucun validant trouvé avec l'id : {validant}")
            return redirect_error(request, "❌ Le validant n'a pas été trouvé en base. Contactez le support.")
    
    if not ids_selectionnes :
        return redirect_error(request, "❌ Aucun avis sélectionné. Contactez le support.")
    

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Envoi pour validation avant demande d'avis")
    if err: 
        return err

    erreur_generation = _verifier_fichiers_generes_actes(request, dossier)
    if erreur_generation is not None:
        return erreur_generation

    erreur_reference = _verifier_reference_acte(request, nature_obj)
    if erreur_reference is not None:
        return erreur_reference
    

    avis_selectionnes = Avis.objects.filter(id__in=ids_selectionnes)
    if not avis_selectionnes:
        logger.error(f"[DOSSIER {dossier.numero}] Faire valider une demande d'avis (User {request.user}) - Aucun avis trouvé avec les id : {ids_selectionnes}")
        return redirect_error(request, f"❌ Aucun avis trouvé avec les id : {ids_selectionnes}. Contactez le support.")
       

    # Vérification que le file sélectionné est bien dans le sous dossier Work
    dossier_path = os.path.join(dossier.emplacement, "Work/").replace("\\", "/")
    full_path = os.path.join(os.environ.get("NAS_ROOT"), dossier_path)
    creer_dossier_sur_nas(full_path)
    filepath = os.path.join(full_path, nom_fichier)

    if not smbclient.path.exists(filepath):
        return redirect_error(request, f"❌ Le projet d’acte doit être placé dans le sous-dossier 'Work' du dossier concerné.")
    

    # ========================
    # --- Mise à jour Avis ---
    # ========================
    for avis in avis_selectionnes:
        avis.statut = "À valider"
        avis.save()


    # =======================
    # --- Ajout validant ---
    # =======================
    try:
        # Suppression des valideurs du dossier (si existants)
        deleted_count, _ = DossierValideur.objects.filter(id_dossier=dossier).delete()
        if deleted_count > 0:
            logger.info(f"[DOSSIER {dossier.numero}] {deleted_count} validant(s) existant(s) supprimé(s) du dossier.")
        
        DossierValideur.objects.get_or_create(id_dossier=dossier, id_instructeur=validant_obj)
        logger.info(f"[DOSSIER {dossier.numero}] Validant·e {validant_obj} ajouté·e.")

    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Erreur lors de l'affectation du validant·e {validant} : {e}")


    # ==============================
    # --- Create Document en BDD ---
    # ==============================
    try:
        
        with transaction.atomic():
            doc = _integrer_fichier_acte_genere(dossier, nom_fichier, nature_obj, statut_obj, format_obj, request=request)
            if doc is None:
                doc, created = Document.objects.get_or_create(
                    emplacement=dossier_path, titre=nom_fichier,
                    defaults={
                        "id_format": format_obj,
                        "id_nature": nature_obj,
                        "id_statut": statut_obj,
                        "description": f"{nature_obj.nature} du dossier {dossier.numero}",
                    },
                )
                # Ne pas historiser le numéro intermédiaire généré par doc.save().
                ancien_numero = None if created else numero_document(doc)
                if created:
                    DossierDocument.objects.create(id_dossier=dossier, id_document=doc)
                    logger.info(f"[DOSSIER {dossier.numero}] Document {nature_obj.nature} {nom_fichier} créé en base par {request.user}.")
                else:
                    doc.id_statut = statut_obj
                    doc.id_nature = nature_obj
                    doc.id_format = format_obj
                    doc.description = f"{nature_obj.nature} du dossier {dossier.numero}"
                    doc.numero = None
                    doc.save()
                    logger.warning(f"[DOSSIER {dossier.numero}] User {request.user}, Document {nature_obj.nature} {nom_fichier} déjà existant en base – aucune création")
                _appliquer_numero_partage(request, dossier, doc, nature, ancien_numero=ancien_numero)

    except ValidationError as e:
        return redirect_error(request, f"❌ {e.message}")
    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Erreur lors du changement d'étape 'Faire valider une demande d'avis' par {request.user} - Erreur lors de la création ou de la MAJ du Document {nom_fichier} en base : {e}")
        return redirect_error(
            request,
            "❌ Le projet d’acte n’a pas pu être enregistré. "
            "Le dossier n’a pas été envoyé pour validation.",
        )
    

    ########################
    # Projet rapport CA
    ########################
    if nature_obj.rapport_ca_obligatoire:

        extension_rapport = Path(nom_fichier_rapport_ca).suffix.lower()
        if extension_rapport not in {".doc", ".docx", ".odt"}:
            return redirect_error(request, f"❌ Le projet de rapport du CA doit être .doc ou .docx ou .odt --> Type de fichier non autorisé : {extension_rapport}.")

        filepath_rapport = os.path.join(full_path, nom_fichier_rapport_ca)
        if not smbclient.path.exists(filepath_rapport):
            return redirect_error(request, "❌ Le projet de rapport du CA doit être placé dans le sous-dossier 'Work' du dossier concerné.")

        try:
            nature_rapport_obj = DocumentNature.objects.filter(nature="Projet Rapport CA").first()
            if not nature_rapport_obj:
                return redirect_error(request,"❌ Nature 'Projet Rapport CA' introuvable en base. Contactez le support.")

            format_rapport_obj = DocumentFormat.objects.filter(format=extension_rapport.lstrip('.')).first()
            if not format_rapport_obj:
                return redirect_error(request, f"❌ Le format '{extension_rapport}' n'a pas été trouvé en base. Contactez le support.")

            doc_rapport, created = Document.objects.get_or_create(
                emplacement=dossier_path,
                titre=nom_fichier_rapport_ca,
                defaults={
                    "id_format": format_rapport_obj,
                    "id_nature": nature_rapport_obj,
                    "id_statut": statut_obj,
                    "description": f"{nature_rapport_obj.nature} du dossier {dossier.numero}",
                }
            )

            if created:
                DossierDocument.objects.create(id_dossier=dossier, id_document=doc_rapport)
                logger.info(
                    f"[DOSSIER {dossier.numero}] Document {nature_rapport_obj.nature} {nom_fichier_rapport_ca} créé en base par {request.user}."
                )
                
            else:
                doc_rapport.id_statut = statut_obj
                doc_rapport.id_nature = nature_rapport_obj
                doc_rapport.id_format = format_rapport_obj
                doc_rapport.description = f"{nature_rapport_obj.nature} du dossier {dossier.numero}"
                doc_rapport.numero = None
                doc_rapport.save()
                logger.warning(
                    f"[DOSSIER {dossier.numero}] User {request.user}, Document {nature_rapport_obj.nature} {nom_fichier_rapport_ca} déjà existant en base – aucune création"
                )

        except Exception as e:
            logger.error(
                f"[DOSSIER {dossier.numero}] Erreur lors du changement d'étape 'Faire valider une demande d'avis' par {request.user} - "
                f"Erreur lors de la création ou de la MAJ du Document {nom_fichier_rapport_ca} en base : {e}"
            )


    # Changer Etape
    err = safe_update_etape(dossier, "À valider avant demande d'avis", request, break_si_erreur=True)
    if err: 
        return err

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, action="Envoyé pour validation", request=request)
    
    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
def faire_valider_le_projet_d_acte(request):

    dossier_id_ds = request.POST.get("dossierId")
    nature = request.POST.get("nature_document")
    validant = request.POST.get("choix-validant") #Objet Instructeur
    # fichier = request.FILES.get("piece_jointe")
    # fichier_rapport_CA = request.FILES.get("piece_jointe_rapport_ca")
    nom_fichier_rapport_ca = (request.POST.get("piece_jointe_rapport_ca_work") or "").strip()
    nom_fichier = (request.POST.get("piece_jointe_work") or "").strip()


    # =========================
    # ---   VERIFICATIONS   ---
    # =========================

    if not dossier_id_ds :
        return redirect_error(request, "❌ L'id du dossier est manquant. Contactez le support.")
    
    if not nature :
        return redirect_error(request, "❌ La nature du projet d'acte est manquante. Contactez le support.")
    
    # Récup nature
    nature_obj = get_type_acte(nature, nouveau=True)
    if not nature_obj:
        logger.error(f"[FAIRE VALIDER PROJET] Nature '{nature}' introuvable en base (user={request.user})")
        return redirect_error(request, f"❌ La nature '{nature}' n'existe pas en base. Contactez le support.")

    if not nom_fichier:
        return redirect_error(request, "❌ Le projet d'acte n'a pas été sélectionné.")
    if nature_obj.rapport_ca_obligatoire and (not nom_fichier_rapport_ca or nom_fichier == nom_fichier_rapport_ca):
        return redirect_error(request, "❌ Sélectionnez un projet de rapport CA distinct du projet d’acte.")
    
    extension = Path(nom_fichier).suffix.lower()
    if extension not in {".doc", ".docx", ".odt"}:
        return redirect_error(request, f"❌ Le projet d'acte doit être .doc ou .docx ou .odt --> Type de fichier non autorisé : {extension}")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "VALIDATION PROJET ACTE", id_ds=dossier_id_ds)
    if err: return err

    format_obj = DocumentFormat.objects.filter(format=extension.lstrip('.')).first()
    if not format_obj:
        logger.error(f"[VALIDER PROJET ACTE] Format '{extension}' introuvable")
        return redirect_error(request, f"❌ Format '{extension}' introuvable en base. Contactez le support.")

    statut_obj = DocumentStatut.objects.filter(statut="À valider").first()
    if not statut_obj:
        logger.error(f"[DOSSIER {dossier.numero}] User {request.user} : Statut 'À valider' introuvable dans DocumentStatut")
        return redirect_error(request, "❌ Le statut 'À valider' n'existe pas en base. Contactez le support.")

    # Validant
    if not validant:
        return redirect_error(request, "❌ Aucun validant sélectionné.")

    validant_obj = Instructeur.objects.filter(id=validant).first()
    if not validant_obj:
        logger.error(f"[VALIDER PROJET ACTE] User {request.user} : Aucun validant trouvé avec l'id : {validant}")
        return redirect_error(request, "❌ Le validant choisi n'existe pas.")

    
    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Validation projet d'acte")
    if err: return err

    erreur_generation = _verifier_fichiers_generes_actes(request, dossier)
    if erreur_generation is not None:
        return erreur_generation

    erreur_reference = _verifier_reference_acte(request, nature_obj)
    if erreur_reference is not None:
        return erreur_reference


    # Vérification que le file sélectionné est bien dans le sous dossier Work
    dossier_path = os.path.join(dossier.emplacement, "Work/").replace("\\", "/")
    full_path = os.path.join(os.environ.get("NAS_ROOT"), dossier_path)
    creer_dossier_sur_nas(full_path)

    # filepath = os.path.join(full_path, fichier.name)
    # if not smbclient.path.exists(filepath):
    #     return redirect_error(request, "❌ Le projet d’acte doit être dans le sous-dossier 'Work' du dossier concerné.")

    filepath = os.path.join(full_path, nom_fichier)
    if not smbclient.path.exists(filepath):
        return redirect_error(request, "❌ Le projet d’acte doit être dans le sous-dossier 'Work' du dossier concerné.")


    ############################## 
    # Sauvegarde du Projet d'acte
    ##############################
    try:

        with transaction.atomic():
            doc = _integrer_fichier_acte_genere(dossier, nom_fichier, nature_obj, statut_obj, format_obj, request=request)
            if doc is None:
                doc, created = Document.objects.get_or_create(
                    emplacement=dossier_path, titre=nom_fichier, id_format=format_obj,
                    defaults={
                        "id_format": format_obj,
                        "id_nature": nature_obj,
                        "id_statut": statut_obj,
                        "description": f"{nature_obj.nature} du dossier {dossier.numero}",
                    },
                )
                ancien_numero = None if created else numero_document(doc)
                if created:
                    DossierDocument.objects.create(id_dossier=dossier, id_document=doc)
                    logger.info(f"[DOSSIER {dossier.numero}] {nature_obj.nature} {nom_fichier} créé dans le dossier Work")
                else:
                    doc.id_statut = statut_obj
                    doc.id_nature = nature_obj
                    # Force un nouveau numéro
                    doc.numero = None
                    doc.save()
                    logger.warning(f"[DOSSIER {dossier.numero}] User {request.user}, Document {nature_obj.nature} {nom_fichier} déjà existant en base – aucune création")
                _appliquer_numero_partage(request, dossier, doc, nature, ancien_numero=ancien_numero)
    except ValidationError as e:
        return redirect_error(request, f"❌ {e.message}")
    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] {nature_obj.nature} : Erreur lors du changement d'étape 'Faire valider le projet d'acte' par {request.user} - Erreur lors de la création du Document {nom_fichier} en base : {e}")
        return redirect_error(
            request,
            "❌ Le projet d’acte n’a pas pu être enregistré. "
            "Le dossier n’a pas été envoyé pour validation.",
        )



    ########################
    # Projet rapport CA
    ########################

    if nature_obj.rapport_ca_obligatoire:
        if not nom_fichier_rapport_ca:
            return redirect_error(request, "❌ Le projet de rapport du CA n'a pas été sélectionné.")

        extension_rapport = Path(nom_fichier_rapport_ca).suffix.lower()
        if extension_rapport not in {".doc", ".docx", ".odt"}:
            return redirect_error(request, f"❌ Le projet de rapport du CA doit être .doc ou .docx ou .odt --> Type de fichier non autorisé : {extension_rapport}")

        filepath_rapport = os.path.join(full_path, nom_fichier_rapport_ca)
        if not smbclient.path.exists(filepath_rapport):
            return redirect_error(request, "❌ Le projet de rapport du CA doit être placé dans le sous-dossier 'Work' du dossier concerné.")

        try:
            nature_rapport_obj = DocumentNature.objects.filter(nature="Projet Rapport CA").first()
            if not nature_rapport_obj:
                return redirect_error(request, "❌ Nature 'Projet Rapport CA' introuvable en base. Contactez le support.")

            format_rapport_obj = DocumentFormat.objects.filter(format=extension_rapport.lstrip('.')).first()
            if not format_rapport_obj:
                return redirect_error(request, f"❌ Format '{extension_rapport}' non trouvé en base. Contactez le support.")

            doc, created = Document.objects.get_or_create(
                emplacement=dossier_path,
                titre=nom_fichier_rapport_ca,
                defaults={
                    "id_format": format_rapport_obj,
                    "id_nature": nature_rapport_obj,
                    "id_statut": statut_obj,
                    "description": f"{nature_rapport_obj.nature} du dossier {dossier.numero}",
                }
            )

            if created:
                DossierDocument.objects.create(id_dossier=dossier, id_document=doc)
                logger.info(f"[DOSSIER {dossier.numero}] {nature_rapport_obj.nature} {nom_fichier_rapport_ca} créé dans le dossier Work")
            else:
                doc.id_statut = statut_obj
                doc.id_nature = nature_rapport_obj
                doc.id_format = format_rapport_obj
                doc.description = f"{nature_rapport_obj.nature} du dossier {dossier.numero}"
                doc.numero = None
                doc.save()
                logger.warning(f"[DOSSIER {dossier.numero}] User {request.user}, Document {nature_rapport_obj.nature} {nom_fichier_rapport_ca} déjà existant en base – aucune création")

        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] Projet Rapport CA : erreur lors de la création du document {nom_fichier_rapport_ca} en base : {e}")

    # =======================
    # --- Ajout validant ---
    # =======================
    try:
        # Suppression des valideurs du dossier (si existants)
        deleted_count, _ = DossierValideur.objects.filter(id_dossier=dossier).delete()
        if deleted_count > 0:
            logger.info(f"[DOSSIER {dossier.numero}] {deleted_count} validant(s) existant(s) supprimé(s) du dossier.")

        valideur, created = DossierValideur.objects.get_or_create(id_dossier=dossier,id_instructeur=validant_obj)
        logger.info(f"[DOSSIER {dossier.numero}] Validant·e {validant_obj} affecté·e au dossier.")

    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Erreur lors de l'affectation du validant·e {validant} : {e}")


    # Changer Etape
    err = safe_update_etape(dossier, "À valider avant signature", request, break_si_erreur=True)
    if err: 
        return err

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, action="Envoyé pour validation", request=request)

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def avis_envoye(request):

    dossier_id_ds = request.POST.get("dossierId")

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[DOSSIER {dossier.numero}] Échec de l'envoi de l'avis par {request.user} : ID du dossier DS manquant dans le formulaire.")
        return redirect_error(request, f"❌ Envoi de l'avis impossible : ID du dossier DS manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "AVIS ENVOYÉ", id_ds=dossier_id_ds)
    if err: 
        return err
    
     # --- Vérification Instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Envoyer avis")
    if err: 
        return err


    # Check qu'il ne reste pas d'avis non envoyés
    avis_a_envoyer = Avis.objects.filter(
        id__in=DossierAvis.objects.filter(
            id_dossier=dossier,
            id_avis__statut="À envoyer"
        ).values_list("id_avis", flat=True)
    ).count()

    if avis_a_envoyer > 0 :
        return redirect_error(request, "❌ Il reste un ou plusieurs avis à envoyer.")


    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "En attente réponse d'avis", request, break_si_erreur=True)
    if err:
        return err
    
    
    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, "Avis demandé", request)

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def valider_le_modele_de_demande_d_avis_et_le_projet_d_acte(request):
    
    dossier_id_ds = request.POST.get("dossierId")

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[VALIDER AVANT DEMANDE AVIS] Échec de la validation du modèle de demande d'avis et du projet d'acte par {request.user} : ID du dossier DS manquant dans le formulaire.")
        return redirect_error(request, f"❌ ID du dossier DS manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "VALIDER AVANT DEMANDE AVIS", id_ds=dossier_id_ds)
    if err: 
        return err
    
    # --- Vérification Instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Validé avant demande d'avis")
    if err: 
        return err


    # --- MAJ des Documents (valider --> Validé) ---
    statut_a_valider = DocumentStatut.objects.filter(statut="À valider").first()
    statut_valide_avant_demande_avis = DocumentStatut.objects.filter(statut="Validé avant demande d'avis").first()

    if not statut_a_valider :
        logger.error(f"[DOSSIER {dossier.numero}] Échec de la validation du modèle de demande d'avis et du projet d'acte par {request.user} : DocumentStatut 'À valider' introuvable en base.")
        return redirect_error(request, "❌ Statut 'À valider' introuvable en base. Contactez le support.")
    
    if not statut_valide_avant_demande_avis:
        logger.error(f"[DOSSIER {dossier.numero}] Échec de la validation du modèle de demande d'avis et du projet d'acte par {request.user} : DocumentStatut 'Validé avant demande d'avis' introuvable en base.")
        return redirect_error(request, "❌ Statut 'Validé avant demande d'avis' introuvable en base. Contactez le support.")

    docs_a_valider = DossierDocument.objects.filter(id_dossier=dossier, id_document__id_statut=statut_a_valider)

    for doc in docs_a_valider :
        try:
            d = doc.id_document
            d.id_statut = statut_valide_avant_demande_avis
            d.save()
        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] Échec de la validation du modèle de demande d'avis et du projet d'acte par {request.user} : Erreur MAJ du statut du Document {d.id} : {e}")


    # --- MAJ des Avis (A valider --> A envoyer) ---
    avis_a_valider = Avis.objects.filter(
        id__in=DossierAvis.objects.filter(
            id_dossier=dossier,
            id_avis__statut="À valider"
        ).values_list("id_avis", flat=True)
    )

    for avis in avis_a_valider:
        try :
            avis.statut = "À envoyer"
            avis.save()
        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] Échec de la validation du modèle de demande d'avis et du projet d'acte par {request.user} : Erreur MAJ du statut de l'Avis {avis.id} : {e}")


    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "Avis à envoyer", request, break_si_erreur=True)
    if err:
        return err
    
    # --- Enregistrer Action ---
    nom_prenom = instructeur.id_agent_autorisations.nom + " " + instructeur.id_agent_autorisations.prenom
    safe_enregistrer_action(dossier, instructeur, "Validé avant demande d'avis", request, description=nom_prenom)

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
def repasser_en_instruction(request):
    if not fiche_suivi_active() or not request.POST.get('dossierId'):
        return _repasser_en_instruction_impl(request)
    dossier, err = get_dossier_or_redirect(request, 'REPASSAGE EN INSTRUCTION', id_ds=request.POST.get('dossierId'))
    if err:
        return err
    _, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action='Repassage en instruction')
    if err:
        return err
    from autorisations.models.models_generation import FicheSuivi
    fiche = FicheSuivi.objects.select_related('id_dossier__id_etape_dossier').filter(id_dossier=dossier).first()
    if fiche and fiche.etat_cycle == 'signature':
        return redirect_error(request, 'Un dépôt de fiche signée reste à confirmer. Reprenez le dépôt de l’acte signé avant de changer de cycle.')
    if fiche is None or (fiche.etat_cycle != 'reouverture' and not tracking_cycle.cycle_finished(fiche)):
        return _repasser_en_instruction_impl(request)
    # Journal persistant et déplacement avant tout appel à DN.
    try:
        token = tracking_cycle.prepare_reopening(fiche.pk)
    except Exception as exc:
        logger.exception('Réouverture bloquée avant DN dossier=%s', dossier.numero)
        return redirect_error(request, 'Retour en instruction annulé : impossible de déplacer la fiche signée dans Work. '
                              'Fermez le PDF s’il est ouvert puis réessayez. ' + str(exc))

    class ReopeningRejected(Exception):
        pass

    request._tracking_reopening = True
    request._tracking_reopening_completed = False
    try:
        with transaction.atomic():
            current_cycle = FicheSuivi.objects.select_for_update().get(pk=fiche.pk)
            if (current_cycle.etat_cycle != 'reouverture'
                    or current_cycle.operation_cycle.get('token') != token):
                raise ValueError('Ce cycle a déjà été traité. Rechargez le dossier.')
            response = _repasser_en_instruction_impl(request)
            if not request._tracking_reopening_completed:
                raise ReopeningRejected()
            tracking_cycle.confirm_reopening(fiche.pk, token)
        return response
    except ReopeningRejected:
        try:
            tracking_cycle.cancel_reopening(fiche.pk, token)
        except Exception:
            logger.exception('Retour NAS de la fiche impossible dossier=%s', dossier.numero)
            return redirect_error(request, 'Le retour en instruction est annulé. La remise en place de la fiche signée '
                                  'a échoué ; une reprise est nécessaire avant de poursuivre.')
        return response
    except Exception:
        # DN peut avoir accepté : conserver le journal pour une reprise idempotente.
        logger.exception('Réouverture non confirmée après préparation dossier=%s', dossier.numero)
        return redirect_error(request, 'Le retour en instruction n’a pas pu être confirmé dans AGIDA. '
                              'Les fichiers sont conservés ; rechargez puis réessayez pour reprendre l’opération.')


def _repasser_en_instruction_impl(request):

    dossier_id_ds = request.POST.get("dossierId")

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[REPASSAGE EN INSTRUCTION] User={request.user} : ID du dossier DS manquant")
        return redirect_error(request, "❌ Impossible de repasser en instruction : ID Démarche Numérique du dossier manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "REPASSAGE EN INSTRUCTION", id_ds=dossier_id_ds)
    if err: 
        return err

    if dossier.id_etape_dossier.etape == "Annulé" and not dossier.present_sur_ds:
        logger.warning(
            f"[DOSSIER {dossier.numero}] Tentative de repassage en instruction d'un dossier "
            f"annulé absent de DN par {request.user}."
        )
        return redirect_error(
            request,
            "Impossible de repasser en instruction un dossier annulé qui n'existe plus sur Démarche Numérique.",
        )

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Repassage en instruction")
    if err:
        return err


    # --- Récupération état actuel ---
    etat_actuel_dossier = dossier.id_etat_dossier.nom.lower() if dossier.id_etat_dossier else ""


    # --- Repassage en instruction sur DS
    if dossier.present_sur_ds :

        # Uniquement si l'état n'est pas déjà 'en_instruction'
        if etat_actuel_dossier != "en_instruction":
            result = repasser_en_instruction_ds(dossier.id_ds, instructeur)

            if not result.get("success"):
                # DN peut déjà être à jour alors que l'état local ne l'est pas.
                # Normaliser aussi les espaces insécables renvoyés par l'API.
                message_dn = " ".join((result.get("message") or "").split())
                if message_dn == "Le dossier est déjà en instruction":
                    logger.info(f"[DOSSIER {dossier.numero}] Déjà en instruction sur DN : poursuite du repassage en instruction local.")

                elif message_dn == "Le dossier est déjà en construction":
                    logger.warning(f"[DOSSIER {dossier.numero}] Le dossier n'est pas repassé en instruction sur DS car il est déjà en construction : {result.get('message')}")
                    return redirect_error(request, "❌ Le dossier n'est pas repassé en instruction sur Démarche Numérique car il est déjà en construction. Contactez le support.")
 
                else:
                    logger.error(f"[DOSSIER {dossier.numero}] Échec du repassage en instruction du dossier par {request.user} : {result.get('message')}")
                    return redirect_error(request, "❌ Le dossier n'est pas repassé en instruction sur Démarche Numérique. Contactez le support.")


    if getattr(request, '_tracking_reopening', False):
        from instruction.utils_instru import changer_etape_si_differente, changer_etat_si_different, enregistrer_action
        changer_etape_si_differente(dossier, "En instruction", request.user, request, notify_after_commit=True)
        changer_etat_si_different(dossier, "en_instruction", request.user)
        enregistrer_action(dossier, instructeur, "Repassage en instruction")
    else:
        # --- Mise à jour Étape ---
        safe_update_etape(dossier, "En instruction", request, break_si_erreur=False) # On continue si Erreur

        # --- Mise à jour État ---
        safe_update_etat(dossier, "en_instruction", request, break_si_erreur=False) # On continue si Erreur

        # --- Enregistrer Action ---
        safe_enregistrer_action(dossier, instructeur, "Repassage en instruction", request)


    # =============================================
    # ===   Réinitialisation Statuts et Rôles   ===
    # =============================================

    # Nettoyage rôles
    DossierSignataire.objects.filter(id_dossier=dossier).delete()
    DossierRelecteurQualite.objects.filter(id_dossier=dossier).delete()
    DossierValideur.objects.filter(id_dossier=dossier).delete()


    # Suppression en base des projets d'acte non envoyés. Les fichiers présents
    # dans le dossier Work ne sont volontairement pas supprimés.
    from django.conf import settings as django_settings
    projets_lies = DossierDocument.objects
    if django_settings.ENVIRONMENT == 'dev':
        # Une génération doit rester traçable et réutilisable avec son numéro.
        Document.objects.filter(generation__id_dossier=dossier, id_nature__est_acte=True).filter(
            Q(id_statut__isnull=True) | ~Q(id_statut__statut__iexact='Envoyé'),
        ).update(id_statut=None)
        projets_lies = projets_lies.exclude(id_document__generation__isnull=False)
    projets_acte_a_supprimer = list(
        projets_lies
        .filter(
            Q(id_document__id_nature__est_acte=True) | Q(id_document__id_nature__nature="Projet Rapport CA"),
            id_dossier=dossier,
        )
        .filter(
            Q(id_document__id_statut__isnull=True)
            | ~Q(id_document__id_statut__statut__iexact="Envoyé")
        )
        .values_list("id_document_id", flat=True)
    )
    if projets_acte_a_supprimer:
        with transaction.atomic():
            DossierDocument.objects.filter(
                id_dossier=dossier,
                id_document_id__in=projets_acte_a_supprimer,
            ).delete()
            documents_encore_lies = set(
                DossierDocument.objects
                .filter(id_document_id__in=projets_acte_a_supprimer)
                .values_list("id_document_id", flat=True)
            )
            documents_orphelins = [
                document_id
                for document_id in projets_acte_a_supprimer
                if document_id not in documents_encore_lies
            ]
            Document.objects.filter(id__in=documents_orphelins).delete()
        logger.info(
            f"[DOSSIER {dossier.numero}] Repassage en instruction par {request.user} : "
            f"{len(projets_acte_a_supprimer)} projet(s) d'acte non envoyé(s) supprimé(s) de la BDD."
        )

    # Les autres documents conservent leur réinitialisation historique.
    statuts_cibles = {"à envoyer", "à signer", "à relire", "à valider"}
    documents_du_dossier = (
        DossierDocument.objects
        .filter(id_dossier=dossier)
        .exclude(Q(id_document__id_nature__est_acte=True) | Q(id_document__id_nature__nature="Projet Rapport CA"))
        .select_related("id_document__id_statut", "id_document__id_nature")
    )

    for lien in documents_du_dossier:
        doc = lien.id_document
        statut_actuel = doc.id_statut.statut.lower() if doc.id_statut else ""

        if statut_actuel in statuts_cibles:
            doc.id_statut = None
            doc.save()
            logger.info(f"[DOSSIER {dossier.numero}] Repassage en Instruction par {request.user} : Statut du document '{doc.titre}' ({doc.id_nature.nature}) remis à NULL.")

    # Avis
    avis_a_reset = Avis.objects.filter(id_dossier=dossier, statut="À valider")

    for avis in avis_a_reset:
        avis.statut = "Brouillon"
        try:
            avis.save()
            logger.info(f"[DOSSIER {dossier.numero}] Repassage en Instruction par {request.user} : Avis {avis.id} remis en statut 'Brouillon'")
        except ValidationError as e:
            if getattr(request, '_tracking_reopening', False):
                raise
            logger.error(f"[DOSSIER {dossier.numero}] Repassage en Instruction par {request.user} : Impossible de remettre l'avis {avis.id} en 'Brouillon' : {e}")

    if fiche_suivi_active() and not getattr(request, '_tracking_reopening', False):
        tracking_cycle.request_signature_reset(dossier.pk)
    request._tracking_reopening_completed = True
    return redirect(request.META.get("HTTP_REFERER", "/"))




@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def acte_inchange_envoyer_pour_relecture_qualite(request):

    dossier_id_ds = request.POST.get("dossierId")

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[ENVOI POUR RELECTURE QUALITÉ] User={request.user} : ID du dossier DS manquant dans le formulaire.")
        return redirect_error(request, "❌ Échec de l'envoi pour relecture : ID Démarche Numérique du dossier manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "ENVOI POUR RELECTURE QUALITÉ", id_ds=dossier_id_ds)
    if err: 
        return err

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Envoyer pour relecture qualité")
    if err:
        return err


   # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "En relecture qualité", request, break_si_erreur=True)
    if err:
        return err

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, "Envoyé pour relecture qualité", request)

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def valider_et_envoyer_pour_relecture_qualite(request):
    
    dossier_id_ds = request.POST.get("dossierId")
    relecteur = request.POST.get("choix-relecteur") #Objet Instructeur

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[VALIDATION AVANT RELECTURE QUALITÉ] User={request.user} : ID du dossier DS manquant dans le formulaire.")
        return redirect_error(request, "❌ Échec de l'envoi pour relecture : ID Démarche Numérique du dossier manquant. Contactez le support.")

    # --- Vérification choix relecteur ---
    if not relecteur:
        return redirect_error(request, "❌ Vous devez choisir un relecteur qualité.")


    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "RELECTURE QUALITÉ", id_ds=dossier_id_ds)
    if err: 
        return err

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Valider avant relecture qualité")
    if err:
        return err


    # --- Récupération relecteur ---
    relecteur_obj = Instructeur.objects.filter(id=relecteur).first()
    if not relecteur_obj:
        logger.error(f"[DOSSIER {dossier.numero}] Validation avant relecture qualité ({request.user}) : Relecteur introuvable (id={relecteur})")
        return redirect_error(request, "❌ Le relecteur sélectionné n’a pas été trouvé en base. Contactez le support.")

    # --- Récupération statut 'À relire' ---
    statut_relire = DocumentStatut.objects.filter(statut__iexact="à relire").first()
    if not statut_relire:
        logger.error(f"[DOSSIER {dossier.numero}] Validation avant relecture qualité ({request.user}) : Statut 'À relire' introuvable en base.")
        return redirect_error(request, "❌ Statut 'À relire' introuvable en base. Contactez le support.")


    # ==============================
    # Ajout du relecteur au dossier
    # ==============================
    try:
        DossierRelecteurQualite.objects.get_or_create(id_dossier=dossier, id_instructeur=relecteur_obj)
        logger.info(f"[DOSSIER {dossier.numero}] Relecteur.rice {relecteur_obj} affecté·e au dossier.")
    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Validation avant relecture qualité ({request.user}) : Erreur lors de l'affectation du relecteur.rice {relecteur} : {e}")


    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "En relecture qualité", request, break_si_erreur=True)
    if err: 
        return err

    # --- Enregistrer Action ---
    nom_prenom = instructeur.id_agent_autorisations.nom + " " + instructeur.id_agent_autorisations.prenom
    safe_enregistrer_action(dossier, instructeur, "Validé avant signature", request, description=nom_prenom)


    # =============================================
    #  Mise à jour documents À valider --> À relire
    # =============================================
    documents_du_dossier = DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_statut", "id_document__id_nature")

    for lien in documents_du_dossier:
        doc = lien.id_document
        statut = doc.id_statut.statut.lower() if doc.id_statut else ""

        if statut in {"à valider", "validé avant demande d'avis"}:
            doc.id_statut = statut_relire
            try:
                doc.save()
                logger.info(f"[DOSSIER {dossier.numero}] Statut du document '{doc.titre}' mis à jour → À relire.")

            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Validation avant relecture qualité ({request.user}) - Erreur MAJ statut document {doc.id} : {e}")

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def envoyer_les_modifications_de_l_acte_pour_validation(request):
    
    dossier_id_ds = request.POST.get("dossierId")

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[ENVOI POUR VALIDATION] User={request.user} : ID du dossier DS manquant dans le formulaire.")
        return redirect_error(request, "❌ Échec de l'envoi pour validation : ID Démarche Numérique du dossier manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "ENVOI POUR VALIDATION", id_ds=dossier_id_ds)
    if err: 
        return err

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Envoyer pour validation")
    if err:
        return err


    # --- Récupération statuts ---
    statut_a_valider = DocumentStatut.objects.filter(statut__iexact="À valider").first()
    statut_valide_avant_demande_avis = DocumentStatut.objects.filter(statut__iexact="Validé avant demande d'avis").first()

    # MAJ statut Documents
    docs_valide_avant_demande_avis = DossierDocument.objects.filter(id_dossier=dossier, id_document__id_statut=statut_valide_avant_demande_avis)

    for doc in docs_valide_avant_demande_avis :
        try:
            d = doc.id_document
            d.id_statut = statut_a_valider
            d.save()
        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] Envoi pour validation ({request.user}) : Erreur MAJ statut Document {doc.id} : {e}")


    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "À valider avant signature", request, break_si_erreur=True)
    if err:
        return err

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, "Envoyé pour validation", request)

    return redirect(request.META.get("HTTP_REFERER", "/"))



@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def pret_a_la_signature(request):

    dossier_id_ds = request.POST.get("dossierId")
    intermediaire_CA_id = request.POST.get("intermediaireCA") # ID instructeur
    intermediaire_dir_id = request.POST.get("intermediaire_dir") # ID instructeur
    
    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[PRÊT À LA SIGNATURE] User={request.user} : ID DS manquant dans le formulaire.")
        return redirect_error(request, "❌ Échec : ID Démarche Numérique du dossier manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "PRÊT À LA SIGNATURE", id_ds=dossier_id_ds)
    if err:
        return err

    # --- Récupération instructeur connecté ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Prêt à la signature")
    if err:
        return err
    
    # --- Récupération statut 'À signer' ---
    statut_a_signer = DocumentStatut.objects.filter(statut__iexact="à signer").first()
    if not statut_a_signer:
        logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Statut 'À signer' introuvable en base.")
        return redirect_error(request, "❌ Statut 'À signer' introuvable en base. Contactez le support.")


    # ================================
    #   INTERMÉDIAIRE SIGNATURE
    # ================================
    # Supprime les anciens intermédiaires associés au dossier
    DossierIntermediaireSignature.objects.filter(id_dossier=dossier).delete()

    # Intermédiaire CA
    if intermediaire_CA_id:
        intermediaire_CA = Instructeur.objects.filter(id=intermediaire_CA_id).first()

        if intermediaire_CA:  
            try:
                DossierIntermediaireSignature.objects.create(id_dossier=dossier, id_instructeur=intermediaire_CA)
                logger.info(f"[DOSSIER {dossier.numero}] Intermédiaire CA ajouté : {intermediaire_CA}")
            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Erreur ajout intermédiaire CA : {e}")


    # Intermédiaire Directeur
    if intermediaire_dir_id:
        intermediaire_dir = Instructeur.objects.filter(id=intermediaire_dir_id).first()

        if intermediaire_dir:
            try:
                DossierIntermediaireSignature.objects.create(id_dossier=dossier, id_instructeur=intermediaire_dir)
                logger.info(f"[DOSSIER {dossier.numero}] Intermédiaire Directeur ajouté : {intermediaire_dir}")
            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Erreur ajout intermédiaire Directeur : {e}")

    
    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "En attente de signature", request, break_si_erreur=True)
    if err:
        return err

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, "Prêt à la signature", request)


    # --- Mise à jour Doc "À relire" --> "À signer"
    documents_du_dossier = DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_statut", "id_document__id_nature")
    for lien in documents_du_dossier:
        doc = lien.id_document
        statut = doc.id_statut.statut.lower() if doc.id_statut else ""

        if statut == "à relire":
            try:
                doc.id_statut = statut_a_signer
                doc.save()
                logger.info(f"[DOSSIER {dossier.numero}] Statut du document '{doc.titre}' mis à jour → À signer.")

            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Changement d'étape à 'En attente de signature' par {request.user} : Erreur MAJ statut document {doc.id} : {e}")

    return redirect(request.META.get("HTTP_REFERER", "/"))




# Methode raccourci pour SPPN
@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def acte_pret_a_la_signature(request):

    dossier_id_ds = request.POST.get("dossierId")
    intermediaire_CA_id = request.POST.get("intermediaireCA") # ID instructeur
    intermediaire_dir_id = request.POST.get("intermediaire_dir") # ID instructeur

    nature = request.POST.get("nature_document")
    # fichier = request.FILES.get("piece_jointe")
    nom_fichier = (request.POST.get("piece_jointe_work") or "").strip()
    # fichier_rapport_CA = request.FILES.get("piece_jointe_rapport_ca")
    nom_fichier_rapport_ca = (request.POST.get("piece_jointe_rapport_ca_work") or "").strip()

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[PRÊT À LA SIGNATURE] User={request.user} : ID DS manquant dans le formulaire.")
        return redirect_error(request, "❌ Échec : ID Démarche Numérique du dossier manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "PRÊT À LA SIGNATURE", id_ds=dossier_id_ds)
    if err:
        return err

    # --- Récupération instructeur connecté ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Prêt à la signature")
    if err:
        return err

    erreur_generation = _verifier_fichiers_generes_actes(request, dossier)
    if erreur_generation is not None:
        return erreur_generation
    
    # --- Récupération statut 'À signer' ---
    statut_a_signer = DocumentStatut.objects.filter(statut__iexact="à signer").first()
    if not statut_a_signer:
        logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Statut 'À signer' introuvable en base.")
        return redirect_error(request, "❌ Statut 'À signer' introuvable en base. Contactez le support.")

    if not nature :
        return redirect_error(request, "❌ La nature du projet d'acte est manquante. Contactez le support.")
    
    # Récup nature
    nature_obj = get_type_acte(nature, nouveau=True)
    if not nature_obj:
        logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Nature '{nature}' introuvable en base (user={request.user})")
        return redirect_error(request, f"❌ La nature '{nature}' n'existe pas en base. Contactez le support.")

    if not nom_fichier:
        return redirect_error(request, "❌ Le projet d'acte n'a pas été sélectionné.")

    # Fichier 
    # if not fichier:
    #     return redirect_error(request, "❌ Le projet d'acte n'a pas été joint.")

    # Vérification que l'extension du file est .doc, .docx, .pdf, .odt
    extension = Path(nom_fichier).suffix.lower()
    if extension not in {".doc", ".docx", ".odt"} :
        return redirect_error(request, f"❌ Le projet d'acte joint doit etre .doc ou .docx ou .odt --> Type de fichier non autorisé : {extension}")
    
    erreur_reference = _verifier_reference_acte(request, nature_obj)
    if erreur_reference is not None:
        return erreur_reference
    # Rapport CA
    if nature_obj.rapport_ca_obligatoire and not nom_fichier_rapport_ca:
        return redirect_error(request, "❌ Le projet de rapport du CA n'a pas été sélectionné.")

    if nature_obj.rapport_ca_obligatoire and nom_fichier and nom_fichier_rapport_ca and nom_fichier == nom_fichier_rapport_ca:
        logger.warning(f"[DOSSIER {dossier.numero}] Prêt à la signature refusé par {request.user} : "
            f"le projet de délibération et le projet de Rapport CA sont identiques ({nom_fichier})."
        )
        return redirect_error(request, "❌ Le projet de délibération et le projet de Rapport CA doivent être deux documents différents.")



    format_obj = DocumentFormat.objects.filter(format=extension.lstrip('.')).first()
    if not format_obj:
        logger.error(f"[VALIDER PROJET ACTE] Format '{extension}' introuvable")
        return redirect_error(request, f"❌ Format '{extension}' introuvable en base. Contactez le support.")


    # Vérification que le file sélectionné est bien dans le sous dossier Work
    dossier_path = os.path.join(dossier.emplacement, "Work/").replace("\\", "/")
    full_path = os.path.join(os.environ.get("NAS_ROOT"), dossier_path)
    creer_dossier_sur_nas(full_path)

    filepath = os.path.join(full_path, nom_fichier)
    if not smbclient.path.exists(filepath):
        return redirect_error(request, "❌ Le projet d’acte doit être dans le sous-dossier 'Work' du dossier concerné.")
    


    ############################## 
    # Sauvegarde du Projet d'acte
    ##############################
    try:
        # Écriture du fichier sur le NAS ?
        # if not ecrire_file_sur_nas(fichier, filepath): 
        #     raise Exception(f"[NAS] ❌ Échec de l’écriture du fichier {fichier.name} sur {filepath}")
        
        with transaction.atomic():
            doc = _integrer_fichier_acte_genere(dossier, nom_fichier, nature_obj, statut_a_signer, format_obj, request=request)
            if doc is None:
                doc, created = Document.objects.get_or_create(
                    emplacement=dossier_path, titre=nom_fichier, id_format=format_obj,
                    defaults={
                        "id_format": format_obj,
                        "id_nature": nature_obj,
                        "id_statut": statut_a_signer,
                        "description": f"{nature_obj.nature} du dossier {dossier.numero}",
                    },
                )
                ancien_numero = None if created else numero_document(doc)
                if created:
                    DossierDocument.objects.create(id_dossier=dossier, id_document=doc)
                    logger.info(f"[DOSSIER {dossier.numero}] {nature_obj.nature} {nom_fichier} créé dans le dossier Work")
                else:
                    doc.id_statut = statut_a_signer
                    doc.id_nature = nature_obj
                    doc.id_format = format_obj
                    doc.description = f"{nature_obj.nature} du dossier {dossier.numero}"
                    doc.save()
                    logger.warning(f"[DOSSIER {dossier.numero}] User {request.user}, Document {nature_obj.nature} {nom_fichier} déjà existant en base – aucune création")
                _appliquer_numero_partage(request, dossier, doc, nature, ancien_numero=ancien_numero)
    except ValidationError as e:
        return redirect_error(request, f"❌ {e.message}")
    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] {nature_obj.nature} : Erreur lors du changement d'étape 'En attente de signature' par {request.user} - Erreur lors de la création du Document {nom_fichier} en base : {e}")
        return redirect_error(
            request,
            "❌ Le projet d’acte n’a pas pu être enregistré. "
            "Le dossier n’a pas été envoyé pour signature.",
        )



    ########################
    # Projet rapport CA
    ########################

    if nature_obj.rapport_ca_obligatoire :

        extension_rapport = Path(nom_fichier_rapport_ca).suffix.lower()
        if extension_rapport not in {".doc", ".docx", ".odt"} :
            return redirect_error(request, f"❌ Le projet de rapport du CA joint doit etre .doc ou .docx ou .odt --> Type de fichier non autorisé : {extension_rapport}")
        
        filepath_rapport = os.path.join(full_path, nom_fichier_rapport_ca)
        # Vérification que le projet Rapport CA est bien dans le sous dossier Work
        if not smbclient.path.exists(filepath_rapport):
            return redirect_error(request, "❌ Le projet de rapport du CA doit être placé dans le sous-dossier 'Work' du dossier concerné.")

        try:
            # Écriture du fichier sur le NAS
            # if not ecrire_file_sur_nas(fichier, filepath_rapport): 
            #     raise Exception(f"[NAS] ❌ Échec de l’écriture du fichier {fichier.name} sur {filepath_rapport}")

            nature_rapport_obj  = DocumentNature.objects.filter(nature="Projet Rapport CA").first()
            if not nature_rapport_obj :
                return redirect_error(request, "❌ Nature 'Projet Rapport CA' introuvable en base. Contactez le support.")

            format_rapport_obj  = DocumentFormat.objects.filter(format=extension_rapport.lstrip('.')).first()
            if not format_rapport_obj :
                return redirect_error(request, f"❌ Format '{extension_rapport}' non trouvé en base. Contactez le support.")


            # Enregistrer en BDD
            doc, created = Document.objects.get_or_create(
                                emplacement=dossier_path, titre=nom_fichier_rapport_ca,
                                defaults={
                                    "id_format": format_rapport_obj ,
                                    "id_nature": nature_rapport_obj ,
                                    "id_statut": statut_a_signer,  # Récupéré précédemment
                                    "description": f"{nature_rapport_obj .nature} du dossier {dossier.numero}",
                                }
                            )
            if created:
                
                DossierDocument.objects.create(id_dossier=dossier, id_document=doc)
                logger.info(f"[DOSSIER {dossier.numero}] {nature_rapport_obj .nature} {nom_fichier_rapport_ca} créé dans le dossier Work")
            else:
                
                doc.id_statut = statut_a_signer
                doc.id_nature = nature_rapport_obj 
                doc.id_format = format_rapport_obj 
                doc.description = f"{nature_rapport_obj .nature} du dossier {dossier.numero}"
                doc.numero = None
                doc.save()
                logger.warning(f"[DOSSIER {dossier.numero}] User {request.user}, Document {nature_rapport_obj .nature} {nom_fichier_rapport_ca} déjà existant en base – aucune création")

        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] {nature_rapport_obj .nature} : Erreur lors du changement d'étape 'En attente de signature' par {request.user} - Erreur lors de la création du Document {nom_fichier_rapport_ca} en base : {e}")



    # ================================
    #   INTERMÉDIAIRE SIGNATURE
    # ================================
    # Supprime les anciens intermédiaires associés au dossier
    DossierIntermediaireSignature.objects.filter(id_dossier=dossier).delete()

    # Intermédiaire CA
    if intermediaire_CA_id:
        intermediaire_CA = Instructeur.objects.filter(id=intermediaire_CA_id).first()

        if intermediaire_CA:  
            try:
                DossierIntermediaireSignature.objects.create(id_dossier=dossier, id_instructeur=intermediaire_CA)
                logger.info(f"[DOSSIER {dossier.numero}] Intermédiaire CA ajouté : {intermediaire_CA}")
            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Erreur ajout intermédiaire CA : {e}")


    # Intermédiaire Directeur
    if intermediaire_dir_id:
        intermediaire_dir = Instructeur.objects.filter(id=intermediaire_dir_id).first()

        if intermediaire_dir:
            try:
                DossierIntermediaireSignature.objects.create(id_dossier=dossier, id_instructeur=intermediaire_dir)
                logger.info(f"[DOSSIER {dossier.numero}] Intermédiaire Directeur ajouté : {intermediaire_dir}")
            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Échec du changement d'étape à 'En attente de signature' par {request.user} : Erreur ajout intermédiaire Directeur : {e}")

    
    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "En attente de signature", request, break_si_erreur=True)
    if err:
        return err

    # --- Enregistrer Action ---
    safe_enregistrer_action(dossier, instructeur, "Prêt à la signature", request)


    # --- Mise à jour Doc "À relire" --> "À signer"
    documents_du_dossier = DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_statut", "id_document__id_nature")
    for lien in documents_du_dossier:
        doc = lien.id_document
        statut = doc.id_statut.statut.lower() if doc.id_statut else ""

        if statut == "à relire":
            try:
                doc.id_statut = statut_a_signer
                doc.id_nature = nature_obj
                doc.id_format = format_obj
                doc.description = f"{nature_obj.nature} du dossier {dossier.numero}"
                doc.save()
                logger.info(f"[DOSSIER {dossier.numero}] Statut du document '{doc.titre}' mis à jour → À signer.")

            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Changement d'étape à 'En attente de signature' par {request.user} : Erreur MAJ statut document {doc.id} : {e}")

    return redirect(request.META.get("HTTP_REFERER", "/"))






@require_POST
@login_required
def remplacer_acte_signe(request):
    dossier_id = request.POST.get("dossier_id")
    document_id = request.POST.get("document_id")
    fichier = request.FILES.get("acte_signe")

    dossier = Dossier.objects.filter(id=dossier_id).select_related("id_etape_dossier").first()
    if not dossier:
        logger.warning(f"[REMPLACER ACTE SIGNE] Dossier id={dossier_id} introuvable — User={request.user}")
        messages.error(request, "❌ Le dossier est introuvable. Contactez le support.")
        return redirect("instruction")

    redirect_dossier = _redirect_instruction_dossier(dossier)
    etape = dossier.id_etape_dossier.etape if dossier.id_etape_dossier else ""
    if etape != "Acte à envoyer":
        logger.warning(
            f"[DOSSIER {dossier.numero}] Tentative de remplacement de l'acte signé "
            f"hors étape 'Acte à envoyer' (étape={etape}) — User={request.user}"
        )
        messages.error(
            request,
            "❌ L'acte signé ne peut être remplacé qu'à l'étape « Acte à envoyer ».",
        )
        return redirect_dossier

    instructeur = Instructeur.objects.filter(email=request.user.email).first()
    est_intermediaire_signature = (
        instructeur
        and DossierIntermediaireSignature.objects.filter(
            id_dossier=dossier,
            id_instructeur=instructeur,
        ).exists()
    )
    if not (request.user.is_superuser or est_intermediaire_signature):
        logger.warning(
            f"[DOSSIER {dossier.numero}] Remplacement de l'acte signé refusé : "
            f"User={request.user} n'est pas l'intermédiaire signature affecté au dossier."
        )
        messages.error(
            request,
            "❌ Seule la personne chargée de l'envoi pour signature peut remplacer l'acte signé.",
        )
        return redirect_dossier

    lien_document = (
        DossierDocument.objects
        .filter(id_dossier=dossier, id_document_id=document_id)
        .select_related(
            "id_document__id_format",
            "id_document__id_nature",
            "id_document__id_statut",
        )
        .first()
    )
    document = lien_document.id_document if lien_document else None
    document_valide = (
        document
        and document.id_statut
        and document.id_statut.statut.casefold() == "à envoyer"
        and document.id_nature
        and document.id_nature.est_acte
        and document.id_format
        and document.id_format.format.casefold() == "pdf"
        and Path(document.titre).suffix.casefold() == ".pdf"
        and "/" not in document.titre
        and "\\" not in document.titre
    )
    if not document_valide:
        logger.warning(
            f"[DOSSIER {dossier.numero}] Document id={document_id} non éligible "
            f"au remplacement de l'acte signé — User={request.user}"
        )
        messages.error(request, "❌ L'acte signé à remplacer est introuvable ou invalide.")
        return redirect_dossier

    if not fichier or Path(fichier.name).suffix.casefold() != ".pdf":
        messages.error(request, "❌ Vous devez sélectionner un fichier PDF.")
        return redirect_dossier

    entete = fichier.read(1024)
    fichier.seek(0)
    if b"%PDF-" not in entete:
        logger.warning(
            f"[DOSSIER {dossier.numero}] Fichier non PDF refusé lors du remplacement "
            f"de l'acte signé — User={request.user}, fichier={fichier.name}"
        )
        messages.error(request, "❌ Le fichier sélectionné n'est pas un PDF valide.")
        return redirect_dossier

    emplacement_document = normaliser_emplacement(document.emplacement)
    emplacement_dossier = normaliser_emplacement(dossier.emplacement)
    if not emplacement_document.casefold().startswith(emplacement_dossier.casefold()):
        logger.error(
            f"[DOSSIER {dossier.numero}] Emplacement incohérent pour le document "
            f"id={document.id} : {document.emplacement}"
        )
        messages.error(request, "❌ L'emplacement de l'acte est invalide. Contactez le support.")
        return redirect_dossier

    chemin_acte = _normalize_unc_path(
        os.path.join(os.environ.get("NAS_ROOT"), document.emplacement, document.titre)
    )
    if not smbclient.path.exists(chemin_acte):
        logger.error(
            f"[DOSSIER {dossier.numero}] Acte signé absent du NAS : {chemin_acte}"
        )
        messages.error(request, "❌ Le PDF actuel est introuvable sur le NAS. Contactez le support.")
        return redirect_dossier

    if not ecrire_file_sur_nas(fichier, chemin_acte):
        logger.error(
            f"[DOSSIER {dossier.numero}] Échec du remplacement de l'acte signé "
            f"{document.titre} — User={request.user}"
        )
        messages.error(request, "❌ Le remplacement de l'acte signé a échoué. Contactez le support.")
        return redirect_dossier

    safe_enregistrer_action(dossier, instructeur, "Modification de l'acte", request,)
    logger.info(
        f"[DOSSIER {dossier.numero}] Acte signé {document.titre} remplacé "
        f"par {request.user}, sans modification du document en base."
    )
    messages.success(request, f"L'acte signé « {document.titre} » a bien été remplacé.",)
    return redirect_dossier


@require_POST
@login_required
@bloquer_avancement_si_projet_work_manquant
def acte_pret_a_etre_envoye(request):

    dossier_id_ds = request.POST.get("dossierId")
    fichier = request.FILES.get("piece_jointe")
    fichier_rapportCA = request.FILES.get("pj_rapport_CA")
    signataire_id = request.POST.get("choix-signataire") # id Instructeur
    envoyeur_id = request.POST.get("choix-envoi-acte-peti") # id Instructeur
    nature_document = request.POST.get("nature_document")
    id_doc_a_signer = request.POST.get("id_doc_a_signer")
    id_projet_rapport_ca = request.POST.get("id_projet_rapport_ca")
    suivi_pdf = suivi_pk = suivi_token = None

    # =========================
    #     VÉRIFICATIONS
    # =========================

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[ACTE PRÊT À ENVOI] User={request.user} : ID DS manquant.")
        return redirect_error(request, "❌ ID Démarche Numérique manquant. Contactez le support.")

     # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "ACTE PRÊT À ENVOI", id_ds=dossier_id_ds)
    if err:
        return err

    # --- Récupération instructeur connecté ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Acte prêt à être envoyé")
    if err:
        return err
    
    # --- Vérification Statut ---
    statut_a_envoyer = DocumentStatut.objects.filter(statut__iexact = "à envoyer").first()
    if not statut_a_envoyer:
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Statut 'À envoyer' introuvable en base.")
        return redirect_error(request, "❌ Statut 'À envoyer' introuvable en base. Contactez le support.")
    
    # --- Vérification Nature Acte ---
    doc_nature = get_type_acte(nature_document)
    if not doc_nature:
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Nature {nature_document} introuvable en base.")
        return redirect_error(request, f"❌ Nature '{nature_document}' introuvable en base. Contactez le support.")
    
    # --- Vérification Rapport CA ---
    nature_document = doc_nature.nature
    if doc_nature.rapport_ca_obligatoire and not fichier_rapportCA:
        return redirect_error(request, "❌ Le rapport du CA signé doit être joint.")
    if fichier_rapportCA :
        doc_nature_rapportCA = DocumentNature.objects.filter(nature__iexact = "Rapport CA").first()
        if not doc_nature_rapportCA:
            logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Nature {doc_nature_rapportCA} introuvable en base.")
            return redirect_error(request, f"❌ Nature 'Rapport CA' introuvable en base. Contactez le support.")

        extension_RapCA = Path(fichier_rapportCA.name).suffix.lower()
        if extension_RapCA != ".pdf" :
            return redirect_error(request, f"❌ Le rapport du CA doit etre au format PDF --> Type de fichier non autorisé : {extension_RapCA}")

        if not id_projet_rapport_ca :
            logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Le projet de Rapport CA n'est pas reconnu.")
            return redirect_error(request, f"❌ Le projet de Rapport CA n'est pas reconnu. Contactez le support.")
        else :
            projet_rapportCA = Document.objects.filter(id=id_projet_rapport_ca).first()
            if not projet_rapportCA :
                logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' : Projet de Rapport CA id={str(id_projet_rapport_ca)} introuvable.")
                return redirect_error(request,f"❌ Le projet de Rapport CA (id = {str(id_projet_rapport_ca)}) est introuvable en base. Contactez le support.")

    
    # --- Vérification Format PDF ---
    format_pdf = DocumentFormat.objects.filter(format__iexact = "pdf").first()
    if not format_pdf:
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Format PDF introuvable en base.")
        return redirect_error(request, "❌ Format PDF introuvable en base. Contactez le support.")

    # --- Vérification Signataire ---
    signataire = get_object_or_404(Instructeur, id=signataire_id)
    if not signataire:
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Instructeur (ID {signataire_id}) introuvable en base.")
        return redirect_error(request, f"❌ Instructeur (ID {signataire_id}) introuvable en base. Contactez le support.")
    
    # --- Vérification Envoyeur ---
    envoyeur = get_object_or_404(Instructeur, id=envoyeur_id)
    if not envoyeur:
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Instructeur (ID {envoyeur_id}) introuvable en base.")
        return redirect_error(request, f"❌ Instructeur (ID {envoyeur_id}) introuvable en base. Contactez le support.")
    
    # Vérification Acte au format PDF
    if not fichier:
        return redirect_error(request, "❌ Aucun fichier Acte fourni.")
    
    extension = Path(fichier.name).suffix.lower()
    if extension != ".pdf" :
        return redirect_error(request, f"❌ L'acte signé doit etre au format PDF --> Type de fichier non autorisé : {extension}")
    
    # Vérification sur le projet d'acte existant
    if id_doc_a_signer :
        projet_acte = Document.objects.filter(id=id_doc_a_signer).first()
        if not projet_acte:
            logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' : Projet d'acte id={str(id_doc_a_signer)} introuvable.")
            return redirect_error(request,f"❌ Le projet d'acte (id = {str(id_doc_a_signer)}) est introuvable en base. Contactez le support.")
        if projet_acte.id_nature_id != doc_nature.pk:
            return redirect_error(request, "❌ Le type d’acte ne correspond pas au projet sélectionné.")
        if not numero_document(projet_acte):
            logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Le projet d'acte n'a pas de numéro.")
            return redirect_error(request, f"❌ Le projet d'acte n'a pas eu de numéro attribué. Contactez le support.")
    else :
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Le projet d'acte n'est pas reconnu.")
        return redirect_error(request, f"❌ Le projet d'acte n'est pas reconnu. Contactez le support.")


    # Valider la fiche avant toute écriture NAS de l'acte.
    if fiche_suivi_active():
        try:
            suivi_pdf = tracking_cycle.validate_signed_upload(request.FILES.get('fiche_suivi_signee'))
            from document_generation.services.tracking.queue import request_sync
            from autorisations.models.models_generation import FicheSuivi
            request_sync(dossier.pk)
            suivi = FicheSuivi.objects.filter(id_dossier=dossier).first()
            if suivi is None:
                raise ValueError('Aucun modèle actif de fiche de suivi applicable à ce dossier.')
            suivi_pk = suivi.pk
            suivi_token = tracking_cycle.prepare_signature(suivi_pk, suivi_pdf)
        except Exception as exc:
            logger.exception('Dépôt de fiche signée refusé dossier=%s', dossier.numero)
            return redirect_error(request, 'Fiche de suivi signée : ' + str(exc))

    # Vérification dossier Actes
    dossier_path = os.path.join(dossier.emplacement, "Actes/").replace("\\", "/")
    full_path = os.path.join(os.environ.get("NAS_ROOT"), dossier_path)
    creer_dossier_sur_nas(full_path)


    # =================================
    #   Écriture Acte signé dans /Actes
    # =================================


    # === 1. On génère le nom (ex : DIR-I-2026-031_05-03-26) ===
    if not doc_nature.est_acte:
        logger.error(f"[DOSSIER {dossier.numero}] Type de document non configuré comme acte : {nature_document}.")
        return redirect_error(request, f"❌ Nature de document '{nature_document}' non reconnue. Contactez le support.")
    
    try:
        nom_acte_genere = doc_nature.formater_nom_acte(numero_document(projet_acte), dossier=dossier)
        if fichier_rapportCA:
            nom_rapportCA_genere = doc_nature_rapportCA.formater_nom_acte(numero_document(projet_acte), dossier=dossier)
    except ValidationError as erreur:
        return redirect_error(
            request,
            "Le nom du PDF signé ne peut pas être calculé : " + ' '.join(erreur.messages),
        )


    # === 2. On s'assure qu'on a un nom unique ===
    titre_final_acte_signe, abs_file_path_acte_signe = generate_unique_filename(
        dir_abs_path = full_path, 
        dir_rel_path = dossier_path, 
        base_filename = f"{nom_acte_genere}.pdf"
    )

    abs_file_path_acte_signe = _normalize_unc_path(abs_file_path_acte_signe)
    

    # === 3. On écrit dans le dossier /Actes ===
    if not ecrire_file_sur_nas(fichier, abs_file_path_acte_signe, exclusive=True):
        logger.error(f"[DOSSIER {dossier.numero}] Echec du changement d'étape à 'Acte à envoyer' ({request.user}) : Échec de l’écriture du fichier {nom_acte_genere}.pdf sur {abs_file_path_acte_signe}.")
        return redirect_error(request, f"❌ Échec de l’écriture du fichier {nom_acte_genere}.pdf sur {abs_file_path_acte_signe}. Contactez le support.")

    
    logger.info(f"[DOSSIER {dossier.numero}] Transmission de l'acte signé par {request.user} : {nature_document} ({nom_acte_genere}.pdf) écrit dans le dossier Actes.")
    
    # filepath = os.path.join(full_path, fichier.name)
    # err = save_if_not_exists(request, dossier, fichier, filepath, fail_if_exists=True)
    # if err:
    #     return err


    # ====================================
    #   Écriture Rapport CA PDF (optionnel)
    # ====================================
    filepath_rapportCA = None

    if fichier_rapportCA :

        # === 1. On génère le nom (ex : RapportCA_05-03-26) ===

        
        # === 2. On s'assure qu'on a un nom unique ===
        titre_final_rapportCA, abs_file_path_rapportCA = generate_unique_filename(
            dir_abs_path = full_path, 
            dir_rel_path = dossier_path, 
            base_filename = f"{nom_rapportCA_genere}.pdf"
        )

        abs_file_path_rapportCA = _normalize_unc_path(abs_file_path_rapportCA)


        # === 3. On écrit dans le dossier /Actes ===
        if not ecrire_file_sur_nas(fichier_rapportCA, abs_file_path_rapportCA, exclusive=True):
            logger.error("[DOSSIER %s] Echec copie rapport CA : %s", dossier.numero, abs_file_path_rapportCA)
            return redirect_error(request, "La copie du rapport CA a échoué. Les projets et l’étape sont conservés ; vous pouvez réessayer.")
        
        logger.info(f"[DOSSIER {dossier.numero}] Transmission de l'acte signé par {request.user} : Rapport CA ({nom_rapportCA_genere}.pdf) écrit dans le dossier Actes.")

        # filepath_rapportCA = os.path.join(full_path, fichier_rapportCA.name)
        
        # err = save_if_not_exists(request, dossier, fichier_rapportCA, filepath_rapportCA, fail_if_exists=True)
        # if err:
        #     return err



    # -----------------------------------
    # Remise à zéro des statuts documents 
    # -----------------------------------
    try:
        with transaction.atomic():
            locked = Dossier.objects.select_for_update().get(pk=dossier.pk)
            if locked.id_etape_dossier_id != dossier.id_etape_dossier_id:
                raise ValueError("L’étape du dossier a changé. Rechargez la page.")
            if not Document.objects.filter(pk=projet_acte.pk, id_statut__statut="À signer").exists():
                raise ValueError("Ce projet n’est plus à signer. Rechargez la page.")
            from document_generation.services.files.signed_act import save_signed_documents
            report_values = None
            if fichier_rapportCA:
                report_values = {
                    'id_statut': statut_a_envoyer, 'id_format': format_pdf,
                    'id_nature': doc_nature_rapportCA,
                    'titre': f"{titre_final_rapportCA}.pdf", 'emplacement': dossier_path,
                    'description': f"{doc_nature_rapportCA} du dossier {dossier.numero}",
                }
            projet_acte, rapport_signe = save_signed_documents(dossier, projet_acte, {
                'id_statut': statut_a_envoyer, 'id_format': format_pdf,
                'titre': f"{titre_final_acte_signe}.pdf", 'emplacement': dossier_path,
                'description': f"{nature_document} pour le dossier {dossier.numero}",
            }, report=projet_rapportCA if fichier_rapportCA else None,
                report_values=report_values, user=request.user)
            if rapport_signe is not None:
                projet_rapportCA = rapport_signe

            from instruction.utils_instru import changer_etape_si_differente, enregistrer_action
            for model, person in ((DossierSignataire, signataire), (DossierEnvoiActe, envoyeur)):
                model.objects.filter(id_dossier=dossier).delete()
                model.objects.create(id_dossier=dossier, id_instructeur=person)
            description = f"{signataire.id_agent_autorisations.nom} {signataire.id_agent_autorisations.prenom}"
            enregistrer_action(dossier, instructeur, "Acte signé", description=description)
            changer_etape_si_differente(dossier, "Acte à envoyer", request.user, request,
                                       notify_after_commit=True)
            if suivi_token:
                tracking_cycle.confirm_signature(suivi_pk, suivi_token, user=request.user)

    except Exception:
        logger.exception("[DOSSIER %s] Transmission annulee ; copies NAS a verifier : %s / %s",
                         dossier.numero, abs_file_path_acte_signe,
                         locals().get('abs_file_path_rapportCA'))
        return redirect_error(request, "La transmission n’a pas pu être confirmée. "
                              "Rechargez la page pour vérifier l’état du dossier avant de réessayer. "
                              "Les PDF déjà copiés dans Actes sont conservés.")

    return redirect(request.META.get("HTTP_REFERER", "/"))


@require_POST
@login_required
def classer_le_dossier_comme_accepte(request):
    dossier_id_ds = request.POST.get("dossierId")
    motivation = request.POST.get("motivation", "").strip()
    justificatif = request.FILES.get("justificatif")
    format_justificatif = None
    nature_justificatif = None

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[ACCEPTATION DOSSIER] User={request.user} : ID DS manquant.")
        return redirect_error(request, "❌ Impossible de classer le dossier comme accepté : ID DS manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "ACCEPTATION DOSSIER", id_ds=dossier_id_ds)
    if err:
        return err

    doit_accepter_sur_ds = (
        dossier.present_sur_ds and dossier.id_etat_dossier.nom != "accepte"
    )

    if doit_accepter_sur_ds and not motivation:
        logger.warning(
            f"[DOSSIER {dossier.numero}] Classement comme accepté par {request.user} : "
            "message d'acceptation manquant."
        )
        return redirect_error(
            request,
            "Un message est requis pour classer le dossier comme accepté.",
        )

    if justificatif and doit_accepter_sur_ds:
        if justificatif.size > 10 * 1024 * 1024:
            return redirect_error(
                request,
                "Le justificatif dépasse la taille maximale autorisée de 10 Mo.",
            )

        extension = os.path.splitext(justificatif.name)[1].lstrip(".").lower()
        format_justificatif = DocumentFormat.objects.filter(
            format__iexact=extension
        ).first()
        if not format_justificatif:
            return redirect_error(
                request,
                f"Le format du justificatif « {extension or 'sans extension'} » n'est pas reconnu.",
            )

        nature_justificatif = DocumentNature.objects.filter(
            nature__iexact="Annexe instructeur"
        ).first()
        if not nature_justificatif:
            logger.error(
                f"[DOSSIER {dossier.numero}] Nature 'Annexe instructeur' introuvable "
                "pour archiver le justificatif de l'acceptation."
            )
            return redirect_error(
                request,
                "Impossible de préparer l'archivage du justificatif. Contactez le support.",
            )

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Classer comme accepté")
    if err:
        return err

    # Le classement rapide doit aussi terminer réellement le dossier sur DN.
    if doit_accepter_sur_ds:
        if (
            dossier.id_etat_dossier.nom == "en_construction"
            and dossier.id_etape_dossier.etape in ["En pré-instruction", "À affecter"]
        ):
            result = passer_en_instruction_ds(dossier.id_ds, instructeur)
            if not result.get("success"):
                logger.error(
                    f"[DOSSIER {dossier.numero}] Échec du passage en instruction sur DN "
                    f"avant acceptation par {request.user} : {result.get('message')}"
                )
                return redirect_error(
                    request,
                    "Erreur lors du passage en instruction sur Démarche Numérique. Contactez le support.",
                )

        result = accepter_dossier_ds(
            dossier.id_ds,
            instructeur,
            motivation,
            justificatif,
        )
        if not result.get("success"):
            logger.error(
                f"[DOSSIER {dossier.numero}] Échec de l'acceptation sur DN par "
                f"{request.user} : {result.get('message')}"
            )
            return redirect_error(
                request,
                "Erreur lors de l'acceptation du dossier sur Démarche Numérique. Contactez le support.",
            )

        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "accepte"
        )

        if justificatif:
            try:
                _archiver_justificatif_classement(
                    dossier,
                    justificatif,
                    format_justificatif,
                    nature_justificatif,
                    request.user,
                    type_decision="acceptation",
                )
            except Exception as e:
                logger.error(
                    f"[DOSSIER {dossier.numero}] L'acceptation a réussi sur DN, mais son "
                    f"justificatif n'a pas pu être archivé localement : {e}"
                )
                messages.warning(
                    request,
                    "Le dossier a été accepté sur Démarche Numérique, mais le justificatif "
                    "n'a pas pu être archivé sur la page du dossier.",
                )

        # Pour une manifestation sportive liée, rendre également l'avis favorable sur DM.
        contexte_dm, erreur_dm = _get_contexte_dossier_dm(
            dossier,
            request,
            logger,
            "Classement comme accepté",
            "Le dossier a bien été accepté sur Démarche Numérique",
            "l'avis n'a pas pu être rendu sur Déclaration Manifestations",
        )
        if erreur_dm:
            return erreur_dm
        if contexte_dm:
            _, erreur_dm = _soumettre_avis_dm(
                dossier=dossier,
                request=request,
                logger=logger,
                action_log="Classement comme accepté",
                message_succes_dn="Le dossier a bien été accepté sur Démarche Numérique",
                contexte_dm=contexte_dm,
                code_avis_dm=1,
                libelle_avis_dm="favorable",
                etape_cible_label="Accepté",
                motivation=motivation,
            )
            if erreur_dm:
                return erreur_dm


    # --- Mise à jour document publié au RAA ---
    documents_du_dossier = DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_statut", "id_document__id_nature")

    for lien in documents_du_dossier:
        doc = lien.id_document
        try:
            if doc.id_statut and doc.id_statut.statut.lower() == "envoyé" and not doc.publie_au_raa and doc.id_nature.publication_raa_requise:
                doc.publie_au_raa = True
                doc.save()
                logger.info(f"[DOSSIER {dossier.numero}] Document {doc.titre} publié au RAA par {request.user}.")

        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] Erreur lors de la MAJ publié_au_raa ({request.user}) pour le Document {doc.id} : {e}")
            return redirect_error(request, f"❌ Erreur lorsqu'on tente d'indiquer la bonne publication au RAA du document {doc.titre}. Contactez le support.")


    # --- Mise à jour Date Fin Instruction ---
    try:
        dossier.date_fin_instruction = timezone.now()
        dossier.save()
    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Erreur MAJ date_fin_instruction par {request.user} (date = {timezone.now()}) : {e}")
        messages.error(request, "❌ Erreur lors de la mise à jour de la date de fin d’instruction. Contactez le support.")
        # on continue


    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "Accepté", request, break_si_erreur=True)
    if err:
        return err

    if dossier.present_sur_ds:
        safe_update_etat(dossier, "accepte", request, break_si_erreur=False)

    #Dossier Action
    safe_enregistrer_action(dossier, instructeur, "Classé comme accepté", request)
    if not doit_accepter_sur_ds:
        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "accepte"
        )

    return redirect(request.META.get("HTTP_REFERER", "/"))


@require_POST
@login_required
def classer_le_dossier_comme_annule(request):
    dossier_id_ds = request.POST.get("dossierId")
    motivation = request.POST.get("motivation", "").strip()
    justificatif = request.FILES.get("justificatif")
    format_justificatif = None
    nature_justificatif = None

    if not dossier_id_ds:
        logger.error(f"[ANNULATION DOSSIER] User={request.user} : ID DS manquant.")
        return redirect_error(
            request,
            "Impossible de classer le dossier comme annulé : ID DS manquant. Contactez le support.",
        )

    dossier, err = get_dossier_or_redirect(
        request,
        "ANNULATION DOSSIER",
        id_ds=dossier_id_ds,
    )
    if err:
        return err

    if (
        "Classer comme annulé" not in get_actions_possibles(dossier)
        or not (
            request.user.is_superuser
            or est_autorise_a_changer_etape(request.user, dossier)
            or peut_annuler_en_instruction_comme_receptionniste(request.user, dossier)
        )
    ):
        return redirect_error(request, "Vous n'avez pas les droits nécessaires pour classer ce dossier comme annulé.")

    etapes_autorisees = {
        "À affecter",
        "En pré-instruction",
        "En instruction",
        "Accepté",
        "Refusé",
        "Non soumis à autorisation",
    }
    etape_actuelle = getattr(dossier.id_etape_dossier, "etape", None)
    if etape_actuelle not in etapes_autorisees:
        logger.warning(
            f"[DOSSIER {dossier.numero}] Tentative de classement comme annulé "
            f"depuis l'étape '{etape_actuelle}' par {request.user}."
        )
        return redirect_error(
            request,
            "Ce dossier ne peut pas être classé comme annulé depuis son étape actuelle.",
        )

    doit_classer_sur_ds = (
        dossier.present_sur_ds
        and etape_actuelle in {"À affecter", "En pré-instruction", "En instruction"}
    )

    if justificatif and doit_classer_sur_ds:
        if justificatif.size > 10 * 1024 * 1024:
            return redirect_error(
                request,
                "Le justificatif dépasse la taille maximale autorisée de 10 Mo.",
            )

        extension = os.path.splitext(justificatif.name)[1].lstrip(".").lower()
        format_justificatif = DocumentFormat.objects.filter(format__iexact=extension).first()
        if not format_justificatif:
            return redirect_error(
                request,
                f"Le format du justificatif « {extension or 'sans extension'} » n'est pas reconnu.",
            )

        nature_justificatif = DocumentNature.objects.filter(
            nature__iexact="Annexe instructeur"
        ).first()
        if not nature_justificatif:
            logger.error(
                f"[DOSSIER {dossier.numero}] Nature 'Annexe instructeur' introuvable "
                "pour archiver le justificatif de l'annulation."
            )
            return redirect_error(
                request,
                "Impossible de préparer l'archivage du justificatif. Contactez le support.",
            )

    instructeur, err = get_instructeur_or_redirect(
        request,
        numero_dossier=dossier.numero,
        action="Classer comme annulé",
    )
    if err:
        return err

    if doit_classer_sur_ds:
        if (
            dossier.id_etat_dossier.nom == "en_construction"
            and etape_actuelle in {"À affecter", "En pré-instruction"}
        ):
            result = passer_en_instruction_ds(dossier.id_ds, instructeur)
            if not result.get("success"):
                logger.error(
                    f"[DOSSIER {dossier.numero}] Échec du passage en instruction sur DN "
                    f"avant annulation par {request.user} : {result.get('message')}"
                )
                return redirect_error(
                    request,
                    "Erreur lors du passage en instruction sur Démarche Numérique. Contactez le support.",
                )

        result = classer_sans_suite_ds(
            dossier.id_ds,
            instructeur,
            motivation,
            justificatif,
        )
        if not result.get("success"):
            logger.error(
                f"[DOSSIER {dossier.numero}] Échec du classement sans suite sur DN avant "
                f"annulation par {request.user} : {result.get('message')}"
            )
            return redirect_error(
                request,
                "Erreur lors du classement sans suite sur Démarche Numérique. Contactez le support.",
            )

        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "annule"
        )

        if justificatif:
            try:
                _archiver_justificatif_classement(
                    dossier,
                    justificatif,
                    format_justificatif,
                    nature_justificatif,
                    request.user,
                    type_decision="classement comme annulé",
                )
            except Exception as e:
                logger.error(
                    f"[DOSSIER {dossier.numero}] Le classement sans suite a réussi sur DN, "
                    f"mais le justificatif de l'annulation n'a pas pu être archivé localement : {e}"
                )
                messages.warning(
                    request,
                    "Le dossier a été classé sans suite sur Démarche Numérique, mais le "
                    "justificatif n'a pas pu être archivé sur la page du dossier.",
                )

    liaison_dm = None
    if dossier.id_demarche.type == "Manifestations sportives":
        liaison_dm = DossierManifestationLiaison.objects.filter(
            id_dossier=dossier
        ).first()

    if liaison_dm:
        contexte_dm, erreur = _get_contexte_dossier_dm(
            dossier=dossier,
            request=request,
            logger=logger,
            action_log="Classement comme annulé",
            message_succes_dn=(
                "Le dossier a bien été classé sans suite sur Démarche Numérique"
                if doit_classer_sur_ds
                else "Le dossier a bien été traité côté Démarche Numérique"
            ),
            message_erreur_dm=(
                "une erreur est survenue lors de l'archivage sans avis sur "
                "Déclaration Manifestations"
            ),
        )
        if erreur:
            return erreur

        _, erreur = _soumettre_avis_dm(
            dossier=dossier,
            request=request,
            logger=logger,
            action_log="Classement comme annulé",
            message_succes_dn=(
                "Le dossier a bien été classé sans suite sur Démarche Numérique"
                if doit_classer_sur_ds
                else "Le dossier a bien été traité côté Démarche Numérique"
            ),
            contexte_dm=contexte_dm,
            code_avis_dm=0,
            libelle_avis_dm="non répondu",
            etape_cible_label="Annulé",
            motivation=motivation,
        )
        if erreur:
            return erreur

    err = safe_update_etape(dossier, "Annulé", request, break_si_erreur=True)
    if err:
        return err

    if doit_classer_sur_ds:
        safe_update_etat(dossier, "sans_suite", request, break_si_erreur=False)

    safe_enregistrer_action(dossier, instructeur, "Classé comme annulé", request)
    if not doit_classer_sur_ds:
        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "annule"
        )
    messages.success(request, f"Le dossier {dossier.numero} a été classé comme annulé.")

    if etape_actuelle == "À affecter":
        return redirect(reverse("instruction_dossier", args=[dossier.numero]))

    return redirect(request.META.get("HTTP_REFERER", "/"))




@require_POST
@login_required
def classer_le_dossier_comme_refuse(request):
    dossier_id_ds = request.POST.get("dossierId")
    motivation = request.POST.get("motivation", "").strip()
    justificatif = request.FILES.get("justificatif")
    format_justificatif = None
    nature_justificatif = None

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[REFUS DOSSIER] User={request.user} : ID DS manquant.")
        return redirect_error(request, "❌ Impossible de classer le dossier comme refusé : ID DS manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "REFUS DOSSIER", id_ds=dossier_id_ds)
    if err:
        return err

    doit_refuser_sur_ds = (dossier.present_sur_ds and dossier.id_etat_dossier.nom != "refuse")

    if doit_refuser_sur_ds and not motivation:
        logger.warning(f"[DOSSIER {dossier.numero}] Classement comme refusé par {request.user} : justification manquante.")
        return redirect_error(request, "Une justification est requise pour classer le dossier comme refusé.",)

    if justificatif and doit_refuser_sur_ds:
        if justificatif.size > 10 * 1024 * 1024:
            return redirect_error(request, "Le justificatif dépasse la taille maximale autorisée de 10 Mo.",)

        extension = os.path.splitext(justificatif.name)[1].lstrip(".").lower()
        format_justificatif = DocumentFormat.objects.filter(format__iexact=extension).first()
        if not format_justificatif:
            return redirect_error(request, f"Le format du justificatif « {extension or 'sans extension'} » n'est pas reconnu.",)

        nature_justificatif = DocumentNature.objects.filter(nature__iexact="Annexe instructeur").first()
        if not nature_justificatif:
            logger.error(f"[DOSSIER {dossier.numero}] Nature 'Annexe instructeur' introuvable pour archiver le justificatif du refus.")
            return redirect_error(request, "Impossible de préparer l'archivage du justificatif. Contactez le support.",)

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Classer comme refusé")
    if err:
        return err

    # ==========================================
    # --- Actions côté Démarche Numérique ---
    # ==========================================
    if doit_refuser_sur_ds:
        if (
            dossier.id_etat_dossier.nom == "en_construction"
            and dossier.id_etape_dossier.etape in ["En pré-instruction", "À affecter"]
        ):
            result = passer_en_instruction_ds(dossier.id_ds, instructeur)
            if not result.get("success"):
                logger.error(
                    f"[DOSSIER {dossier.numero}] Échec du passage en instruction sur DN "
                    f"avant refus par {request.user} : {result.get('message')}"
                )
                return redirect_error(
                    request,
                    "Erreur lors du passage en instruction sur Démarche Numérique. "
                    "Contactez le support.",
                )

        result = refuser_dossier_ds(dossier.id_ds, instructeur, motivation, justificatif,)
        if not result.get("success"):
            logger.error(
                f"[DOSSIER {dossier.numero}] Échec du refus sur DN par {request.user} : "
                f"{result.get('message')}"
            )
            return redirect_error(
                request,
                "Erreur lors du refus du dossier sur Démarche Numérique. Contactez le support.",
            )

        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "refuse"
        )

        if justificatif:
            try:
                _archiver_justificatif_classement(
                    dossier,
                    justificatif,
                    format_justificatif,
                    nature_justificatif,
                    request.user,
                    type_decision="refus",
                )
            except Exception as e:
                logger.error(f"[DOSSIER {dossier.numero}] Le refus a réussi sur DN, mais son justificatif n'a pas pu être archivé localement : {e}")
                messages.warning(
                    request,
                    "Le dossier a été refusé sur Démarche Numérique, mais le justificatif "
                    "n'a pas pu être archivé sur la page du dossier.",
                )

        # Pour une manifestation sportive liée, rendre également l'avis défavorable sur DM.
        contexte_dm, erreur_dm = _get_contexte_dossier_dm(
            dossier,
            request,
            logger,
            "Classement comme refusé",
            "Le dossier a bien été refusé sur Démarche Numérique",
            "l'avis n'a pas pu être rendu sur Déclaration Manifestations",
        )
        if erreur_dm:
            return erreur_dm
        if contexte_dm:
            _, erreur_dm = _soumettre_avis_dm(
                dossier=dossier,
                request=request,
                logger=logger,
                action_log="Classement comme refusé",
                message_succes_dn="Le dossier a bien été refusé sur Démarche Numérique",
                contexte_dm=contexte_dm,
                code_avis_dm=2,
                libelle_avis_dm="défavorable",
                etape_cible_label="Refusé",
                motivation=motivation,
            )
            if erreur_dm:
                return erreur_dm

    # --- Mise à jour document publié au RAA ---
    documents_du_dossier = DossierDocument.objects.none()
    if dossier.id_etape_dossier.etape == "À publier au RAA":
        documents_du_dossier = DossierDocument.objects.filter(
            id_dossier=dossier
        ).select_related("id_document__id_statut", "id_document__id_nature")

    for lien in documents_du_dossier:
        doc = lien.id_document
        try:
            if doc.id_statut and doc.id_statut.statut.lower() == "envoyé" and not doc.publie_au_raa and doc.id_nature.publication_raa_requise:
                doc.publie_au_raa = True
                doc.save()
                logger.info(f"[DOSSIER {dossier.numero}] Document {doc.titre} publié au RAA par {request.user}.")

        except Exception as e:
            logger.error(f"[DOSSIER {dossier.numero}] Erreur lors de la MAJ publié_au_raa ({request.user}) pour le Document {doc.id} : {e}")
            return redirect_error(request, f"❌ Erreur lorsqu'on tente d'indiquer la bonne publication au RAA du document {doc.titre}. Contactez le support.")


    # --- Mise à jour Date Fin Instruction ---
    try:
        dossier.date_fin_instruction = timezone.now()
        dossier.save()
    except Exception as e:
        logger.error(f"[DOSSIER {dossier.numero}] Erreur MAJ date_fin_instruction par {request.user} (date = {timezone.now()}) : {e}")
        messages.error(request, "❌ Erreur lors de la mise à jour de la date de fin d’instruction. Contactez le support.")
        # on continue


    # --- Mise à jour Étape ---
    err = safe_update_etape(dossier, "Refusé", request, break_si_erreur=True)
    if err:
        return err

    if dossier.present_sur_ds:
        safe_update_etat(dossier, "refuse", request, break_si_erreur=False)

    # Dossier Action
    safe_enregistrer_action(dossier, instructeur, "Classé comme refusé", request)
    if not doit_refuser_sur_ds:
        _enregistrer_motif_decision_sans_bloquer(
            request, dossier, motivation, "refuse"
        )

    return redirect(request.META.get("HTTP_REFERER", "/"))




####################################################
###             ACTE D'ACCEPTATION               ###
####################################################
@login_required
@require_POST
def envoyer_l_acte(request):

    dossier_id_ds = request.POST.get("dossierId")
    dossier_numero = request.POST.get("dossier_numero")
    motivation = request.POST.get("motivation", "Votre demande a été acceptée.")
    document_id = request.POST.get("document_id_existant")  #ID du Doc à envoyer
    rapportCA_id = request.POST.get("rapportCA_id")
    nature_document = request.POST.get("nature_document")
    publieur_raa_id = request.POST.get("choix-publieur-raa") # id Instructeur

    partager_par_mail = (
        request.POST.get("partager_par_mail_choice")
        or request.POST.get("partager_par_mail")
    ) == "oui"
    if partager_par_mail:
        emails_mail_valides = []
        for email in request.POST.getlist("emails_copie[]"):
            email = (email or "").strip()
            if not email:
                continue
            try:
                validate_email(email)
            except ValidationError:
                continue
            emails_mail_valides.append(email)

        if not emails_mail_valides:
            return redirect_error(
                request,
                "❌ Vous devez renseigner au moins un destinataire valide pour partager l’acte par mail.",
            )

        taille_max_annexe_mail = 10 * 1024 * 1024
        for annexe_mail in request.FILES.getlist("annexes_mail"):
            if annexe_mail.size > taille_max_annexe_mail:
                return redirect_error(
                    request,
                    f"❌ La pièce jointe « {annexe_mail.name} » dépasse la taille maximale autorisée de 10 Mo.",
                )

    transmettre_annexes_ds = request.POST.get("transmettre_annexes_ds") == "oui"
    annexes_ds = request.FILES.getlist("annexes_ds") if transmettre_annexes_ds else []
    taille_max_annexe_ds = 10 * 1024 * 1024
    taille_max_totale_annexes_ds = 10 * 1024 * 1024
    for annexe_ds in annexes_ds:
        if annexe_ds.size > taille_max_annexe_ds:
            return redirect_error(
                request,
                f"❌ L’annexe « {annexe_ds.name} » dépasse la taille maximale autorisée de 10 Mo.",
            )

    if sum(annexe_ds.size for annexe_ds in annexes_ds) > taille_max_totale_annexes_ds:
        return redirect_error(
            request,
            "❌ La taille totale des annexes dépasse la limite maximale autorisée de 10 Mo.",
        )

    root_folder = os.path.join(os.environ.get("NAS_ROOT"))

    # ============================
    #        VÉRIFICATIONS
    # ============================

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[ENVOYER ACTE] User={request.user} : ID DS manquant.")
        return redirect_error(request, "❌ Impossible d'envoyer l'acte : ID DS manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "ENVOYER ACTE", id_ds=dossier_id_ds)
    if err:
        return err

    if annexes_ds and not dossier.present_sur_ds:
        return redirect_error(
            request,
            "❌ Impossible de transmettre les annexes : ce dossier n’est pas présent sur Démarche Numérique.",
        )

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Envoyer l'acte")
    if err:
        return err

    # --- Nature de l'acte ---
    if not nature_document:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Nature du document {document_id} (Statut : À envoyer) manquante dans le formulaire.")
        return redirect_error(request,"❌ La nature (Arrêté, Délibération...) de l’acte à envoyer est manquante. Contactez le support.")

    nature_obj = get_type_acte(nature_document)
    nature_document = nature_obj.nature if nature_obj else nature_document
    if not nature_obj:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) - Document id={document_id} : Nature {nature_document} introuvable.")
        return redirect_error(request,f"❌ La nature de document '{nature_document}' est introuvable en base. Contactez le support.")
    
    # --- Publieur RAA ---
    if nature_obj.publication_raa_requise :
        if not publieur_raa_id :
            return redirect_error(request,"❌ Vous devez choisir la personne chargée de publier l’acte au RAA.")
        
        publieur_raa = Instructeur.objects.filter(id=publieur_raa_id).first()
        if not publieur_raa:
            logger.error(f"[DOSSIER {dossier_numero}] Échec envoi acte ({request.user}) : Publieur RAA introuvable (id={publieur_raa_id}).")
            return redirect_error(request, f"❌ Publieur.se RAA introuvable en base. Contactez le support.")

    # --- Document à envoyer ---
    if not document_id:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : ID du document signé (Statut : À envoyer) manquant dans le formulaire.")
        return redirect_error(request,"❌ L'acte signé à envoyer est introuvable depuis l'application (ID du document NULL). Contactez le support.")

    document = Document.objects.filter(id=document_id).select_related("id_format", "id_nature").first()
    if not document:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Document id={document_id} (Statut : À envoyer) introuvable.")
        return redirect_error(request,"❌ Le document signé à envoyer est introuvable en base. Contactez le support.")
    
    if document.id_nature_id != nature_obj.pk:
        return redirect_error(request, "❌ Le type d’acte ne correspond pas au document à envoyer.")

    # --- Format de l'acte ---
    if not document.id_format or not document.id_format.format:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Format du Document id={document.id} (Statut : À envoyer) introuvable.")
        return redirect_error(request,"❌ Le format du document signé est introuvable en base. Contactez le support.")

    # --- Statut "Envoyé"
    statut_envoye = DocumentStatut.objects.filter(statut__iexact="envoyé").first()
    if not statut_envoye:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Statut 'Envoyé' introuvable.")
        return redirect_error(request, "❌ Statut 'Envoyé' introuvable en base. Contactez le support.")
        

    # ===================================================
    #            LECTURE DE L'ACTE SIGNÉ
    # ===================================================
    try:
        # Construire l’emplacement de stockage
        dossier_path = dossier.emplacement
        emplacement_relatif_dossier_acte = os.path.join(dossier_path, 'Actes/')
        emplacement_absolu_dossier_acte = os.path.join(os.environ.get("NAS_ROOT"), emplacement_relatif_dossier_acte)

        emplacement_doc = os.path.join(emplacement_relatif_dossier_acte, f"{document.titre}")
        full_path_doc = os.path.join(os.environ.get("NAS_ROOT"), emplacement_doc)

        if partager_par_mail:
            taille_max_mail_mo = int(os.getenv("EMAIL_MAX_MESSAGE_SIZE_MB", "10"))
            taille_max_mail = taille_max_mail_mo * 1024 * 1024
            taille_acte = smbclient.path.getsize(full_path_doc)
            taille_annexes = sum(
                annexe.size for annexe in request.FILES.getlist("annexes_mail")
            )
            # Les pièces jointes MIME en base64 ajoutent environ 33 % de volume.
            taille_estimee = int((taille_acte + taille_annexes) * 4 / 3) + 512 * 1024
            if taille_estimee > taille_max_mail:
                return redirect_error(
                    request,
                    "❌ L’acte et les annexes dépassent la taille totale autorisée pour un mail "
                    f"({taille_max_mail_mo} Mo).",
                )


        # Définir le Content Type à partir du Format du Doc
        format_str = document.id_format.format.lower()
        if format_str == 'pdf':
            content_type = 'application/pdf'
        elif format_str in ['jpg', 'jpeg']:
            content_type = 'image/jpeg'
        elif format_str == 'png':
            content_type = 'image/png'
        else:
            content_type = 'application/octet-stream'

        try:
            with smbclient.open_file(full_path_doc, mode="rb") as f:
                fichier = SimpleUploadedFile(name=document.titre, content=f.read(), content_type=content_type)

        except Exception as e:
            logger.error(f"[DOSSIER {dossier_numero}] Échec envoi acte ({request.user}) : Impossible de lire le fichier {full_path_doc} : {e}")
            return redirect_error(request,"❌ Impossible de lire le fichier de l’acte sur le serveur. Contactez le support.")
        

        # --- Vérification Format de l'acte ---
        nom, extension = os.path.splitext(fichier.name)
        ext = extension.lstrip('.').lower()
        format_obj = DocumentFormat.objects.filter(format__iexact=ext).first()
        if not format_obj:
            logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) - Document id={document_id} : Format {ext} introuvable.")
            return redirect_error(request,f"❌ Le format de document '{ext}' est introuvable en base. Contactez le support.")
    

        # ============================================
        #      ACCEPTATION DU DOSSIER SUR DS
        # ============================================
        if dossier.present_sur_ds :
            result = accepter_dossier_ds(dossier_id_ds, instructeur, motivation, fichier)
        
            if result["success"]:
                loggerDS.info(f"[DOSSIER {dossier_numero}] accepté avec succès par {instructeur}")

                _enregistrer_motif_decision_sans_bloquer(
                    request, dossier, motivation, "accepte"
                )

                erreur_annexes_ds = _envoyer_annexes_decision_sur_ds(
                    dossier=dossier,
                    instructeur=instructeur,
                    annexes=annexes_ds,
                    user_email=request.user.email,
                )
                if erreur_annexes_ds:
                    return redirect_error(request, erreur_annexes_ds)

            else:
                logger.error(f"[DOSSIER {dossier_numero}] Erreur lors de l'acceptation du dossier sur DS par {instructeur} : {result['message']}")
                return redirect_error(request, f"Erreur lors de l'acceptation du dossier sur Démarche Numérique. Contactez le support.")



        try :
            with transaction.atomic():
                # -------------------------------------------------------
                # Ajout de la personne chargée de publier l'acte au RAA
                # ------------------------------------------------------
                if nature_obj.publication_raa_requise :
                    err = set_dossier_role(DossierPublicationRAA, dossier, publieur_raa, "Publieur RAA", request)
                    if err:
                        return err
                

                # ============================================
                #     MISE À JOUR ÉTAPE / ÉTAT / ACTION
                # ============================================
                # --- Mise à jour Étape ---
                if not nature_obj.publication_raa_requise :
                    # On classe le dossier comme accepté
                    err = safe_update_etape(dossier, "Accepté", request, break_si_erreur=True)
                    if err:
                        return err
                    
                else :
                    safe_update_etape(dossier, "À publier au RAA", request, break_si_erreur=False) # On continue si Erreur

                # --- Mise à jour État ---
                safe_update_etat(dossier, "accepte", request, break_si_erreur=False) # On continue si Erreur

                # --- Enregistrer Action ---
                from instruction.utils.document_utils import description_documents_envoyes
                documents_du_dossier = list(DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_statut", "id_document__id_nature"))
                safe_enregistrer_action(dossier, instructeur, "Acte envoyé", request,
                                        description=description_documents_envoyes(documents_du_dossier))
                if not nature_obj.publication_raa_requise :
                    safe_enregistrer_action(dossier, instructeur, "Classé comme accepté", request)

                

                # ==============================================
                #     Mise à jour Doc "À envoyer" --> "Envoyé"
                # ==============================================

                for lien in documents_du_dossier:
                    doc = lien.id_document
                    statut = doc.id_statut.statut.lower() if doc.id_statut else ""

                    if statut == "à envoyer":
                        try:
                            doc.id_statut = statut_envoye
                            doc.save()
                            logger.info(f"[DOSSIER {dossier.numero}] Statut de {doc.id_nature.nature} '{doc.titre}' mis à jour → Envoyé.")
                        except Exception as e:
                            logger.error(f"[DOSSIER {dossier.numero}] Envoi acte ({request.user}) : Erreur MAJ statut (À Envoyer → Envoyé) du document {doc.id} : {e}")
                    
                    # On considère que la délibération du CA a été publiée au RAA
                    if doc.id_nature.est_acte and doc.id_nature.mode_publication_raa == DocumentNature.PublicationRAA.DEJA_REALISEE :
                        doc.publie_au_raa = True
                        doc.save()

        except Exception as e:
            logger.error(f"[DOSSIER {dossier_numero}] Envoi acte d'acceptation ({request.user}) - Document id={document_id} : Acte bien envoyé sur Démarche Numérique mais erreur lors de la mise à jour de la base locale : {e}")
            return redirect_error(request, "Acte bien envoyé sur Démarche Numérique mais erreur lors de la mise à jour de la base locale. Contactez le support.")




        # ==============================================
        #     Envoyer une copie de l'acte par Mail
        # ==============================================
        """
        partager_par_mail = request.POST.get("partager_par_mail")  # "oui" ou "non"
        emails = request.POST.getlist("emails_copie[]")

        emails_nouveaux = request.POST.getlist("email_contact[]")
        emails_selectionnes_lower = { (e or "").strip().lower() for e in emails }
        noms = request.POST.getlist("nom_contact[]")
        prenoms = request.POST.getlist("prenom_contact[]")
        types = request.POST.getlist("type_contact[]")
        raisons = request.POST.getlist("raison_sociale[]")
        motivation_copie_mail = request.POST.get("motivation_copie_mail")
        """

        erreur = envoyer_copie_document_par_mail(
            request=request,
            dossier=dossier,
            document=document,
            nature_document=nature_document,
            logger=logger,
            type_mail="Envoi de l'acte",
            libelle_log="Envoi acte",
            template_name="mail_en_copie",
        )
        if erreur:
            return erreur


        # =================================================================
        # --- RENDRE AVIS + DÉPOSER ACTE SUR DECLARATION MANIFESTATIONS ---
        # =================================================================
        try :
            
            # ----------------------------------
            # Récupération Dossier DM et Avis DM
            # ----------------------------------
            contexte_dm, erreur = _get_contexte_dossier_dm(
                dossier=dossier,
                request=request,
                logger=logger,
                action_log="Envoi acte d'acceptation",
                message_succes_dn="Le dossier a bien été accepté sur Démarche Numérique",
                message_erreur_dm="un problème est survenu lors du dépôt de l'avis favorable sur Déclaration Manifestations",
            )
            if erreur:
                return erreur

            # -------------------------------------
            # Rendre l'avis sur DM + maj de la base
            # -------------------------------------
            if contexte_dm:
                resultat_dm, erreur = _soumettre_avis_dm(
                    dossier=dossier,
                    request=request,
                    logger=logger,
                    action_log="Envoi acte d'acceptation",
                    message_succes_dn="Le dossier a bien été accepté sur Démarche Numérique",
                    contexte_dm=contexte_dm,
                    code_avis_dm=1,  # 0-None, 1-favorable, 2-défavorable, 3-non concerné
                    libelle_avis_dm="favorable",
                    etape_cible_label="Accepté",
                    motivation=motivation,
                )
                if erreur:
                    return erreur
                
                # ---------------------------------
                # DÉPOSER ACTE SUR DM ET SUR LE NAS
                # ---------------------------------
                if resultat_dm:
                    erreur = _deposer_acte_sur_dm(request, resultat_dm, document, fichier, root_folder)
                    if erreur:
                        return erreur
        


        except Exception as e:
            logger.error(f"[DOSSIER {dossier_numero}] Envoi acte d'acceptation ({request.user}) : "
                         f"Erreur lors de la soumission de l'avis 'favorable' sur Déclaration Manifestations : {e}")
            
            return redirect_error(request, "Le dossier a bien été accepté sur Démarche Numérique, "
                                    f"mais l'avis n'a pas pu être rendu sur Déclaration Manifestations. Contactez le support.")
            


    except Exception as e:
        logger.error(f"[DOSSIER {dossier_numero}] Erreur lors de l’acceptation du dossier par {instructeur.email}: {str(e)}")
        return redirect_error(request, f"[DOSSIER {dossier_numero}] Erreur lors de l’acceptation du dossier sur DS par {instructeur.email}: {str(e)}")

    return redirect(request.META.get("HTTP_REFERER", "/"))




###############################################
###             ACTE DE REFUS               ###
###############################################
@login_required
@require_POST
def envoyer_l_acte_de_refus(request):

    dossier_id_ds = request.POST.get("dossierId")
    dossier_numero = request.POST.get("dossier_numero")
    motivation = request.POST.get("motivation", "Votre demande a été refusée.")
    document_id = request.POST.get("document_id_existant")  #ID du Doc à envoyer
    rapportCA_id = request.POST.get("rapportCA_id")
    nature_document = request.POST.get("nature_document")
    publieur_raa_id = request.POST.get("choix-publieur-raa") # id Instructeur

    partager_par_mail = (
        request.POST.get("partager_par_mail_choice")
        or request.POST.get("partager_par_mail")
    ) == "oui"
    if partager_par_mail:
        emails_mail_valides = []
        for email in request.POST.getlist("emails_copie[]"):
            email = (email or "").strip()
            if not email:
                continue
            try:
                validate_email(email)
            except ValidationError:
                continue
            emails_mail_valides.append(email)

        if not emails_mail_valides:
            return redirect_error(
                request,
                "❌ Vous devez renseigner au moins un destinataire valide pour partager l’acte par mail.",
            )

        for annexe_mail in request.FILES.getlist("annexes_mail"):
            if annexe_mail.size > 10 * 1024 * 1024:
                return redirect_error(
                    request,
                    f"❌ La pièce jointe « {annexe_mail.name} » dépasse la taille maximale autorisée de 10 Mo.",
                )

    transmettre_annexes_ds = request.POST.get("transmettre_annexes_ds") == "oui"
    annexes_ds = request.FILES.getlist("annexes_ds") if transmettre_annexes_ds else []
    taille_max_totale_annexes_ds = 10 * 1024 * 1024
    for annexe_ds in annexes_ds:
        if annexe_ds.size > 10 * 1024 * 1024:
            return redirect_error(
                request,
                f"❌ L’annexe « {annexe_ds.name} » dépasse la taille maximale autorisée de 10 Mo.",
            )
    if sum(annexe_ds.size for annexe_ds in annexes_ds) > taille_max_totale_annexes_ds:
        return redirect_error(
            request,
            "❌ La taille totale des annexes dépasse la limite maximale autorisée de 10 Mo.",
        )

    root_folder = os.path.join(os.environ.get("NAS_ROOT"))

    # ============================
    #        VÉRIFICATIONS
    # ============================

    # --- Vérification dossierId ---
    if not dossier_id_ds:
        logger.error(f"[ENVOYER ACTE] User={request.user} : ID DS manquant.")
        return redirect_error(request, "❌ Impossible d'envoyer l'acte : ID DS manquant. Contactez le support.")

    # --- Récupération dossier ---
    dossier, err = get_dossier_or_redirect(request, "ENVOYER ACTE", id_ds=dossier_id_ds)
    if err:
        return err

    if annexes_ds and not dossier.present_sur_ds:
        return redirect_error(
            request,
            "❌ Impossible de transmettre les annexes : ce dossier n’est pas présent sur Démarche Numérique.",
        )

    # --- Récupération instructeur ---
    instructeur, err = get_instructeur_or_redirect(request, numero_dossier=dossier.numero, action="Envoyer l'acte")
    if err:
        return err

    # --- Nature de l'acte ---
    if not nature_document:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Nature du document {document_id} (Statut : À envoyer) manquante dans le formulaire.")
        return redirect_error(request,"❌ La nature (Arrêté, Délibération...) de l’acte à envoyer est manquante. Contactez le support.")

    nature_obj = get_type_acte(nature_document)
    nature_document = nature_obj.nature if nature_obj else nature_document
    if not nature_obj:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) - Document id={document_id} : Nature {nature_document} introuvable.")
        return redirect_error(request,f"❌ La nature de document '{nature_document}' est introuvable en base. Contactez le support.")
    
    # --- Publieur RAA ---
    if nature_obj.publication_raa_requise :
        if not publieur_raa_id :
            return redirect_error(request,"❌ Vous devez choisir la personne chargée de publier l’acte au RAA.")
        
        publieur_raa = Instructeur.objects.filter(id=publieur_raa_id).first()
        if not publieur_raa:
            logger.error(f"[DOSSIER {dossier_numero}] Échec envoi acte ({request.user}) : Publieur RAA introuvable (id={publieur_raa_id}).")
            return redirect_error(request, f"❌ Publieur.se RAA introuvable en base. Contactez le support.")

    # --- Document à envoyer ---
    if not document_id:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : ID du document signé (Statut : À envoyer) manquant dans le formulaire.")
        return redirect_error(request,"❌ L'acte signé à envoyer est introuvable depuis l'application (ID du document NULL). Contactez le support.")

    document = Document.objects.filter(id=document_id).select_related("id_format", "id_nature").first()
    if not document:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Document id={document_id} (Statut : À envoyer) introuvable.")
        return redirect_error(request,"❌ Le document signé à envoyer est introuvable en base. Contactez le support.")
    
    if document.id_nature_id != nature_obj.pk:
        return redirect_error(request, "❌ Le type d’acte ne correspond pas au document à envoyer.")

    # --- Format de l'acte ---
    if not document.id_format or not document.id_format.format:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Format du Document id={document.id} (Statut : À envoyer) introuvable.")
        return redirect_error(request,"❌ Le format du document signé est introuvable en base. Contactez le support.")

    # --- Statut "Envoyé"
    statut_envoye = DocumentStatut.objects.filter(statut__iexact="envoyé").first()
    if not statut_envoye:
        logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) : Statut 'Envoyé' introuvable.")
        return redirect_error(request, "❌ Statut 'Envoyé' introuvable en base. Contactez le support.")
        

    try:
        # Construire l’emplacement de stockage
        dossier_path = dossier.emplacement
        emplacement_relatif_dossier_acte = os.path.join(dossier_path, 'Actes/')
        emplacement_absolu_dossier_acte = os.path.join(os.environ.get("NAS_ROOT"), emplacement_relatif_dossier_acte)

        emplacement_doc = os.path.join(emplacement_relatif_dossier_acte, f"{document.titre}")
        full_path_doc = os.path.join(os.environ.get("NAS_ROOT"), emplacement_doc)

        if partager_par_mail:
            taille_max_mail_mo = int(os.getenv("EMAIL_MAX_MESSAGE_SIZE_MB", "10"))
            taille_max_mail = taille_max_mail_mo * 1024 * 1024
            taille_acte = smbclient.path.getsize(full_path_doc)
            taille_annexes = sum(
                annexe.size for annexe in request.FILES.getlist("annexes_mail")
            )
            taille_estimee = int((taille_acte + taille_annexes) * 4 / 3) + 512 * 1024
            if taille_estimee > taille_max_mail:
                return redirect_error(
                    request,
                    "❌ L’acte et les annexes dépassent la taille totale autorisée pour un mail "
                    f"({taille_max_mail_mo} Mo, encodage compris). Retirez une ou plusieurs annexes.",
                )


        # Définir le Content Type à partir du Format du Doc
        format_str = document.id_format.format.lower()
        if format_str in ['jpg', 'jpeg']:
            content_type = 'image/jpeg'
        elif format_str == 'png':
            content_type = 'image/png'
        elif format_str == 'pdf':
            content_type = 'application/pdf'
        else:
            content_type = 'application/octet-stream'

        try:
            with smbclient.open_file(full_path_doc, mode="rb") as f:
                fichier = SimpleUploadedFile(name=document.titre, content=f.read(), content_type=content_type)


        except Exception as e:
            logger.error(f"[DOSSIER {dossier_numero}] Échec envoi acte ({request.user}) : Impossible de lire le fichier {full_path_doc} : {e}")
            return redirect_error(request,"❌ Impossible de lire le fichier de l’acte sur le serveur. Contactez le support.")
        

        # --- Vérification Format de l'acte ---
        nom, extension = os.path.splitext(fichier.name)
        ext = extension.lstrip('.').lower()
        format_obj = DocumentFormat.objects.filter(format__iexact=ext).first()
        if not format_obj:
            logger.error(f"[DOSSIER {dossier_numero}] Envoi acte ({request.user}) - Document id={document_id} : Format {ext} introuvable.")
            return redirect_error(request,f"❌ Le format de document '{ext}' est introuvable en base. Contactez le support.")
    
        

        # ============================================
        #      REFUS DU DOSSIER SUR DS
        # ============================================
        if dossier.present_sur_ds :

            result = refuser_dossier_ds(dossier_id_ds, instructeur, motivation, fichier)
        
            if not result["success"]:
                logger.error(f"[DOSSIER {dossier_numero}] Erreur lors du refus du dossier sur DS par {instructeur} : {result['message']}")
                return redirect_error(request, f"Erreur lors du refus du dossier sur Démarche Numérique. Contactez le support.")
            _enregistrer_motif_decision_sans_bloquer(
                request, dossier, motivation, "refuse"
            )
            erreur_annexes_ds = _envoyer_annexes_decision_sur_ds(
                dossier=dossier,
                instructeur=instructeur,
                annexes=annexes_ds,
                user_email=request.user.email,
            )
            if erreur_annexes_ds:
                return redirect_error(request, erreur_annexes_ds)


        try :
            with transaction.atomic():

                # -------------------------------------------------------
                # Ajout de la personne chargée de publier l'acte au RAA
                # ------------------------------------------------------
                if nature_obj.publication_raa_requise :
                    err = set_dossier_role(DossierPublicationRAA, dossier, publieur_raa, "Publieur RAA", request)
                    if err:
                        return err
                

                # ============================================
                #     MISE À JOUR ÉTAPE / ÉTAT / ACTION
                # ============================================

                # --- Mise à jour Étape ---
                if not nature_obj.publication_raa_requise :
                    # On classe le dossier comme refusé
                    err = safe_update_etape(dossier, "Refusé", request, break_si_erreur=True)
                    if err:
                        return err
                    
                else :
                    safe_update_etape(dossier, "À publier au RAA", request, break_si_erreur=False) # On continue si Erreur

                # --- Mise à jour État ---
                safe_update_etat(dossier, "refuse", request, break_si_erreur=False) # On continue si Erreur

                # --- Enregistrer Action ---
                from instruction.utils.document_utils import description_documents_envoyes
                documents_du_dossier = list(DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_statut", "id_document__id_nature"))
                safe_enregistrer_action(dossier, instructeur, "Acte envoyé", request,
                                        description=description_documents_envoyes(documents_du_dossier))
                if not nature_obj.publication_raa_requise :
                    safe_enregistrer_action(dossier, instructeur, "Classé comme refusé", request)



                # ==============================================
                #     Mise à jour Doc "À envoyer" --> "Envoyé"
                # ==============================================

                for lien in documents_du_dossier:
                    doc = lien.id_document
                    statut = doc.id_statut.statut.lower() if doc.id_statut else ""

                    if statut == "à envoyer":
                        try:
                            doc.id_statut = statut_envoye
                            doc.save()
                            logger.info(f"[DOSSIER {dossier.numero}] Statut de {doc.id_nature.nature} '{doc.titre}' mis à jour → Envoyé.")
                        except Exception as e:
                            logger.error(f"[DOSSIER {dossier.numero}] Envoi acte ({request.user}) : Erreur MAJ statut (À Envoyer → Envoyé) du document {doc.id} : {e}")
                    
                    # On considère que la délibération du CA a été publiée au RAA
                    if doc.id_nature.est_acte and doc.id_nature.mode_publication_raa == DocumentNature.PublicationRAA.DEJA_REALISEE :
                        doc.publie_au_raa = True
                        doc.save()
        except Exception as e:
            logger.error(f"[DOSSIER {dossier_numero}] Envoi acte de refus ({request.user}) - Document id={document_id} : Acte bien envoyé sur Démarche Numérique mais erreur lors de la mise à jour de la base locale : {e}")
            return redirect_error(request, "Acte de refus bien envoyé sur Démarche Numérique mais erreur lors de la mise à jour de la base locale. Contactez le support.")


        # ==============================================
        #     Envoyer une copie de l'acte par Mail
        # ==============================================
        """
        partager_par_mail = request.POST.get("partager_par_mail")  # "oui" ou "non"
        emails = request.POST.getlist("emails_copie[]")

        emails_nouveaux = request.POST.getlist("email_contact[]")
        emails_selectionnes_lower = { (e or "").strip().lower() for e in emails }
        noms = request.POST.getlist("nom_contact[]")
        prenoms = request.POST.getlist("prenom_contact[]")
        types = request.POST.getlist("type_contact[]")
        raisons = request.POST.getlist("raison_sociale[]")
        motivation_copie_mail = request.POST.get("motivation_copie_mail")
        """

        erreur = envoyer_copie_document_par_mail(
            request=request,
            dossier=dossier,
            document=document,
            nature_document=nature_document,
            logger=logger,
            type_mail="Envoi de l'acte",
            libelle_log="Envoi acte",
            template_name="mail_en_copie",
        )
        if erreur:
            return erreur

       
        # =================================================================
        # --- RENDRE AVIS + DÉPOSER ACTE SUR DECLARATION MANIFESTATIONS ---
        # =================================================================
        try :
            
            # ----------------------------------
            # Récupération Dossier DM et Avis DM
            # ----------------------------------
            contexte_dm, erreur = _get_contexte_dossier_dm(
                dossier=dossier,
                request=request,
                logger=logger,
                action_log="Envoi acte de refus",
                message_succes_dn="Le dossier a bien été refusé sur Démarche Numérique",
                message_erreur_dm="un problème est survenu lors du dépôt de l'avis défavorable sur Déclaration Manifestations",
            )
            if erreur:
                return erreur

            # -------------------------------------
            # Rendre l'avis sur DM + maj de la base
            # -------------------------------------
            if contexte_dm:
                resultat_dm, erreur = _soumettre_avis_dm(
                    dossier=dossier,
                    request=request,
                    logger=logger,
                    action_log="Envoi acte de refus",
                    message_succes_dn="Le dossier a bien été refusé sur Démarche Numérique",
                    contexte_dm=contexte_dm,
                    code_avis_dm=2,  # 0-None, 1-favorable, 2-défavorable, 3-non concerné
                    libelle_avis_dm="défavorable",
                    etape_cible_label="Refusé",
                    motivation=motivation,
                )
                if erreur:
                    return erreur

                # ---------------------------------
                # DÉPOSER ACTE SUR DM ET SUR LE NAS
                # ---------------------------------
                if resultat_dm:
                    erreur = _deposer_acte_sur_dm(request, resultat_dm, document, fichier, root_folder)
                    if erreur:
                        return erreur

        except Exception as e:
            logger.error(f"[DOSSIER {dossier_numero}] Envoi acte de refus ({request.user}) : "
                         f"Erreur lors de la soumission de l'avis 'défavorable' sur Déclaration Manifestations : {e}")
            
            return redirect_error(request, "Le dossier a bien été refusé sur Démarche Numérique, "
                                    f"mais l'avis n'a pas pu être rendu sur Déclaration Manifestations. Contactez le support.")



    except Exception as e:
        logger.error(f"[DOSSIER {dossier_numero}] Erreur lors du refus du dossier par {instructeur.email}: {str(e)}")
        return redirect_error(request, f"[DOSSIER {dossier_numero}] Erreur lors du refus du dossier sur DS par {instructeur.email}: {str(e)}")

    return redirect(request.META.get("HTTP_REFERER", "/"))

