from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
import json, os
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from autorisations.models.models_instruction import Champ, DemarcheDateActiviteChamp, Dossier, DossierChamp, DossierManifSportive, DossierManifestationLiaison, DossierNote, EtapeDossier, EtatDossier, Message, SynchronisationEtat
from autorisations import settings
from autorisations.models.models_documents import Document, DossierManifSportiveDocument
from autorisations.models.models_utilisateurs import ContactExterne, DossierManifSportiveInstructeur, EmailOutbox, Groupeinstructeur, GroupeinstructeurDemarche, GroupeinstructeurInstructeur, Instructeur, TypeContactExterne
from autorisations.utils.nas_fonctions import _normalize_unc_path, creer_dossier_sur_nas
from declaration_manifestations.get_methods import get_access_token
from instruction.utils.dm import documents_deposes_sur_DM, reception_charger_contexte_avis_dm, reception_lire_donnees_formulaire_avis_dm, reception_preparer_emplacements_dossier_dm, reception_rendre_avis_et_mettre_a_jour_dm, reception_traiter_fichier_avis_dm, reception_verifier_acces_et_fichiers_avis_dm, user_est_autorise_a_agir_reception_manif_sportive, user_est_receptionniste_manif_sportive
from instruction.utils.avis_dm_utils import get_avis_dm_le_plus_recent
from instruction.utils.date_activite import extraire_date_debut_activite_dm
from instruction.utils.dossier_utils import ajouter_message_groupe_instructeur, get_actions_possibles_DM, redirect_error
from instruction.utils.utilisateurs_utils import envoyer_copie_document_par_mail, get_destinataires_relance_dm
from instruction.views.errors import dossier_introuvable
from notifications.service import compute_dedupe_key, create_EmailOutbox_DM, envoi_mail
from synchronisation.utils.instruction import archive_lier_dossier_dm_au_dossier_dn, lier_dossier_dm_au_dossier_dn

import logging

logger = logging.getLogger("ORM_DJANGO")


@login_required
def dossier_manif_sportive_sans_ds(request, numero):
    """
    Affichage en Reception des Dossiers DM (qui ne sont pas liés à un Dossier DN)
    """

    # Le contexte cartographique suit la vue consultée, pas l'étape courante
    # du dossier. Ainsi une consultation forcée depuis la réception conserve
    # bien la configuration « Pré-instruction · DM », même pour un dossier
    # déjà archivé.
    carto_contexte = (
        "instruction"
        if request.resolver_match.url_name == "dossier_manif_sportive_sans_ds_archive"
        else "preinstruction"
    )

    doss_manif_sportive = DossierManifSportive.objects.filter(
        numero_dossier_declaration_manifestations=numero
    ).first()
    if not doss_manif_sportive:
        return dossier_introuvable(request, numero, "DM")
    liaison_existante = DossierManifestationLiaison.objects.filter(
        id_dossier_manif=doss_manif_sportive,
    ).select_related("id_dossier__id_etape_dossier").first()
    if liaison_existante:
        dossier_dn = liaison_existante.id_dossier
        if dossier_dn.id_etape_dossier.etape == "À affecter":
            return redirect(
                reverse("preinstruction_dossier", kwargs={"numero": dossier_dn.numero})
            )
        return redirect(
            reverse("instruction_dossier", kwargs={"num_dossier": dossier_dn.numero})
        )

    notes_queryset = DossierNote.objects.filter(
        id_dossier_manif_sportive=doss_manif_sportive
    ).select_related("id_instructeur__id_agent_autorisations").order_by("-date")
    notes = [
        {
            "id": note.id,
            "note": note.note,
            "date": note.date,
            "instructeur_id": note.id_instructeur_id,
            "instructeur": (
                f"{note.id_instructeur.id_agent_autorisations.prenom} "
                f"{note.id_instructeur.id_agent_autorisations.nom}"
                if note.id_instructeur.id_agent_autorisations
                else note.id_instructeur.email
            ),
        }
        for note in notes_queryset
    ]
    instructeur_connecte = Instructeur.objects.filter(email=request.user.email).first()
    groupes_instructeurs_dm = Groupeinstructeur.objects.filter(
        groupeinstructeurdemarche__id_demarche__type__iexact="Manifestations sportives"
    ).distinct().order_by("nom")
    groupe_manifestations_sportives = groupes_instructeurs_dm.filter(
        nom__iexact="Manifestations sportives"
    ).first()
    groupe_instructeur_dm_affiche = (
        doss_manif_sportive.id_groupeinstructeur
        or groupe_manifestations_sportives
    )
    groupe_instructeur_dm_id = (
        groupe_instructeur_dm_affiche.id
        if groupe_instructeur_dm_affiche
        else None
    )
    groupe_ids_dm = groupes_instructeurs_dm.values_list("id", flat=True)
    membres_groupes_dm = GroupeinstructeurInstructeur.objects.filter(
        id_groupeinstructeur_id__in=groupe_ids_dm
    ).select_related(
        "id_instructeur__id_agent_autorisations", "id_groupeinstructeur"
    ).order_by(
        "id_instructeur__id_agent_autorisations__nom",
        "id_instructeur__email",
    )
    instructeurs_dm_affectes_ids = set(
        DossierManifSportiveInstructeur.objects.filter(
            id_dossier_manif_sportive=doss_manif_sportive
        ).values_list("id_instructeur_id", flat=True)
    )
    autres_instructeurs_du_dossier_dm = Instructeur.objects.filter(
        dossiermanifsportiveinstructeur__id_dossier_manif_sportive=doss_manif_sportive
    ).exclude(
        groupeinstructeurinstructeur__id_groupeinstructeur_id=groupe_instructeur_dm_id
    ).select_related("id_agent_autorisations").distinct().order_by(
        "id_agent_autorisations__nom", "email"
    )
    instructeur_connecte_dans_groupe_dm = bool(
        instructeur_connecte
        and GroupeinstructeurInstructeur.objects.filter(
            id_groupeinstructeur_id=groupe_instructeur_dm_id,
            id_instructeur=instructeur_connecte,
        ).exists()
    )
    sources_date_activite = list(
        DemarcheDateActiviteChamp.objects.filter(
            id_demarche__type__iexact="Manifestations sportives"
        ).order_by("ordre", "id")
    )
    # Sans configuration, conserver la source historique DM. Sinon, la carte
    # respecte strictement les sources DM configurées dans le Back Office.
    date_debut_manifestation = (
        extraire_date_debut_activite_dm(sources_date_activite, doss_manif_sportive)
        if sources_date_activite
        else doss_manif_sportive.date_debut_evenement
    )
    today = timezone.localdate()
    date_evenement_passee = False
    date_evenement_dans_moins_un_mois = False
    if date_debut_manifestation:
        date_evenement = date_debut_manifestation.date()
        date_evenement_passee = date_evenement < today
        date_evenement_dans_moins_un_mois = (
            today <= date_evenement <= today + timedelta(days=30)
        )

    avis_manif_sportive = get_avis_dm_le_plus_recent(doss_manif_sportive)

    # Charger le fond de carte GeoJSON (une seule fois)
    fond_coeur_de_parc = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/fond_coeur_de_parc.geojson")
    with open(fond_coeur_de_parc, encoding="utf-8") as f:
        fond_coeur_de_parc = json.load(f)

    fond_aire_adhesion = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/aire_adhesion.geojson")
    with open(fond_aire_adhesion, encoding="utf-8") as f:
        fond_aire_adhesion = json.load(f)

    perimetre_secteurs = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/perimetre_secteur.geojson")
    with open(perimetre_secteurs, encoding="utf-8") as f:
        perimetre_secteurs = json.load(f)

    pois_json = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/pois.json")
    with open(pois_json, encoding="utf-8") as f:
        pois_json = json.load(f)

    # Les PJ du demandeur sur Déclaration Manifestations
    # pjs_demandeur_DM = Document.objects.filter(dossiermanifsportivedocument__id_dossier_manif_sportive=doss_manif_sportive, id_nature__nature="Pièce jointe demandeur")


    # -------------------------------------------------------------------
    # CLASSIFICATION DES DOSSIERS DN (lié/pas lié, acte envoyé/pas envoyé)
    # -------------------------------------------------------------------
    dossiers_deja_lies_ids = DossierManifestationLiaison.objects.values_list("id_dossier_id", flat=True)

    etapes_avec_acte_deja_envoye = EtapeDossier.objects.filter(
        Q(est_archivage=True) | Q(etape="À publier au RAA")
    )
    
    # DOSSIER DN NON ARCHIVÉ, PAS LIÉ
    dossiers_DN_manif_sportive_non_lie = (
        Dossier.objects
        .filter(id_demarche__type="Manifestations sportives", date_depot__gte=timezone.now() - timedelta(days=365))
        .exclude(id__in=dossiers_deja_lies_ids)
        .exclude(id_etape_dossier__in=etapes_avec_acte_deja_envoye)
        .select_related("id_demarche", "id_etape_dossier")
        .order_by("date_depot")
    )
    dossiers_DN_manif_sportive_non_lie = list(dossiers_DN_manif_sportive_non_lie)


    # DOSSIER DN ARCHIVÉ, PAS LIÉ
    limite_un_an = timezone.now() - timedelta(days=365)

    dossiers_DN_archive_manif_sportive_non_lie = (
        Dossier.objects
        .filter(id_demarche__type="Manifestations sportives", date_depot__gte=timezone.now() - timedelta(days=365), id_etape_dossier__in=etapes_avec_acte_deja_envoye)
        .filter(
            Q(date_fin_instruction__gte=limite_un_an) |
            Q(date_fin_instruction__isnull=True)
        )
        .exclude(id__in=dossiers_deja_lies_ids)
        .select_related("id_demarche", "id_etape_dossier")
        .order_by("date_depot")
    )
    dossiers_DN_archive_manif_sportive_non_lie = list(
        dossiers_DN_archive_manif_sportive_non_lie
    )


    dossiers_DN_accepte_manif_sportive_non_lie = [
        dossier
        for dossier in dossiers_DN_archive_manif_sportive_non_lie
        if dossier.id_etape_dossier.etape == "Accepté"
    ]


    dossiers_DN_refuse_manif_sportive_non_lie = [
        dossier
        for dossier in dossiers_DN_archive_manif_sportive_non_lie
        if dossier.id_etape_dossier.etape == "Refusé"
    ]

    dossiers_dn_affiches = (
        dossiers_DN_manif_sportive_non_lie
        + dossiers_DN_archive_manif_sportive_non_lie
    )
    noms_manifestations = dict(
        DossierChamp.objects.filter(
            id_dossier_id__in=[dossier.id for dossier in dossiers_dn_affiches],
            id_champ__nom="Nom de la manifestation",
        ).values_list("id_dossier_id", "valeur")
    )
    for dossier in dossiers_dn_affiches:
        dossier.nom_manifestation = noms_manifestations.get(dossier.id) or "N/A"

        

    

    champ_num_dm = Champ.objects.get(nom="Numéro du dossier sur la plateforme déclaration-manifestations")

    dossier_dn_meme_numero = (
        Dossier.objects
        .filter(
            id_demarche__type="Manifestations sportives",
            dossierchamp__id_champ=champ_num_dm,
            dossierchamp__valeur=str(doss_manif_sportive.numero_dossier_declaration_manifestations),
        )
        .select_related("id_etape_dossier")
        .distinct()
        .first()
    )

    dossier_dn_meme_numero_deja_lie = None
    dossier_dn_meme_numero_pas_lie_acte_envoye = None
    dossier_dn_meme_numero_pas_lie_acte_pas_envoye = None

    if dossier_dn_meme_numero:
        est_deja_lie = DossierManifestationLiaison.objects.filter(id_dossier=dossier_dn_meme_numero).exists()

        if est_deja_lie:
            dossier_dn_meme_numero_deja_lie = dossier_dn_meme_numero
        else:
            if dossier_dn_meme_numero.id_etape_dossier.etape in etapes_avec_acte_deja_envoye:
                dossier_dn_meme_numero_pas_lie_acte_envoye = dossier_dn_meme_numero
            else:
                dossier_dn_meme_numero_pas_lie_acte_pas_envoye = dossier_dn_meme_numero


    # On récupère le path du Dossier DM
    chemin_complet = doss_manif_sportive.emplacement
    if not chemin_complet.startswith(os.getenv('NAS_ROOT')):
        chemin_complet = os.path.join(os.getenv('NAS_ROOT'), chemin_complet)
    chemin_complet = _normalize_unc_path(chemin_complet)

    # Actions possibles
    actions_possibles = get_actions_possibles_DM(doss_manif_sportive)
    from instruction.utils.actions_interface import preparer_menu
    actions_menu = preparer_menu(actions_possibles, doss_manif_sportive, "dm")


    # On récupère les actes/annexe déposées sur DM
    # documents_DM = [ d.id_document for d in DossierManifSportiveDocument.objects.filter( id_dossier_manif_sportive=doss_manif_sportive)]

    # actes_natures = {"Avis conforme", "Avis simple", "Déliberation CA", "Arrêté directeur",}

    # actes_deposes_sur_DM = [
    #     doc for doc in documents_DM
    #     if doc.id_nature.nature in actes_natures
    # ]

    # annexes_deposees_sur_DM = [
    #     doc for doc in documents_DM
    #     if doc.id_nature.nature == "Annexe instructeur"
    # ]
    

    docs_DM = documents_deposes_sur_DM(doss_manif_sportive)


    ################
    #    Emails
    ################
    # Les emails de relance concernent les doss DM (non lié) qui intersecte le coeur de parc
    emails_relance = EmailOutbox.objects.filter(id_dossier_dm=doss_manif_sportive.id, type_mail="Relance").order_by("-date_creation")

    # Les emails de notifications concernent les doss DM (non lié) qui ont notifié des personnes suite à un classement comme 'non soumis' ou 'non répondu'
    emails_notifs = EmailOutbox.objects.filter(id_dossier_dm=doss_manif_sportive.id, type_mail="Envoi de l'acte").order_by("-date_creation")

    emails_contacts = ContactExterne.objects.filter(
        email__isnull=False
    ).exclude(email__exact="").values_list("email", flat=True).distinct()

    emails_instructeurs = Instructeur.objects.filter(
        email__isnull=False
    ).exclude(email__exact="").values_list("email", flat=True).distinct()

    # Fusionner et dédoublonner
    emails_uniques = sorted(set(emails_contacts) | set(emails_instructeurs))

    # Liste tous les emails (envoi acte en copie) liés à ce dossier
    # emails_dossiers = EmailOutbox.objects.filter(id_dossier=dossier.id, type_mail="Envoi de l'acte").order_by("-date_creation")


    # Type contacts externes
    types_contacts = TypeContactExterne.objects.all()

    DM_API_URL = os.getenv('DM_API_URL')
    from instruction.utils.utilisateurs_utils import get_choix_destinataires_notification

    

    return render(request, 'instruction/dossier_manif_sportive_sans_ds.html', {
        'notification_dm_allowed': user_est_autorise_a_agir_reception_manif_sportive(request.user, doss_manif_sportive),
        'agents_notification': get_choix_destinataires_notification(),
        'auteur_notification': request.user.get_full_name().strip() or request.user.email,
        "doss_manif_sportive": doss_manif_sportive,
        "notes": notes,
        "instructeur_connecte": instructeur_connecte,
        "groupes_instructeurs_dm": groupes_instructeurs_dm,
        "groupe_instructeur_dm_affiche": groupe_instructeur_dm_affiche,
        "groupe_instructeur_dm_id": groupe_instructeur_dm_id,
        "membres_groupes_dm": membres_groupes_dm,
        "instructeurs_dm_affectes_ids": instructeurs_dm_affectes_ids,
        "emails_relance_organisateur": get_destinataires_relance_dm(doss_manif_sportive),
        "autres_instructeurs_du_dossier_dm": autres_instructeurs_du_dossier_dm,
        "instructeur_connecte_dans_groupe_dm": instructeur_connecte_dans_groupe_dm,
        "date_debut_manifestation": date_debut_manifestation,
        "date_evenement_passee": date_evenement_passee,
        "date_evenement_dans_moins_un_mois": date_evenement_dans_moins_un_mois,
        # "pjs_demandeur_DM": pjs_demandeur_DM,
        "avis_manif_sportive": avis_manif_sportive,
        "coeurData": fond_coeur_de_parc,
        "adhesionData": fond_aire_adhesion,
        "secteursData": perimetre_secteurs,
        "pois_json": pois_json,
        "dossiers_DN_manif_sportive_non_lie": dossiers_DN_manif_sportive_non_lie,
        "dossiers_DN_archive_manif_sportive_non_lie": dossiers_DN_archive_manif_sportive_non_lie,
        "chemin_complet": chemin_complet,
        "dossier_dn_meme_numero_deja_lie" : dossier_dn_meme_numero_deja_lie,
        "dossier_dn_meme_numero_pas_lie_acte_envoye" : dossier_dn_meme_numero_pas_lie_acte_envoye,
        "dossier_dn_meme_numero_pas_lie_acte_pas_envoye" : dossier_dn_meme_numero_pas_lie_acte_pas_envoye,
        "dossiers_DN_refuse_manif_sportive_non_lie": dossiers_DN_refuse_manif_sportive_non_lie,
        "dossiers_DN_accepte_manif_sportive_non_lie": dossiers_DN_accepte_manif_sportive_non_lie,
        "actions_possibles": actions_possibles,
        "actions_menu": actions_menu,
        "now": timezone.now(),
        # "emails_uniques": emails_uniques,
        "emails_relance": emails_relance,
        "emails_notifs": emails_notifs,
        "lien_form_manif_sportive": os.getenv('LIEN_FORM_MANIF_SPORTIVE'),
        # "actes_deposes_sur_DM": actes_deposes_sur_DM,
        # "annexes_deposees_sur_DM": annexes_deposees_sur_DM,
        **docs_DM,

        "types_contacts": types_contacts,
        "emails_uniques": emails_uniques,
        "messages_groupe_instructeur": request.session.pop("messages_bloc_groupe_instructeur", []),
        "messages_mail_relance": request.session.pop("messages_bloc_mail_relance", []),
        "messages_notes": request.session.pop("messages_bloc_notes", []),
        # "emails_dossiers": emails_dossiers,
        "DM_API_URL": DM_API_URL,
        "carto_contexte": carto_contexte,
    })


@login_required
@require_POST
def affecter_instructeurs_dossier_dm(request):
    """Affecte un groupe et ses instructeurs à un dossier DM non lié."""
    dossier_dm = get_object_or_404(
        DossierManifSportive.objects.select_related("id_etape"),
        pk=request.POST.get("dossier_dm_id"),
    )
    if not user_est_autorise_a_agir_reception_manif_sportive(
        request.user, dossier_dm
    ):
        return redirect_error(request, "Vous n'êtes pas autorisé à affecter ce dossier.")

    if DossierManifestationLiaison.objects.filter(id_dossier_manif=dossier_dm).exists():
        return redirect_error(
            request,
            "Seul un dossier Déclaration Manifestations non lié peut être affecté.",
        )

    groupe_id = request.POST.get("groupe_instructeur_id")
    action = request.POST.get("action", "remplacer")
    instructeur_id = request.POST.get("instructeur_id")
    instructeur_ids = {
        int(value) for value in request.POST.getlist("instructeur_ids") if value.isdigit()
    }
    groupe_demarche = GroupeinstructeurDemarche.objects.filter(
        id_demarche__type__iexact="Manifestations sportives",
        id_groupeinstructeur_id=groupe_id,
    ).select_related("id_groupeinstructeur").first()
    if not groupe_demarche:
        ajouter_message_groupe_instructeur(
            request, "Le groupe sélectionné n'est pas disponible pour cette démarche.", "error"
        )
        return redirect(
            "dossier_manif_sportive_sans_ds",
            numero=dossier_dm.numero_dossier_declaration_manifestations,
        )

    if instructeur_id and instructeur_id.isdigit():
        instructeur_ids.add(int(instructeur_id))

    instructeurs_valides = set(
        GroupeinstructeurInstructeur.objects.filter(
            id_groupeinstructeur_id=groupe_id,
            id_instructeur_id__in=instructeur_ids,
        ).values_list("id_instructeur_id", flat=True)
    )
    ajout_invalide = action == "ajouter" and (
        not instructeur_ids or instructeurs_valides != instructeur_ids
    )
    retrait_invalide = action == "retirer" and not DossierManifSportiveInstructeur.objects.filter(
        id_dossier_manif_sportive=dossier_dm,
        id_instructeur_id=instructeur_id,
    ).exists()
    remplacement_invalide = action == "remplacer" and (
        not instructeur_ids or instructeurs_valides != instructeur_ids
    )
    if ajout_invalide or retrait_invalide or remplacement_invalide:
        ajouter_message_groupe_instructeur(
            request, "Sélectionnez au moins un instructeur appartenant au groupe choisi.", "error"
        )
        return redirect(
            "dossier_manif_sportive_sans_ds",
            numero=dossier_dm.numero_dossier_declaration_manifestations,
        )

    instructeur_cible = None
    affectation_ajoutee = False
    affectation_retiree = False
    with transaction.atomic():
        affectations_verrouillees = None
        if action == "retirer":
            affectations_verrouillees = DossierManifSportiveInstructeur.objects.select_for_update().filter(
                id_dossier_manif_sportive=dossier_dm
            )
            if (
                not dossier_dm.archive
                and dossier_dm.id_etape.etape == "En réception"
                and affectations_verrouillees.count() <= 1
            ):
                ajouter_message_groupe_instructeur(
                    request,
                    "Impossible de retirer l'instructeur : il faut au moins un autre instructeur affecté au dossier.",
                    "error",
                )
                return redirect(
                    "dossier_manif_sportive_sans_ds",
                    numero=dossier_dm.numero_dossier_declaration_manifestations,
                )

        DossierManifSportive.objects.filter(pk=dossier_dm.pk).update(
            id_groupeinstructeur_id=groupe_id
        )
        if action == "changer_groupe":
            pass
        elif action == "ajouter":
            _, affectation_ajoutee = DossierManifSportiveInstructeur.objects.get_or_create(
                id_dossier_manif_sportive=dossier_dm,
                id_instructeur_id=int(instructeur_id),
            )
            instructeur_cible = Instructeur.objects.get(pk=int(instructeur_id))
        elif action == "retirer":
            instructeur_cible = Instructeur.objects.get(pk=int(instructeur_id))
            suppressions, _ = affectations_verrouillees.filter(
                id_dossier_manif_sportive=dossier_dm,
                id_instructeur_id=int(instructeur_id),
            ).delete()
            affectation_retiree = suppressions > 0
        else:
            DossierManifSportiveInstructeur.objects.filter(
                id_dossier_manif_sportive=dossier_dm
            ).delete()
            DossierManifSportiveInstructeur.objects.bulk_create(
                [DossierManifSportiveInstructeur(
                    id_dossier_manif_sportive=dossier_dm,
                    id_instructeur_id=instructeur_id,
                ) for instructeur_id in sorted(instructeurs_valides)]
            )

    if (
        instructeur_cible
        and (request.user.email or "").lower() != instructeur_cible.email.lower()
        and (affectation_ajoutee or affectation_retiree)
    ):
        emails = (
            [instructeur_cible.email]
            if settings.NOTIFS_PROD
            else [settings.EMAIL_NOTIF_TEST]
        )
        numero_dm = dossier_dm.numero_dossier_declaration_manifestations
        ajout = affectation_ajoutee
        sujet = (
            f"Dossier DM {numero_dm} - Vous avez été ajouté.e comme instructeur.rice"
            if ajout
            else f"Dossier DM {numero_dm} - Vous avez été retiré.e de l'instruction"
        )
        template_name = "ajouter_a_instruction" if ajout else "retirer_de_instruction"
        chemin = "instruction" if dossier_dm.archive else "preinstruction"
        context = {
            "dossier_numero": numero_dm,
            "demarche_type": "Manifestations sportives",
            "url": f"{os.getenv('URL_APPLI')}{chemin}/declaration_manifestations/{numero_dm}/",
        }
        try:
            dedupe = compute_dedupe_key(emails, sujet, template_name, context)
            existe_deja = EmailOutbox.objects.filter(
                dedupe_key=dedupe,
                date_creation__gte=timezone.now() - timedelta(hours=2),
            ).exists()
            if not existe_deja:
                outbox = create_EmailOutbox_DM(
                    emails,
                    sujet,
                    template_name,
                    dedupe,
                    context,
                    dossier_dm,
                    type_mail="Notification",
                )
                if outbox:
                    ok, erreur_mail = envoi_mail(outbox.id)
                    if not ok:
                        ajouter_message_groupe_instructeur(request, f"L'email de notification n'a pas été envoyé : {erreur_mail}", "error")
        except Exception as exc:
            logger.exception(
                "[DOSSIER DM %s] Échec de la notification d'affectation : %s",
                numero_dm,
                exc,
            )
            ajouter_message_groupe_instructeur(request, "L'affectation est enregistrée, mais sa notification n'a pas été envoyée.", "error")

    ajouter_message_groupe_instructeur(
        request,
        f"Dossier affecté au groupe {groupe_demarche.id_groupeinstructeur.nom}.",
        "success",
    )
    return redirect(
        "dossier_manif_sportive_sans_ds",
        numero=dossier_dm.numero_dossier_declaration_manifestations,
    )




@login_required
@require_POST
def lier_dossier_manif_sportive_a_DN(request):
    """
    Lier manuellement un Dossier DM à un Dossier DN
    """
    
    id_dossier_dm = request.POST.get("id_dossier_dm")
    id_dossier_dn = request.POST.get("id_dossier_dn")

    # ---------------------------------------------------------
    # Liaison faite depuis un Dossier Déclaration Manifestations
    # ---------------------------------------------------------
    if id_dossier_dm :
        # --- Récupération du dossier DM ---
        dossier_manif = get_object_or_404(DossierManifSportive, id=id_dossier_dm)
        # --- Récupération du dossier DN sélectionné ---
        id_dossier_dn = request.POST.get("dossier_dn_id")

        if not id_dossier_dn :
            return redirect(request.META.get("HTTP_REFERER", "/"))
        
        dossier_dn = get_object_or_404(Dossier, id=id_dossier_dn)

    
    # ------------------------------------------------------
    # Liaison faite depuis un Dossier Démarche Numérique
    # ------------------------------------------------------
    elif id_dossier_dn :
        # --- Récupération du dossier DM ---
        id_dossier_dm = request.POST.get("dossier_dm_id")
        # --- Récupération du dossier DN sélectionné ---
        dossier_dn= get_object_or_404(Dossier, id=id_dossier_dn)

        if not id_dossier_dm:
            return redirect(request.META.get("HTTP_REFERER", "/"))

        dossier_manif = get_object_or_404(DossierManifSportive, id=id_dossier_dm)


    else :
        logger.error((f"[RECEPTION] User {request.user} : Tentative de liaison manuelle échouée (Manifestations Sportives). La vue lier_dossier_manif_sportive_a_DN a été appelée sans fournir l'id du Dossier ou l'id du DossierManifSportive"))
        return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Contactez le support.")

    # --- Sécurité : vérifier que Dossier DN "Manifestations sportives" + "À affecter" ---
    if (dossier_dn.id_demarche.type != "Manifestations sportives" or dossier_dn.id_etape_dossier.etape != "À affecter"):
        return redirect(request.META.get("HTTP_REFERER", "/"))


    # --- Création liaison + Déplacement/Suppression des fichiers (0 - En attente d'un dossier Démarche Numérique) ---
    logger.info(f"[RECEPTION] User {request.user} : Tentative de liaison manuelle entre le Dossier DM {dossier_manif.numero_dossier_declaration_manifestations} et le Dossier DN  {dossier_dn.numero} ({dossier_manif.nom_dossier})")
    success = lier_dossier_dm_au_dossier_dn(dossier_manif, dossier_dn, dossier_dn.emplacement, logger)

    if not success :
        return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Contactez le support.")

    # logger.info(f"[RECEPTION] User {request.user} : Liaison manuelle créée entre le Dossier DM {dossier_manif.numero_dossier_declaration_manifestations} et le Dossier DN  {dossier_dn.numero} ({dossier_manif.nom_dossier})")

    # --- Redirection ---
    messages.info(request, f"Liaison créée entre le dossier Déclaration Manifestations {dossier_manif.numero_dossier_declaration_manifestations} et le dossier Démarche Numérique {dossier_dn.numero} ")
    return redirect(reverse("preinstruction_dossier", kwargs={"numero": dossier_dn.numero}))




@login_required
@require_POST
def archive_lier_dossier_manif_sportive_a_DN(request):
    """
    Lier manuellement un Dossier DM archivé à un Dossier DN archivé 
    --> Sans fusionner les emplacements des Dossiers DM-DN
    """
    
    id_dossier_dm = request.POST.get("id_dossier_dm")
    id_dossier_dn = request.POST.get("id_dossier_dn")

    # ---------------------------------------------------------
    # Liaison faite depuis un Dossier Déclaration Manifestations
    # ---------------------------------------------------------
    if id_dossier_dm :
        # --- Récupération du dossier DM ---
        dossier_manif = get_object_or_404(DossierManifSportive, id=id_dossier_dm)
        # --- Récupération du dossier DN sélectionné ---
        id_dossier_dn = request.POST.get("dossier_dn_id")

        if not id_dossier_dn :
            return redirect(request.META.get("HTTP_REFERER", "/"))
        
        dossier_dn = get_object_or_404(Dossier, id=id_dossier_dn)

    
    # ------------------------------------------------------
    # Liaison faite depuis un Dossier Démarche Numérique
    # ------------------------------------------------------
    elif id_dossier_dn :
        # --- Récupération du dossier DM ---
        id_dossier_dm = request.POST.get("dossier_dm_id")
        # --- Récupération du dossier DN sélectionné ---
        dossier_dn= get_object_or_404(Dossier, id=id_dossier_dn)

        if not id_dossier_dm:
            return redirect(request.META.get("HTTP_REFERER", "/"))

        dossier_manif = get_object_or_404(DossierManifSportive, id=id_dossier_dm)


    else :
        logger.error((f"[RECEPTION] User {request.user} : Tentative de liaison manuelle échouée (Manifestations Sportives). La vue lier_dossier_manif_sportive_a_DN a été appelée sans fournir l'id du Dossier ou l'id du DossierManifSportive"))
        return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Contactez le support.")

    
    # --- Sécurité : vérifier que Dossier DN "Manifestations sportives" + dossier archivé ---
    if (dossier_dn.id_demarche.type != "Manifestations sportives" or not dossier_dn.id_etape_dossier.est_archivage) :
        return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Le dossier Démarche Numérique {dossier_dn.numero} n'est pas archivé. Contactez le support.")
    
    if not dossier_manif.archive :
        return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Le dossier Déclaration Manifestations {dossier_manif.numero_dossier_declaration_manifestations} n'est pas archivé. Contactez le support.")


    # --- Création liaison --> Pas de fusion des emplacements  ---
    logger.info(f"[RECEPTION] User {request.user} : Tentative de liaison manuelle entre le Dossier DM {dossier_manif.numero_dossier_declaration_manifestations} et le Dossier DN  {dossier_dn.numero} ({dossier_manif.nom_dossier})")
    success = archive_lier_dossier_dm_au_dossier_dn(dossier_manif, dossier_dn, logger)

    if not success :
        return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Contactez le support.")


    # --- Redirection ---
    messages.info(request, f"Liaison créée entre le dossier Déclaration Manifestations {dossier_manif.numero_dossier_declaration_manifestations} et le dossier Démarche Numérique {dossier_dn.numero} ")
    return redirect(reverse("instruction_dossier", kwargs={"num_dossier": dossier_dn.numero}))




@login_required
@require_POST
def ajouter_annexe_sur_DM(request, id_dm):
    """
    Ajoute une ou plusieurs PJ sur un Dossier Déclaration Manifestations

    """

    if not Instructeur.objects.filter(email__iexact=(request.user.email or "").strip()).exists():
        logger.warning(
            f"[Dossier DM {id_dm} - Dépôt PJ] User {request.user} sans profil instructeur "
            "a tenté de déposer des pièces jointes."
        )
        return redirect_error(
            request,
            "Vous devez disposer d'un profil instructeur pour déposer des pièces jointes sur Déclaration Manifestations.",
        )

    try :
        annexes = request.FILES.getlist("files") # UploadedFile[]
        # acte = request.FILES.get("acte") # UploadedFile
        

        # Récupération du DossierManifSportive
        doss_manif_sportive = get_object_or_404(DossierManifSportive, id=id_dm)
        manif_id = doss_manif_sportive.numero_dossier_declaration_manifestations


        root_folder = os.environ.get("NAS_ROOT")
        if not root_folder :
            logger.error(f"[Dossier DM {manif_id} - Dépôt PJ] User {request.user} : Erreur lors du dépot de pièces jointes sur DM, la variable d'environnement 'NAS_ROOT' est vide.")
            msg = "Erreur lors du dépot de pièces jointes sur Déclaration Manifestations. Le chemin d'accès au NAS n'a pas pu être récupéré. Contactez le support."
            return redirect_error(request, msg)
        

        # Récupération de l'avis DM le plus récent
        avis_manif_sportive = get_avis_dm_le_plus_recent(doss_manif_sportive)
        if not avis_manif_sportive:
            return redirect_error(request, f"Impossible de déposer une pièce jointe sur Déclaration Manifestations pour le dossier {manif_id}, aucun avis trouvé. Contactez le support.")

        avis_id = avis_manif_sportive.id_avis_manif_sportive


        # Récupération du token API
        token = get_access_token()
        

        # Dépôt de l'acte sur DM + écriture NAS + Création Document
        # if acte :
        #     erreur = reception_traiter_fichier_avis_dm(request, fichier=acte, token=token, avis_id=avis_id, dossier_dm=doss_manif_sportive, root_folder=root_folder, nouvel_emplacement=doss_manif_sportive.emplacement, sous_dossier_cible="Actes/", nature_document="Arrêté directeur", description_document="Acte envoyé sur Déclaration Manifestations.", message_erreur_metier="L'acte a bien été transmis sur Déclaration Manifestations. Contactez le support si besoin.", logger=logger,)
        #     if erreur:
        #         return erreur
            

        # Dépôt des annexes sur DM + écriture NAS + Création Document
        if annexes :
            for fichier in annexes:

                erreur = reception_traiter_fichier_avis_dm(request, fichier=fichier, token=token, avis_id=avis_id, dossier_dm=doss_manif_sportive, root_folder=root_folder, nouvel_emplacement=doss_manif_sportive.emplacement, sous_dossier_cible="Annexes/Instruction/", nature_document="Annexe instructeur DM", description_document="Annexe envoyée sur Déclaration Manifestations.", message_erreur_metier="Le fichier a bien été transmis sur Déclaration Manifestations. Contactez le support si besoin.", logger=logger,)
                if erreur:
                    return erreur

        # messages.info(request, f"Les pièces jointes ont bien été ajoutées sur Déclaration Manifestations.")
        return redirect(request.META.get("HTTP_REFERER", "/"))
    
    except Exception as e :
        logger.error(f"[Dossier DM {manif_id} - Dépôt PJ] User {request.user}, Erreur lors du depot d'une PJ sur DM : {e}")
        return redirect_error(request, f"Une erreur est survenue lors du dépot des pièces jointes sur Déclaration Manifestations. Contactez le support si besoin.")
    











##################################################################
###       DECLARATION MANIFESTATIONS  DEPUIS LA RECEPTION      ###
##################################################################

# =========================
# ACCEPTER UN DOSSIER DM
# =========================
@login_required
@require_POST
def declaration_manifestations_accepter(request):

    logger.info("")
    num_dossier_dm = None

    # Récupération des données POST
    donnees, erreur = reception_lire_donnees_formulaire_avis_dm(request, acte_obligatoire=False, label_action="Avis favorable", logger=logger,)
    if erreur:
        return erreur

    prescriptions = donnees["prescriptions"]
    dossier_dm_id = donnees["dossier_dm_id"]
    fichiers = donnees["fichiers"]
    # acte = donnees["acte"]
    fichiers_a_traiter = donnees["fichiers_a_traiter"]
    dossier_dn_accepte_id = donnees["dossier_dn_accepte_id"]

    #######################################
    ###         VÉRIFICATIONS           ###
    #######################################
    erreur = reception_verifier_acces_et_fichiers_avis_dm(request, fichiers=fichiers_a_traiter, label_action="Avis favorable", logger=logger, dossier_dm_id=dossier_dm_id)
    if erreur:
        return erreur

    try:
        ###################################################
        ###     Récupération Avis et Dossier en base    ###
        ###################################################
        with transaction.atomic():
            contexte, erreur = reception_charger_contexte_avis_dm(request, dossier_dm_id=dossier_dm_id, nom_etape_cible="Accepté", label_action="Avis favorable", logger=logger,)
            if erreur:
                return erreur

            dossier_dm = contexte["dossier_dm"]
            avis_id = contexte["avis_id"]
            num_dossier_dm = contexte["num_dossier_dm"]

            # ------- RENDRE AVIS DM -------
            token = reception_rendre_avis_et_mettre_a_jour_dm(prescriptions=prescriptions, code_avis_dm=1, reponse_avis_bdd="favorable", contexte=contexte, logger=logger,)
        


        
        #########################################################################
        ###    DÉPLACEMENT DANS LE DOSSIER > Manifestations_sportives/2026    ###
        #########################################################################
        '''
        # --- Ancien et Nouvel emplacement ---
        paths, erreur = reception_preparer_emplacements_dossier_dm(request, dossier_dm=dossier_dm, sous_dossier_cible=None, label_action="Avis favorable", logger=logger,)
        if erreur:
            return erreur

        root_folder = paths["root_folder"]
        ancien_emplacement_dm = paths["ancien_emplacement_dm"]
        ancien_emplacement_full_path = paths["ancien_emplacement_full_path"]
        nouvel_emplacement = paths["nouvel_emplacement"]
        nouvel_emplacement_full_path = paths["nouvel_emplacement_full_path"]

        # Crée le dossier cible si besoin
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Annexes", "Declaration Manifestations"))
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Work"))
        # creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Actes"))


        # -----------------------------------
        # On déplace les docs du Dossier DM
        # -----------------------------------
        docs_deplaces = reception_deplacer_documents_dossier_dm(dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        logger.info(f"{docs_deplaces} fichiers déplacés -> {nouvel_emplacement}")


        # ----------------------------
        # On déplace le fichier carto
        # ----------------------------
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Carto", label_log="CARTO", logger=logger,)


        # ----------------------------
        # On déplace le dossier Work
        # ----------------------------
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Work", label_log="DOSSIER WORK", logger=logger,)


        # -----------------------------------------------------------------------------------
        # Si ancien dossier dans "0 - En attente d'un dossier Démarche Numérique", on le supprime
        # -----------------------------------------------------------------------------------
        # reception_supprimer_ancien_dossier_dm_si_necessaire(ancien_emplacement_dm=ancien_emplacement_dm, ancien_emplacement_full_path=ancien_emplacement_full_path, logger=logger,)


        # -----------------------------------
        # MAJ Dossier DM (emplacement) en BDD
        # -----------------------------------
        # reception_mettre_a_jour_emplacement_dossier_dm(dossier_dm=dossier_dm, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        '''


        #########################################################
        ###        DÉPOSER LES PJ SUR DM ET SUR LE NAS        ###
        #########################################################
        logger.info(f"{len(fichiers_a_traiter)} pièce(s) jointe(s) à transmettre sur DM.")

        # if acte :
        #     erreur = reception_traiter_fichier_avis_dm(request, fichier=acte, token=token, avis_id=avis_id, dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, sous_dossier_cible="Actes/", nature_document="Arrêté directeur", description_document="Acte d'acceptation envoyé sur Déclaration Manifestations.", message_erreur_metier="L'acte a bien été transmis sur Déclaration Manifestations. Contactez le support si besoin.", logger=logger,)
        #     if erreur:
        #         return erreur


        if fichiers :
            for fichier in fichiers:
                root_folder = os.environ.get("NAS_ROOT")
                nouvel_emplacement = dossier_dm.emplacement
                sous_dossier_cible = "Annexes/Instruction/"

                erreur = reception_traiter_fichier_avis_dm(request, fichier=fichier, token=token, avis_id=avis_id, dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, sous_dossier_cible=sous_dossier_cible, nature_document="Annexe instructeur DM", description_document="Annexe envoyée sur Déclaration Manifestations.", message_erreur_metier="Le fichier a bien été transmis sur Déclaration Manifestations. Contactez le support si besoin.", logger=logger,)
                if erreur:
                    return erreur
                

        #######################################################
        ###             RELIER DOSSIER DM ET DN             ###
        #######################################################
        try :
            if dossier_dn_accepte_id :
                dossier_dn = Dossier.objects.get(id=dossier_dn_accepte_id)

                if archive_lier_dossier_dm_au_dossier_dn(dossier_dm=dossier_dm, dossier_dn=dossier_dn, logger_arg=logger) :
                    messages.info(request, f"Le dossier Déclaration Manifestations « {dossier_dm.nom_dossier} » a bien été accepté. La liaison avec le dossier Démarche Numérique {dossier_dn.numero} a bien été faite.")
                    return redirect(reverse("instruction_dossier", kwargs={"num_dossier": dossier_dn.numero}))
                
                else :
                    return redirect_error(request, "La liaison n'a pas pu être faite entre le dossier Déclaration Manifestations et Démarche Numérique. Contactez le support.")

            else :
                logger.error(f"[Dossier DM {num_dossier_dm} - Réception - Avis favorable] Utilisateur : {request.user}. "
                                f"Le dossier Démarche Numérique lié et accepté n'a pas été transmis par le formulaire : {e}")
                return redirect_error(request, "Le dossier Démarche Numérique lié et accepté n'a pas été transmis par le formulaire. ")

        except Exception as e :
            logger.error(f"[Dossier DM {num_dossier_dm} - Réception - Avis favorable] Utilisateur : {request.user}. "
                                f"Erreur lors de la liaison avec le dossier accepté Démarche Numérique (id = {dossier_dn_accepte_id}) : {e}")
            
            return redirect_error(request, "La liaison n'a pas pu être faite entre le dossier Déclaration Manifestations et Démarche Numérique. Contactez le support.")



    except Exception as e:
        identifiant_doss = f"{num_dossier_dm}" if num_dossier_dm else f"(id = {dossier_dm_id})"

        logger.error(f"[Dossier DM {identifiant_doss} - Réception - Avis favorable] Utilisateur : {request.user}. "
                        f"Erreur lors de la soumission d'un avis favorable sur DM : {e}")
            
        return redirect_error(request, f"Une erreur est survenue lors de la soumission de l'avis sur Déclaration Manifestations. Contactez le support si besoin.")





# =========================
# REFUSER UN DOSSIER DM
# =========================
@login_required
@require_POST
def declaration_manifestations_refuser(request):
    logger.info("")
    num_dossier_dm = None

    # Récupération des données POST
    donnees, erreur = reception_lire_donnees_formulaire_avis_dm(request, acte_obligatoire=False, label_action="Avis défavorable", logger=logger,)
    if erreur:
        return erreur

    prescriptions = donnees["prescriptions"]
    dossier_dm_id = donnees["dossier_dm_id"]
    fichiers = donnees["fichiers"]
    # acte = donnees["acte"]
    fichiers_a_traiter = donnees["fichiers_a_traiter"]
    dossier_dn_refuse_id = donnees["dossier_dn_refuse_id"]

    #######################################
    ###         VÉRIFICATIONS           ###
    #######################################
    erreur = reception_verifier_acces_et_fichiers_avis_dm(request, fichiers=fichiers_a_traiter, label_action="Avis défavorable", logger=logger, dossier_dm_id=dossier_dm_id)
    if erreur:
        return erreur



    try:
        ###################################################
        ###     Récupération Avis et Dossier en base    ###
        ###################################################
        with transaction.atomic():
            contexte, erreur = reception_charger_contexte_avis_dm(request, dossier_dm_id=dossier_dm_id, nom_etape_cible="Refusé", label_action="Avis défavorable", logger=logger,)
            if erreur:
                return erreur

            dossier_dm = contexte["dossier_dm"]
            avis_id = contexte["avis_id"]
            num_dossier_dm = contexte["num_dossier_dm"]



            #################################################
            ###              RENDRE AVIS DM               ###
            #################################################
            token = reception_rendre_avis_et_mettre_a_jour_dm(prescriptions=prescriptions, code_avis_dm=2, reponse_avis_bdd="défavorable", contexte=contexte, logger=logger,)
        

        #########################################################################
        ###    DÉPLACEMENT DANS LE DOSSIER > Manifestations_sportives/2026    ###
        #########################################################################
        '''
        # Récupération des documents liés au dossier DM
        # docs_dm = Document.objects.filter(dossiermanifsportivedocument__id_dossier_manif_sportive=dossier_dm)

        # ----------------------------
        # Ancien et Nouvel emplacement
        # ----------------------------
        paths, erreur = reception_preparer_emplacements_dossier_dm(request, dossier_dm=dossier_dm, sous_dossier_cible=None, label_action="Avis défavorable", logger=logger,)
        if erreur:
            return erreur

        root_folder = paths["root_folder"]
        ancien_emplacement_dm = paths["ancien_emplacement_dm"]
        ancien_emplacement_full_path = paths["ancien_emplacement_full_path"]
        nouvel_emplacement = paths["nouvel_emplacement"]
        nouvel_emplacement_full_path = paths["nouvel_emplacement_full_path"]


        # Crée le dossier cible si besoin
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Annexes", "Declaration Manifestations"))
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Work"))
        # creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Actes"))


        # -----------------------------------
        # On déplace les docs du Dossier DM
        # -----------------------------------
        docs_deplaces = reception_deplacer_documents_dossier_dm(dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        logger.info(f"{docs_deplaces} fichiers déplacés -> {nouvel_emplacement}")


        # ----------------------------
        # On déplace le fichier carto
        # ----------------------------
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Carto", label_log="CARTO", logger=logger,)


        # ----------------------------
        # On déplace le dossier Work
        # ----------------------------
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Work", label_log="DOSSIER WORK", logger=logger,)


        # -----------------------------------------------------------------------------------
        # Si ancien dossier dans "0 - En attente d'un dossier Démarche Numérique", on le supprime
        # -----------------------------------------------------------------------------------
        # reception_supprimer_ancien_dossier_dm_si_necessaire(ancien_emplacement_dm=ancien_emplacement_dm, ancien_emplacement_full_path=ancien_emplacement_full_path, logger=logger,)


        # -----------------------------------
        # MAJ Dossier DM (emplacement) en BDD
        # -----------------------------------
        # reception_mettre_a_jour_emplacement_dossier_dm(dossier_dm=dossier_dm, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        '''


        #########################################################
        ###        DÉPOSER LES PJ SUR DM ET SUR LE NAS        ###
        #########################################################
        logger.info(f"{len(fichiers_a_traiter)} pièce(s) jointe(s) à transmettre sur DM.")


        if fichiers :
            root_folder = os.environ.get("NAS_ROOT")
            nouvel_emplacement = dossier_dm.emplacement
            sous_dossier_cible = "Annexes/Instruction/"
            for fichier in fichiers:

                erreur = reception_traiter_fichier_avis_dm(request, fichier=fichier, token=token, avis_id=avis_id, dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, sous_dossier_cible=sous_dossier_cible, nature_document="Annexe instructeur DM", description_document="Annexe envoyée sur Déclaration Manifestations.", message_erreur_metier="Le fichier a bien été transmis sur Déclaration Manifestations. Contactez le support si besoin.", logger=logger,)
                if erreur:
                    return erreur
                
                

            #######################################################
            ###             RELIER DOSSIER DM ET DN             ###
            #######################################################
            try :
                if dossier_dn_refuse_id :
                    dossier_dn = Dossier.objects.get(id=dossier_dn_refuse_id)

                    if archive_lier_dossier_dm_au_dossier_dn(dossier_dm=dossier_dm, dossier_dn=dossier_dn, logger_arg=logger) :
                        messages.info(request, f"Le dossier Déclaration Manifestations « {dossier_dm.nom_dossier} » a bien été refusé. La liaison avec le dossier Démarche Numérique {dossier_dn.numero} a bien été faite.")
                        return redirect(reverse("instruction_dossier", kwargs={"num_dossier": dossier_dn.numero}))
                    
                    else :
                        return redirect_error(request, "La liaison n'a pas pu être faite entre le dossier Déclaration Manifestations et Démarche Numérique. Contactez le support.")

                else :
                    logger.error(f"[Dossier DM {num_dossier_dm} - Réception - Avis défavorable] Utilisateur : {request.user}. "
                                    f"Le dossier Démarche Numérique lié et refusé n'a pas été transmis par le formulaire : {e}")
                    return redirect_error(request, "Le dossier Démarche Numérique lié et refusé n'a pas été transmis par le formulaire. ")

            except Exception as e :
                logger.error(f"[Dossier DM {num_dossier_dm} - Réception - Avis défavorable] Utilisateur : {request.user}. "
                                    f"Erreur lors de la liaison avec le dossier refusé Démarche Numérique (id = {dossier_dn_refuse_id}) : {e}")
                
                return redirect_error(request, "La liaison n'a pas pu être faite entre le dossier Déclaration Manifestations et Démarche Numérique. Contactez le support.")



        return redirect(request.META.get("HTTP_REFERER", "/"))

    except Exception as e:
        identifiant_doss = f"{num_dossier_dm}" if num_dossier_dm else f"(id = {dossier_dm_id})"

        logger.error(f"[Dossier DM {identifiant_doss} - Réception - Avis défavorable] Utilisateur : {request.user}. "
                        f"Erreur lors de la soumission d'un avis défavorable sur DM : {e}")
            
        return redirect_error(request, f"Une erreur est survenue lors de la soumission de l'avis sur Déclaration Manifestations. Contactez le support si besoin.")





# =========================
# DOSSIER DM NON SOUMIS
# =========================
@login_required
@require_POST
def declaration_manifestations_non_soumis(request):

    logger.info("")
    num_dossier_dm = None

    # Récupération des données POST
    donnees, erreur = reception_lire_donnees_formulaire_avis_dm(request, acte_obligatoire=False, label_action="Non Concerné", logger=logger,)
    if erreur:
        return erreur

    prescriptions = donnees["prescriptions"]
    dossier_dm_id = donnees["dossier_dm_id"]
    fichiers = donnees["fichiers"]


    #######################################
    ###         VÉRIFICATIONS           ###
    #######################################
    erreur = reception_verifier_acces_et_fichiers_avis_dm(request, fichiers=fichiers, label_action="Non Concerné", logger=logger, dossier_dm_id=dossier_dm_id)
    if erreur:
        return erreur


    try:
        ###################################################
        ###     Récupération Avis et Dossier en base    ###
        ###################################################
        with transaction.atomic():
        
            contexte, erreur = reception_charger_contexte_avis_dm(request, dossier_dm_id=dossier_dm_id, nom_etape_cible="Non soumis à autorisation", label_action="Non Concerné", logger=logger,)
            if erreur:
                return erreur

            dossier_dm = contexte["dossier_dm"]
            avis_id = contexte["avis_id"]
            num_dossier_dm = contexte["num_dossier_dm"]


            #################################################
            ###              RENDRE AVIS DM               ###
            #################################################
            token = reception_rendre_avis_et_mettre_a_jour_dm(prescriptions=prescriptions, code_avis_dm=3, reponse_avis_bdd="non concerné", contexte=contexte, logger=logger,)


        ##################################################################
        ###        DÉPLACEMENT DANS LE DOSSIER > 1 - Hors coeur        ###
        ##################################################################

        '''
        # Récupération des documents liés au dossier DM
        # docs_dm = Document.objects.filter(dossiermanifsportivedocument__id_dossier_manif_sportive=dossier_dm)

        # ----------------------------
        # Ancien et Nouvel emplacement
        # ----------------------------
        paths, erreur = reception_preparer_emplacements_dossier_dm(request, dossier_dm=dossier_dm, sous_dossier_cible="1 - Hors coeur", label_action="Non Concerné", logger=logger,)
        if erreur:
            return erreur

        root_folder = paths["root_folder"]
        ancien_emplacement_dm = paths["ancien_emplacement_dm"]
        ancien_emplacement_full_path = paths["ancien_emplacement_full_path"]
        nouvel_emplacement = paths["nouvel_emplacement"]
        nouvel_emplacement_full_path = paths["nouvel_emplacement_full_path"]


        # Crée le dossier cible si besoin
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Annexes", "Declaration Manifestations"))
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Work"))


        # -----------------------------------
        # On déplace les docs du Dossier DM
        # -----------------------------------
        docs_deplaces = reception_deplacer_documents_dossier_dm(dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        logger.info(f"{docs_deplaces} fichiers déplacés -> {nouvel_emplacement}")


        # ----------------------------
        # On déplace le fichier carto
        # ----------------------------
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Carto", label_log="CARTO", logger=logger,)


        # ----------------------------
        # On déplace le dossier Work
        # ----------------------------
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Work", label_log="DOSSIER WORK", logger=logger,)



        # -----------------------------------------------------------------------------------
        # Si ancien dossier dans "0 - En attente d'un dossier Démarche Numérique", on le supprime
        # -----------------------------------------------------------------------------------
        # reception_supprimer_ancien_dossier_dm_si_necessaire(ancien_emplacement_dm=ancien_emplacement_dm, ancien_emplacement_full_path=ancien_emplacement_full_path, logger=logger,)


        # -----------------------------------
        # MAJ Dossier DM (emplacement) en BDD
        # -----------------------------------
        # reception_mettre_a_jour_emplacement_dossier_dm(dossier_dm=dossier_dm, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        '''
  

        #########################################################
        ###        DÉPOSER LES PJ SUR DM ET SUR LE NAS        ###
        #########################################################

        if fichiers :
            logger.info(f"{len(fichiers)} pièce(s) jointe(s) à transmettre sur DM.")

            root_folder = os.environ.get("NAS_ROOT")
            nouvel_emplacement = dossier_dm.emplacement
            sous_dossier_cible = "Annexes/Instruction/"
  
            for fichier in fichiers:

                erreur = reception_traiter_fichier_avis_dm(request, fichier=fichier, token=token, avis_id=avis_id, dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, sous_dossier_cible=sous_dossier_cible, nature_document="Annexe instructeur DM", description_document="Annexe envoyée sur Déclaration Manifestations.", message_erreur_metier="Le fichier a bien été transmis sur Déclaration Manifestations. Contactez le support si besoin.", logger=logger,)
                if erreur:
                    return erreur
                

            """ ENVOI MAIL A AJOUTER SI BESOIN """
            # erreur = envoyer_notif_mail_dm(
            #     request=request,
            #     dossier=dossier,
            #     document=document,
            #     nature_document=nature_document,
            #     logger=logger,
            #     type_mail="Envoi de l'acte",
            #     libelle_log="Envoi acte",
            #     template_name="mail_en_copie",
            # )
            # if erreur:
            #     return erreur
        
        

        # Redirection
        messages.info(request, f"Le dossier Déclaration Manifestations « {dossier_dm.nom_dossier} » a bien été classé comme non soumis à autorisations.")
        return redirect(reverse("dossier_manif_sportive_sans_ds_archive", kwargs={"numero": num_dossier_dm}))
    
        # return redirect(request.META.get("HTTP_REFERER", "/"))

    except Exception as e:
        identifiant_doss = f"{num_dossier_dm}" if num_dossier_dm else f"(id = {dossier_dm_id})"

        logger.error(f"[Dossier DM {identifiant_doss} - Réception - Non Concerné] Utilisateur : {request.user}. "
                        f"Erreur lors de la soumission d'un avis 'Non Concerné' sur DM : {e}")
            
        return redirect_error(request, f"Une erreur est survenue lors de la soumission de l'avis sur Déclaration Manifestations. Contactez le support si besoin.")





# =========================
# DOSSIER DM NON REPONDU
# =========================
@login_required
@require_POST
def declaration_manifestations_non_repondu(request):

    logger.info("")
    num_dossier_dm = None

    # Récupération des données POST
    donnees, erreur = reception_lire_donnees_formulaire_avis_dm(request, acte_obligatoire=False, label_action="Non Répondu", logger=logger,)
    if erreur:
        return erreur

    prescriptions = donnees["prescriptions"]
    dossier_dm_id = donnees["dossier_dm_id"]
    fichiers = donnees["fichiers"]


    # VÉRIFICATIONS
    erreur = reception_verifier_acces_et_fichiers_avis_dm(request, fichiers=fichiers, label_action="Non Répondu", logger=logger, dossier_dm_id=dossier_dm_id)
    if erreur:
        return erreur


    try:
        # Récupération Avis et Dossier en base
        with transaction.atomic():
        
            contexte, erreur = reception_charger_contexte_avis_dm(request, dossier_dm_id=dossier_dm_id, nom_etape_cible="Non répondu", label_action="Non Répondu", logger=logger,)
            if erreur:
                return erreur

            dossier_dm = contexte["dossier_dm"]
            avis_id = contexte["avis_id"]
            num_dossier_dm = contexte["num_dossier_dm"]

            # RENDRE AVIS DM
            token = reception_rendre_avis_et_mettre_a_jour_dm(prescriptions=prescriptions, code_avis_dm=0, reponse_avis_bdd="non répondu", contexte=contexte, logger=logger,)


        # ---------- DÉPLACEMENT DANS LE DOSSIER > 2 - Non répondu ----------
        '''
        # Ancien et Nouvel emplacement
        paths, erreur = reception_preparer_emplacements_dossier_dm(request, dossier_dm=dossier_dm, sous_dossier_cible="2 - Non répondu", label_action="Non Répondu", logger=logger,)
        if erreur:
            return erreur

        root_folder = paths["root_folder"]
        ancien_emplacement_dm = paths["ancien_emplacement_dm"]
        ancien_emplacement_full_path = paths["ancien_emplacement_full_path"]
        nouvel_emplacement = paths["nouvel_emplacement"]
        nouvel_emplacement_full_path = paths["nouvel_emplacement_full_path"]


        # Crée le dossier cible si besoin
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Annexes", "Declaration Manifestations"))
        creer_dossier_sur_nas(os.path.join(nouvel_emplacement_full_path, "Work"))


        # On déplace les docs du Dossier DM
        docs_deplaces = reception_deplacer_documents_dossier_dm(dossier_dm=dossier_dm, root_folder=root_folder, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        logger.info(f"{docs_deplaces} fichiers déplacés -> {nouvel_emplacement}")


        # On déplace le fichier carto
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Carto", label_log="CARTO", logger=logger,)


        # On déplace le dossier Work
        reception_copier_sous_dossier_dm(ancien_emplacement_full_path=ancien_emplacement_full_path, nouvel_emplacement_full_path=nouvel_emplacement_full_path, nom_sous_dossier="Work", label_log="DOSSIER WORK", logger=logger,)


        # Si ancien dossier dans "0 - En attente d'un dossier Démarche Numérique", on le supprime
        reception_supprimer_ancien_dossier_dm_si_necessaire(ancien_emplacement_dm=ancien_emplacement_dm, ancien_emplacement_full_path=ancien_emplacement_full_path, logger=logger,)


        # MAJ Dossier DM (emplacement) en BDD
        reception_mettre_a_jour_emplacement_dossier_dm(dossier_dm=dossier_dm, nouvel_emplacement=nouvel_emplacement, logger=logger,)
        '''



        """ ENVOI MAIL A AJOUTER SI BESOIN """
        # erreur = envoyer_notif_mail_dm(
            #     request=request,
            #     dossier=dossier,
            #     document=document,
            #     nature_document=nature_document,
            #     logger=logger,
            #     type_mail="Envoi de l'acte",
            #     libelle_log="Envoi acte",
            #     template_name="mail_en_copie",
            # )
            # if erreur:
            #     return erreur



        # Redirection
        messages.info(request, f"Le dossier Déclaration Manifestations « {dossier_dm.nom_dossier} » a bien été archivé.")
        return redirect(reverse("dossier_manif_sportive_sans_ds_archive", kwargs={"numero": num_dossier_dm}))
    
        # return redirect(request.META.get("HTTP_REFERER", "/"))

    except Exception as e:
        identifiant_doss = f"{num_dossier_dm}" if num_dossier_dm else f"(id = {dossier_dm_id})"

        logger.error(f"[Dossier DM {identifiant_doss} - Réception - Non Répondu] Utilisateur : {request.user}. "
                        f"Erreur lors de la soumission d'un avis 'Non Répondu' sur DM : {e}")
            
        return redirect_error(request, f"Une erreur est survenue lors de la soumission de l'avis sur Déclaration Manifestations. Contactez le support si besoin.")


@login_required
@require_POST
def declaration_manifestations_classer_comme_annule(request):
    """Archive un dossier DM seul sans rendre d'avis et le place à l'étape Annulé."""
    logger.info("")
    num_dossier_dm = None

    donnees, erreur = reception_lire_donnees_formulaire_avis_dm(
        request,
        acte_obligatoire=False,
        label_action="Classé comme annulé",
        logger=logger,
    )
    if erreur:
        return erreur

    prescriptions = donnees["prescriptions"]
    dossier_dm_id = donnees["dossier_dm_id"]
    fichiers = donnees["fichiers"]

    erreur = reception_verifier_acces_et_fichiers_avis_dm(
        request,
        fichiers=fichiers,
        label_action="Classé comme annulé",
        logger=logger,
        dossier_dm_id=dossier_dm_id,
    )
    if erreur:
        return erreur

    try:
        with transaction.atomic():
            contexte, erreur = reception_charger_contexte_avis_dm(
                request,
                dossier_dm_id=dossier_dm_id,
                nom_etape_cible="Annulé",
                label_action="Classé comme annulé",
                logger=logger,
            )
            if erreur:
                return erreur

            dossier_dm = contexte["dossier_dm"]
            num_dossier_dm = contexte["num_dossier_dm"]
            reception_rendre_avis_et_mettre_a_jour_dm(
                prescriptions=prescriptions,
                code_avis_dm=0,
                reponse_avis_bdd="non répondu",
                contexte=contexte,
                logger=logger,
            )

        messages.success(
            request,
            f"Le dossier Déclaration Manifestations « {dossier_dm.nom_dossier} » a été classé comme annulé.",
        )
        return redirect(
            reverse(
                "dossier_manif_sportive_sans_ds_archive",
                kwargs={"numero": num_dossier_dm},
            )
        )

    except Exception as e:
        identifiant_doss = (
            f"{num_dossier_dm}" if num_dossier_dm else f"(id = {dossier_dm_id})"
        )
        logger.error(
            f"[Dossier DM {identifiant_doss} - Réception - Annulation] "
            f"Utilisateur : {request.user}. Erreur lors du classement comme annulé : {e}"
        )
        return redirect_error(
            request,
            "Une erreur est survenue lors du classement comme annulé sur "
            "Déclaration Manifestations. Contactez le support si besoin.",
        )




