import os
import re
import logging

import smbclient
from smbprotocol.exceptions import SMBException

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from autorisations.models.models_instruction import Action, DossierAction
from autorisations.models.models_utilisateurs import Instructeur
from autorisations.models.models_documents import (
    Document,
    DocumentNature,
    DossierDocument,
)


PROJETS_ACTES_OU_RAPPORT = Q(id_nature__est_acte=True) | Q(id_nature__nature="Projet Rapport CA")
ACTION_CHANGEMENT_NUMERO_ACTE = "Numéro d'acte changé"
_NUMERO_ACTUEL = object()
DESCRIPTION_DOCUMENTS_ENVOYES = 'Documents envoyés :\n'


def description_documents_envoyes(liaisons):
    titres = [lien.id_document.titre for lien in liaisons
              if lien.id_document.id_statut and lien.id_document.id_statut.statut.casefold() == 'à envoyer']
    return DESCRIPTION_DOCUMENTS_ENVOYES + '\n'.join(titres)


def renseigner_survol_documents_envoyes(dossier, documents):
    """Associe la trace d'envoi aux documents, sans utiliser leur date de création."""
    documents = {doc.pk: doc for doc in documents}
    if not documents:
        return
    actions = list(DossierAction.objects.filter(id_dossier=dossier, id_action__action='Acte envoyé')
        .select_related('id_instructeur__id_agent_autorisations').order_by('-date', '-pk'))
    for document in documents.values():
        document.envoi_title = ''
        candidates = [action for action in actions
                      if (action.description or '').startswith(DESCRIPTION_DOCUMENTS_ENVOYES)
                      and document.titre in action.description.splitlines()[1:]]
        # Ancien circuit : une seule trace d'envoi ne présente pas d'ambiguïté de cycle.
        if not candidates and len(actions) == 1 and not actions[0].description:
            if document.date and actions[0].date and document.date <= actions[0].date:
                candidates = actions
        if not candidates:
            continue
        action = candidates[0]
        if not action.date:
            continue
        personne = action.id_instructeur
        agent = personne.id_agent_autorisations if personne else None
        auteur = ' '.join(part for part in ((agent.prenom or '').strip(), (agent.nom or '').strip().upper()) if part) if agent else ''
        auteur = auteur or (personne.email if personne else '')
        date = timezone.localtime(action.date).strftime('%d/%m/%Y')
        document.envoi_title = f'Envoyé par {auteur} le {date}' if auteur else f'Envoyé le {date}'


def numero_document(document):
    return (document.numero_reference if getattr(getattr(document, "id_nature", None), "numerotation_manuelle", False) is True
            else document.numero)


def cle_acte(document):
    """Une référence libre identique ne constitue pas une liaison entre actes."""
    if getattr(document.id_nature, "numerotation_manuelle", False) is True:
        return (document.id_nature_id, document.id_document_reference_id or document.pk, document.numero_reference)
    return (document.id_nature_id, document.numero)


def filtre_documents_numerotes():
    return (Q(id_document__numero__isnull=False) & ~Q(id_document__numero="")
            | Q(id_document__numero_reference__isnull=False) & ~Q(id_document__numero_reference=""))


def filtre_meme_acte(document):
    if getattr(document.id_nature, "numerotation_manuelle", False) is True:
        racine = document.id_document_reference_id or document.pk
        return (Q(id_document_id=racine) | Q(id_document__id_document_reference_id=racine)) & Q(
            id_document__id_nature=document.id_nature, id_document__numero_reference=document.numero_reference)
    return Q(id_document__id_nature=document.id_nature, id_document__numero=document.numero)


def valider_reference_acte(valeur):
    valeur = (valeur or "").strip()
    if not valeur or len(valeur) > 150 or re.search(r'[\x00-\x1f\x7f]', valeur):
        raise ValidationError("Saisissez une référence d’acte de 1 à 150 caractères, sans retour à la ligne.")
    return valeur


def formater_numero_acte(numero, nature):
    """Affichage utilisé pour les projets d'acte et leur historique."""
    return nature.formater_numero(numero) if nature else (numero or "")


def get_types_actes_selectionnables():
    return DocumentNature.objects.filter(est_acte=True, actif=True).order_by("ordre_affichage", "nature", "id")


def get_type_acte(valeur, *, nouveau=False):
    """Les nouveaux formulaires transmettent l'ID ; les anciens onglets restent compatibles."""
    valeur = str(valeur or "").strip()
    filtres = {"pk": int(valeur)} if valeur.isdecimal() else {"nature": valeur}
    queryset = DocumentNature.objects.filter(est_acte=True, **filtres)
    if nouveau:
        queryset = queryset.filter(actif=True)
    return queryset.first()


def est_projet_acte_ou_rapport(document):
    return document.id_nature.est_acte or document.id_nature.nature == "Projet Rapport CA"


def get_projets_work_manquants(dossier):
    """Retourne les projets dont le fichier physique n'existe plus dans Work."""
    emplacement_work = normaliser_emplacement(f"{dossier.emplacement}/Work/")
    document_ids = DossierDocument.objects.filter(id_dossier=dossier).values_list(
        "id_document_id", flat=True
    )
    projets = (
        Document.objects
        .filter(PROJETS_ACTES_OU_RAPPORT, id__in=document_ids)
        .select_related("id_nature")
        .distinct()
    )
    manquants = []
    racine_nas = os.environ.get("NAS_ROOT", "")
    for document in projets:
        if normaliser_emplacement(document.emplacement) != emplacement_work:
            continue
        chemin = os.path.join(racine_nas, document.emplacement, document.titre).replace("\\", "/")
        if not smbclient.path.isfile(chemin):
            manquants.append(document)
    return manquants


def get_projet_acte_source(document_id, dossier_courant, nature=None):
    liaison = (
        DossierDocument.objects
        .select_related("id_document__id_nature", "id_dossier")
        .filter(id_document_id=document_id)
        .exclude(id_dossier=dossier_courant)
        .first()
    )
    if not liaison or not numero_document(liaison.id_document):
        raise ValidationError(
            "Le projet d’acte sélectionné est introuvable ou ne possède pas de numéro."
        )
    if (
        not liaison.id_document.id_nature.est_acte
        or (nature and str(nature) not in {str(liaison.id_document.id_nature_id), liaison.id_document.id_nature.nature})
    ):
        raise ValidationError(
            "Le projet d’acte sélectionné n’a pas le type d’acte attendu."
        )
    return liaison.id_document


def reprendre_numero_projet_acte(
    document, source, dossier, utilisateur, *, ancien_numero=_NUMERO_ACTUEL,
):
    """Reprend un numéro et conserve sa provenance dans la timeline du dossier."""
    if document.id_nature_id != source.id_nature_id:
        raise ValidationError(
            "Les deux projets doivent avoir le même type d’acte."
        )

    valeur_source = numero_document(source)
    if not valeur_source:
        raise ValidationError("Le projet d’acte source ne possède pas de numéro.")

    # La modification du numéro et sa trace doivent réussir ensemble.
    with transaction.atomic():
        document_actuel = Document.objects.select_for_update().get(pk=document.pk)
        if ancien_numero is _NUMERO_ACTUEL:
            ancien_numero = numero_document(document_actuel)

        manuel = getattr(document.id_nature, "numerotation_manuelle", False) is True
        if manuel and (source.id_document_reference_id or source.pk) == document.pk:
            raise ValidationError("Ce projet reprend déjà la référence de ce document. Choisissez un autre projet.")
        nouvelle_liaison = manuel and document_actuel.id_document_reference_id != (source.id_document_reference_id or source.pk)
        if ancien_numero != valeur_source or nouvelle_liaison:
            instructeur = Instructeur.objects.filter(
                email__iexact=(utilisateur.email or "").strip(),
            ).first()
            if not instructeur:
                raise ValidationError("Le profil instructeur est introuvable.")
            action = Action.objects.filter(action=ACTION_CHANGEMENT_NUMERO_ACTE).first()
            if not action:
                raise ValidationError(
                    f"L’action « {ACTION_CHANGEMENT_NUMERO_ACTE} » est absente des références. "
                    "Contactez le support.",
                )
            numero_source = (
                DossierDocument.objects.filter(id_document=source)
                .exclude(id_dossier=dossier).order_by("id")
                .values_list("id_dossier__numero", flat=True).first()
            )
            if numero_source is None:
                raise ValidationError("Le dossier source du numéro est introuvable.")

        if manuel:
            document.numero_reference = valeur_source
            document.id_document_reference_id = source.id_document_reference_id or source.pk
            document.numero = None
            document.save(update_fields=["numero", "numero_reference", "id_document_reference"])
        else:
            document.numero = valeur_source
            if document_actuel.numero != valeur_source:
                document.save(update_fields=["numero"])

        if ancien_numero != valeur_source or nouvelle_liaison:
            changement = (
                f"{ancien_numero} → {valeur_source}"
                if ancien_numero else f"Numéro attribué : {valeur_source}"
            )
            DossierAction.objects.create(
                id_dossier=dossier,
                id_instructeur=instructeur,
                id_action=action,
                description=(
                    f"{document.id_nature.nature} : {changement}\n"
                    f"Numéro repris depuis le dossier n° {numero_source}\n"
                    f"Numéro d’acte affiché : {formater_numero_acte(valeur_source, document.id_nature)}"
                ),
            )
    return ancien_numero


def build_documents_for_dossier(dossier):
    """
    Construit toutes les informations liées aux documents / actes d’un dossier.
    Retourne un dict directement utilisable dans le template.
    """

    # Tous les documents liés au dossier
    docs_du_dossier = (
        DossierDocument.objects
        .filter(id_dossier=dossier)
        .select_related(
            "id_document__id_statut",
            "id_document__id_nature"
        )
    )

    # Liste brute des emplacements
    emplacements_documents = [ f"{dd.id_document.emplacement}{dd.id_document.titre}" for dd in docs_du_dossier ]

    # Annexes instructeur
    justificatifs_classement_tous = [
        dd.id_document
        for dd in docs_du_dossier
        if (dd.id_document.description or "").startswith("Justificatif du classement sans suite")
    ]
    justificatifs_classement = sorted(
        justificatifs_classement_tous,
        key=lambda document: document.date,
        reverse=True,
    )[:1]

    justificatifs_refus_tous = [
        dd.id_document
        for dd in docs_du_dossier
        if (dd.id_document.description or "").startswith("Justificatif du refus")
    ]
    justificatifs_refus = sorted(
        justificatifs_refus_tous,
        key=lambda document: document.date,
        reverse=True,
    )[:1]

    justificatifs_acceptation_tous = [
        dd.id_document
        for dd in docs_du_dossier
        if (dd.id_document.description or "").startswith(
            ("Justificatif de l'acceptation", "Justificatif du acceptation")
        )
    ]
    justificatifs_acceptation = sorted(
        justificatifs_acceptation_tous,
        key=lambda document: document.date,
        reverse=True,
    )[:1]

    justificatifs_annulation_tous = [
        dd.id_document
        for dd in docs_du_dossier
        if (dd.id_document.description or "").startswith(
            "Justificatif du classement comme annulé"
        )
    ]
    justificatifs_annulation = sorted(
        justificatifs_annulation_tous,
        key=lambda document: document.date,
        reverse=True,
    )[:1]

    annexes_instructeur = [
        dd.id_document
        for dd in docs_du_dossier
        if dd.id_document.id_nature.nature.lower() == "annexe instructeur"
        and dd.id_document not in justificatifs_classement_tous
        and dd.id_document not in justificatifs_refus_tous
        and dd.id_document not in justificatifs_acceptation_tous
        and dd.id_document not in justificatifs_annulation_tous
    ]

    # Liste des titres pour la section Actes du NAS
    documents_actes = Document.objects.filter(
        emplacement=f"{dossier.emplacement}/Actes/"
    ).values_list("titre", flat=True)

    # Actes filtrés par statut & nature
    def filtre_actes(statuts, avec_rapport=False, published_only=False):
        résultats = []
        for dd in docs_du_dossier:
            doc = dd.id_document
            stat = doc.id_statut.statut.lower() if doc.id_statut else ""
            est_acte = doc.id_nature.est_acte or (avec_rapport and doc.id_nature.nature == "Projet Rapport CA")
            if stat in statuts and est_acte:
                if not published_only or doc.publie_au_raa:
                    résultats.append(doc)

        return résultats

    acte_a_valider = filtre_actes(["à valider"])
    acte_a_relire = filtre_actes(["à relire"], avec_rapport=True)
    acte_a_signer = filtre_actes(["à signer"])
    acte_a_envoyer = filtre_actes(["à envoyer"])
    acte_valide_avant_demande_avis = filtre_actes(["validé avant demande d'avis"])
    acte_envoye = filtre_actes(["envoyé"])
    acte_envoye_et_publie = filtre_actes(["envoyé"], published_only=True)
    acte_envoye_et_pas_publie = [doc for doc in acte_envoye if not doc.publie_au_raa]

    # Paramètres PDF
    resume_pdf_titre = f"dossier-{dossier.numero}.pdf"

    # Rapports CA
    projets_rapport_ca = [
        dd.id_document
        for dd in docs_du_dossier
        if dd.id_document.id_nature.nature.lower() == "projet rapport ca"
    ]

    rapports_ca = [
        dd.id_document
        for dd in docs_du_dossier
        if dd.id_document.id_nature.nature.lower() == "rapport ca"
    ]

    rapports_ca_envoyes = [
        dd.id_document
        for dd in docs_du_dossier
        if dd.id_document.id_nature.nature.lower() == "rapport ca"
        and dd.id_document.id_statut
        and dd.id_document.id_statut.statut.lower() == "envoyé"
    ]

    rapport_ca_requis = any(
        dd.id_document.id_nature.est_acte and dd.id_document.id_nature.rapport_ca_obligatoire
        and dd.id_document.id_statut and dd.id_document.id_statut.statut.lower() != "envoyé"
        for dd in docs_du_dossier
    )

    rapport_ca_present = any(
        dd.id_document.id_nature.est_acte and dd.id_document.id_nature.rapport_ca_obligatoire
        and dd.id_document.id_statut
        for dd in docs_du_dossier
    )

    actes = [dd.id_document for dd in docs_du_dossier if dd.id_document.id_nature.est_acte]
    acte_courant = next((doc for doc in actes if doc.id_statut and doc.id_statut.statut.lower() != "envoyé"), actes[0] if actes else None)



    work_files = []

    dossier_work_path = os.path.join(os.environ.get("NAS_ROOT"), dossier.emplacement, "Work")
    dossier_work_path = dossier_work_path.replace("\\", "/")

    try:
        if smbclient.path.exists(dossier_work_path):
            for nom in smbclient.listdir(dossier_work_path):
                lower = nom.lower()
                if lower.endswith((".doc", ".docx", ".odt")):
                    work_files.append(nom)
    except (OSError, SMBException):
        logging.getLogger(__name__).exception('Lecture de Work indisponible dossier=%s', dossier.numero)
        work_files = []

    work_files.sort(key=str.lower)

    # Les projets d'acte restent volontairement modifiables dans Work. Si un
    # utilisateur renomme physiquement l'un d'eux, le Document conserve son
    # identifiant mais doit être réassocié manuellement au nouveau nom.
    emplacement_work = normaliser_emplacement(f"{dossier.emplacement}/Work/")
    titres_work = {nom.casefold() for nom in work_files}
    for liaison in docs_du_dossier:
        document = liaison.id_document
        document.fichier_work_manquant = (
            est_projet_acte_ou_rapport(document)
            and normaliser_emplacement(document.emplacement) == emplacement_work
            and document.titre.casefold() not in titres_work
        )



    return {
        "emplacements_documents": emplacements_documents,
        "annexes_instructeur": annexes_instructeur,
        "justificatifs_classement": justificatifs_classement,
        "justificatifs_refus": justificatifs_refus,
        "justificatifs_acceptation": justificatifs_acceptation,
        "justificatifs_annulation": justificatifs_annulation,
        "titres_documents_actes": list(documents_actes),
        "doc_a_valider": acte_a_valider,
        "doc_a_relire": acte_a_relire,
        "doc_a_signer": acte_a_signer,
        "doc_a_envoyer": acte_a_envoyer,
        "doc_valide_avant_demande_avis": acte_valide_avant_demande_avis,
        "doc_envoye": acte_envoye,
        "doc_envoye_et_publie": acte_envoye_et_publie,
        "acte_envoye_et_pas_publie": acte_envoye_et_pas_publie,
        "resume_pdf_titre": resume_pdf_titre,
        "projets_rapport_ca": projets_rapport_ca,
        "rapports_ca": rapports_ca,
        "rapports_ca_envoyes": rapports_ca_envoyes,
        "rapport_ca_requis": rapport_ca_requis,
        "rapport_ca_present": rapport_ca_present,
        "signature_ca": bool(acte_courant and acte_courant.id_nature.signature_ca),
        "publication_raa_requise": bool(acte_courant and acte_courant.id_nature.publication_raa_requise),
        "types_actes": get_types_actes_selectionnables(),
        "work_files": work_files,
    }



def normaliser_emplacement(emplacement: str | None) -> str:
    if not emplacement:
        return "/"

    emplacement = emplacement.strip().replace("\\", "/")

    while "//" in emplacement:
        emplacement = emplacement.replace("//", "/")

    if not emplacement.endswith("/"):
        emplacement += "/"

    return emplacement
