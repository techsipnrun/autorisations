from document_generation.services.tracking.display import tracking_context
from document_generation.services.tracking.visit import refresh_on_visit
from datetime import timedelta
import time

from django.http import HttpResponseBadRequest
from django.urls import reverse
from django.utils import timezone
import json, os
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Count
from autorisations.models.models_instruction import Champ, Demarche, DemarcheColonneVueEnsemble, DemarcheDateActiviteChamp, DemarcheDateActiviteConfiguration, Dossier, DossierAction, DossierChamp, DossierManifSportive, DossierManifestationLiaison, DossierNote, EtapeDossier, EtatDossier, Message, SynchronisationEtat
from autorisations.models.models_utilisateurs import DossierInstructeur, DossierManifSportiveInstructeur, Groupeinstructeur, GroupeinstructeurDemarche, DossierInterlocuteur, DossierBeneficiaire, EmailOutbox, Instructeur
from autorisations import settings
from autorisations.models.models_documents import Document, DossierDocument, DossierManifSportiveDocument
from autorisations.utils.nas_fonctions import _normalize_unc_path
from instruction.utils.carto_utils import intersecte_coeur_de_parc
from instruction.utils.avis_dm_utils import (
    get_avis_dm_le_plus_recent,
    get_dates_demande_avis_dm,
)
from instruction.utils.dm import documents_deposes_sur_DM, user_recoit_notifications_reception_manif_sportive
from instruction.utils.dossier_utils import ajouter_message_groupe_instructeur, build_champs_prepares, build_timeline_for_dossier, count_unread_messages_for_dossier, get_actions_possibles, get_actions_possibles_DM, get_beneficiaire_for_dossier, get_demandeur_for_dossier, get_motif_decision, redirect_error, safe_enregistrer_action
from instruction.utils.files_utils import load_geojson
from instruction.utils.annexes_notes import preparer_annexes_notes
from instruction.utils.ensembles_dossiers import contexte_dossiers_lies
from instruction.utils.utilisateurs_utils import envoi_auto_mail_relance, get_choix_destinataires_notification, get_destinataires_relance_dm
from instruction.utils_instru import dossiers_reception_action_a_faire, enregistrer_action, format_etat_dossier
from DS.call_DS import passer_en_instruction_ds
import logging
import ast
from collections import defaultdict

from synchronisation.utils.instruction import lier_dossier_dm_au_dossier_dn
from instruction.views.errors import dossier_introuvable
from instruction.views.instruction import (
    _contacts_demandeurs_par_dossier,
    configuration_date_activite,
    get_indicateurs_date_activite,
)
from instruction.utils.colonnes_vue_ensemble import (
    TABLEAU_RECEPTION_COMPLET, TABLEAU_RECEPTION_DM, TABLEAU_RECEPTION_DN,
    colonnes_visibles, configurations_colonnes_vue_ensemble, libelles_colonnes,
)


logger = logging.getLogger("ORM_DJANGO")

@login_required
def preinstruction(request):

    etape_affecter = EtapeDossier.objects.filter(etape="À affecter").first()
    if not etape_affecter:
        logger.error("[PREINSTRUCTION] Étape 'À affecter' introuvable.")
        return redirect_error(request, "❌ Erreur interne : étape 'À affecter' introuvable.")

    dossiers = list(
        Dossier.objects.filter(id_etape_dossier=etape_affecter)
        .select_related("id_demarche")
        .order_by("date_depot")
    )

    
    instructeur = Instructeur.objects.filter(email=request.user.email).first()
    if not instructeur:
        logger.warning(f"[PREINSTRUCTION] User {request.user} sans profil Instructeur.")
        messages.warning(request, "⚠️ Vous n’avez pas de profil 'Instructeur'. Contactez le support si besoin.")

    dossiers_actions = set(dossiers_reception_action_a_faire(dossiers, request.user))
    # dossiers_actions = dossiers_reception_action_a_faire(dossiers, request.user)

    # Infos sur les dossiers
    demandeurs = _contacts_demandeurs_par_dossier([dossier.id for dossier in dossiers])
    configurations_date_activite = {
        configuration.id_demarche_id: configuration
        for configuration in DemarcheDateActiviteConfiguration.objects.filter(
            id_demarche_id__in={dossier.id_demarche_id for dossier in dossiers}
        )
    }
    dossier_infos = []
    for dossier in dossiers:

        if dossier.id_demarche.type == "Manifestations sportives":
            # On ne les affiche pas dans cette première partie
            continue


        demandeur = demandeurs.get(dossier.id)
        regles_date_activite = configuration_date_activite(
            configurations_date_activite.get(dossier.id_demarche_id)
        )
        date_activite_passee, date_activite_proche = get_indicateurs_date_activite(
            dossier.date_debut_activite, regles_date_activite
        )
        
        # On affiche le nom et prenom du beneficiaire si jamais le demandeur intermédiaire ne les a pas de renseignés
        # if not demandeur or not(demandeur.prenom and demandeur.nom):
        #     benef = DossierBeneficiaire.objects.filter(id_dossier_interlocuteur=interlocuteur).select_related("id_beneficiaire").first()
        #     demandeur = benef.id_beneficiaire if benef else None

        dossier_infos.append({
            "demarche": dossier.id_demarche.type,
            "date_depot": dossier.date_depot,
            # "demandeur": f"{demandeur.prenom} {demandeur.nom}" if demandeur else "N/A",
            "demandeur": demandeur,
            "nom_dossier": dossier.nom_affiche,
            "nom_dossier_plus_parlant": dossier.nom_dossier_plus_parlant,
            "date_debut_activite": dossier.date_debut_activite,
            "date_activite_passee": date_activite_passee,
            "date_activite_proche": date_activite_proche,
            **regles_date_activite,
            "numero": dossier.numero,
            "action_a_faire": True if dossier in dossiers_actions else False
        })


    # ==================================
    # MANIFESTATIONS SPORTIVES 
    # ==================================
    demarche_manif = Demarche.objects.filter(type="Manifestations sportives").first()
    if not demarche_manif:
        logger.error("[PREINSTRUCTION] Démarche 'Manifestations sportives' introuvable.")
        return redirect_error(request, "❌ Erreur interne : démarche Manif Sportive introuvable.")

    num_demarche_manif_sportive = demarche_manif.numero
    configurations_reception = DemarcheColonneVueEnsemble.objects.filter(
        id_demarche=demarche_manif,
    ).only("tableau", "colonne", "affiche", "libelle_personnalise")
    colonnes_reception = colonnes_visibles(
        demarche_manif.type, configurations_reception
    )
    libelles_reception = libelles_colonnes(
        demarche_manif.type, configurations_reception
    )
    configurations_colonnes_reception = configurations_colonnes_vue_ensemble(
        demarche_manif.type, configurations_reception
    )
    regles_date_activite_manif = configuration_date_activite(
        configurations_date_activite.get(demarche_manif.id)
    )

    etat_actualisation_manif = {
        "en_cours": False,
        "statut": None,
        "message": None,
        "date": None,
    }

    if demarche_manif:
        etat_actualisation_manif = {
            "en_cours": demarche_manif.actualisation_statut == "running",
            "statut": demarche_manif.actualisation_statut,
            "message": demarche_manif.actualisation_message,
            "date": demarche_manif.actualisation_date,
        }


    # CARTO
    coeur_geojson = load_geojson("instruction/static/instruction/carto/fond_coeur_de_parc.geojson")

    # -----------------------------------------------------------
    # Dossiers DM non liés à un Dossier DN et Etape = En réception
    # -----------------------------------------------------------
    dossiers_manif_sportive_DM = (
        DossierManifSportive.objects
        .filter(id_etape__etape="En réception", archive=False)
        .exclude(id__in=DossierManifestationLiaison.objects.values_list("id_dossier_manif", flat=True))
        .order_by("date_debut_evenement")
    )
    dossiers_manif_sportive_DM = list(dossiers_manif_sportive_DM)
    dates_demande_avis_dm = get_dates_demande_avis_dm(
        dm.id for dm in dossiers_manif_sportive_DM
    )
    for dm in dossiers_manif_sportive_DM:
        dm.date_demande_avis = dates_demande_avis_dm.get(dm.id)

    affectations_dm = defaultdict(set)
    for dossier_dm_id, instructeur_id in DossierManifSportiveInstructeur.objects.filter(
        id_dossier_manif_sportive_id__in=[dm.id for dm in dossiers_manif_sportive_DM]
    ).values_list("id_dossier_manif_sportive_id", "id_instructeur_id"):
        affectations_dm[dossier_dm_id].add(instructeur_id)
    relances_dm = {
        ligne["id_dossier_dm_id"]: ligne["total"]
        for ligne in (
            EmailOutbox.objects.filter(
                id_dossier_dm_id__in=[dm.id for dm in dossiers_manif_sportive_DM],
                type_mail="Relance",
                statut="Envoyé",
            )
            .values("id_dossier_dm_id")
            .annotate(total=Count("id"))
        )
    }
    utilisateur_est_receptionniste_dm = user_recoit_notifications_reception_manif_sportive(request.user)

    # start = time.time()
    # nb_inter = 0

    # Intersection Coeur de Parc
    for dm in dossiers_manif_sportive_DM :
        instructeurs_affectes = affectations_dm[dm.id]
        dm.action_a_faire = (
            instructeur.id in instructeurs_affectes
            if instructeurs_affectes and instructeur
            else not instructeurs_affectes and utilisateur_est_receptionniste_dm
        )
        today = timezone.localdate()
        
        dm.date_evenement_passee = (
            dm.date_debut_evenement
            and dm.date_debut_evenement.date() < today
        )

        dm.date_evenement_dans_moins_un_mois = (
            dm.date_debut_evenement
            and today <= dm.date_debut_evenement.date() <= today + timedelta(days=30)
        )
        # Un DM orphelin n'a pas de Dossier DN : sa date d'événement est donc
        # la date d'activité affichée dans le tableau Réception.
        dm.date_debut_activite = dm.date_debut_evenement
        dm.date_activite_passee, dm.date_activite_proche = get_indicateurs_date_activite(
            dm.date_debut_activite, regles_date_activite_manif
        )
        dm.couleur_alerte = regles_date_activite_manif["couleur_alerte"]
        dm.couleur_passee = regles_date_activite_manif["couleur_passee"]



        dm.nb_relances = 0
        coeur_de_parc_non_calcule = dm.coeur_de_parc is None

        # En théorie on devrait jamais etre dans ce cas là
        if coeur_de_parc_non_calcule :
            dm.coeur_de_parc = intersecte_coeur_de_parc(dm.geometrie, coeur_geojson)
            dm.save(update_fields=["coeur_de_parc"])

        if dm.coeur_de_parc == True :
            # Les relances historiques restent comptabilisées, y compris lorsque
            # la date de l'événement est passée.
            nb_relances = relances_dm.get(dm.id, 0)

            # L'envoi automatique reste réservé aux dossiers dont l'événement
            # n'est pas passé. Pour un dossier déjà calculé, l'avis DM doit exister.
            peut_envoyer_relance_auto = (
                nb_relances == 0
                and get_destinataires_relance_dm(dm)
                and not dm.date_evenement_passee
                and (coeur_de_parc_non_calcule or hasattr(dm, "avis"))
            )
            if peut_envoyer_relance_auto :
                if not envoi_auto_mail_relance(dm) :
                    messages.warning(request, f"Echec de l'envoi du mail de relance automatique pour le dossier Déclaration Manifestations "
                                              f"{dm.numero_dossier_declaration_manifestations}, vous pouvez ré-essayer manuellement.")
                else :
                    nb_relances += 1

            dm.nb_relances = nb_relances
            

            # nb_inter+=1

    # end = time.time()
    # print(f"nombre d'intersections calculées : {nb_inter} ")
    # print(f"⏱ Temps d'exécution : {end - start:.3f} secondes")

    # ----------------------------------------------
    # Dossiers DN 'A affecter' et non liés à un Dossier DM
    # ----------------------------------------------
    dossiers_manif_sportive_DS = (
        Dossier.objects.filter(id_demarche__type="Manifestations sportives", id_etape_dossier__etape="À affecter")
        .exclude(id__in=DossierManifestationLiaison.objects.values_list("id_dossier", flat=True))
        .select_related("id_demarche")
        .order_by("date_depot")
    )
    dossiers_manif_sportive_DS = list(dossiers_manif_sportive_DS)

    dossiers_ds_ids = [dossier.id for dossier in dossiers_manif_sportive_DS]
    beneficiaires_ds = {
        beneficiaire.id_dossier_interlocuteur.id_dossier_id: beneficiaire.id_beneficiaire
        for beneficiaire in (
            DossierBeneficiaire.objects
            .filter(id_dossier_interlocuteur__id_dossier_id__in=dossiers_ds_ids)
            .select_related("id_beneficiaire", "id_dossier_interlocuteur")
        )
    }
    champs_manif = defaultdict(dict)
    for dossier_id, nom_champ, valeur in DossierChamp.objects.filter(
        id_dossier_id__in=dossiers_ds_ids,
        id_champ__nom__in=[
            "Numéro du dossier sur la plateforme déclaration-manifestations",
            "Nom de la manifestation",
        ],
    ).values_list("id_dossier_id", "id_champ__nom", "valeur"):
        champs_manif[dossier_id][nom_champ] = valeur

    dossiers_manif_sportive_DS_infos = []
    dossiers_actions_ids = {d.id for d in dossiers_actions}
    for dossier in dossiers_manif_sportive_DS:

        dossier.action_a_faire = dossier.id in dossiers_actions_ids

        # --- 1. Bénéficiaire ---
        beneficiaire = beneficiaires_ds.get(dossier.id)

        nom_demandeur = f"{beneficiaire.nom} {beneficiaire.prenom}" if beneficiaire else "N/A"

        # --- 2. Numéro de dossier DM ---
        numero_dm = champs_manif[dossier.id].get(
            "Numéro du dossier sur la plateforme déclaration-manifestations"
        ) or "N/A"


        # --- 3. Nom de la manifestation ---
        nom_manifestation = (dossier.nom_dossier_plus_parlant or dossier.nom_dossier_genere
                            or champs_manif[dossier.id].get("Nom de la manifestation") or "N/A")
        date_activite_passee, date_activite_proche = get_indicateurs_date_activite(
            dossier.date_debut_activite, regles_date_activite_manif
        )

        dossiers_manif_sportive_DS_infos.append({
            "dossier": dossier,
            "nom_demandeur": nom_demandeur,
            "numero_dm": numero_dm,
            "nom_manifestation": nom_manifestation,
            "date_activite_passee": date_activite_passee,
            "date_activite_proche": date_activite_proche,
            **regles_date_activite_manif,
        })



    # -------------------------------------
    # Dossiers DN liés à un Dossier DM
    # -------------------------------------
    dossiers_manif_sportive_complet = Dossier.objects.filter(
        id_demarche__type="Manifestations sportives",
        id__in=DossierManifestationLiaison.objects.values_list("id_dossier", flat=True),
        id_etape_dossier__etape="À affecter"
    )

    # Récupération des liaisons
    liaisons = list(
        DossierManifestationLiaison.objects.filter(
            id_dossier__in=dossiers_manif_sportive_complet
        ).select_related("id_dossier", "id_dossier_manif")
    )
    dates_demande_avis_dm = get_dates_demande_avis_dm(
        liaison.id_dossier_manif_id for liaison in liaisons
    )


    # Création d’un dictionnaire : dossier → dossier_manif
    for liaison in liaisons:
        dossierDN = liaison.id_dossier
        dossierDN.action_a_faire = dossierDN.id in dossiers_actions_ids

        # Intersection Coeur de parc
        dossier_dm = liaison.id_dossier_manif
        # Pour un dossier complet, la date calculée depuis les sources du
        # Back Office fait foi. Avant la première synchronisation, on conserve
        # la date DM comme solution de repli pour ne pas laisser la cellule vide.
        dossierDN.date_activite_reception = (
            dossierDN.date_debut_activite or dossier_dm.date_debut_evenement
        )
        dossierDN.date_activite_passee, dossierDN.date_activite_proche = get_indicateurs_date_activite(
            dossierDN.date_activite_reception, regles_date_activite_manif
        )
        dossierDN.couleur_alerte = regles_date_activite_manif["couleur_alerte"]
        dossierDN.couleur_passee = regles_date_activite_manif["couleur_passee"]
        dossier_dm.date_demande_avis = dates_demande_avis_dm.get(dossier_dm.id)
        dossier_dm.date_reception_complete = max(
            (
                date
                for date in (dossierDN.date_depot, dossier_dm.date_demande_avis)
                if date
            ),
            default=None,
        )
        if dossier_dm.coeur_de_parc is None :
            dossier_dm.coeur_de_parc = intersecte_coeur_de_parc(dossier_dm.geometrie, coeur_geojson)
            dossier_dm.save(update_fields=["coeur_de_parc"])

    dossiers_manif_sportive_complet_map = { liaison.id_dossier: liaison.id_dossier_manif for liaison in liaisons }


    # Tri (date début de course croissante)
    dossiers_manif_sportive_complet_list = sorted(
        dossiers_manif_sportive_complet_map.items(),
        key=lambda pair: pair[1].date_debut_evenement or timezone.datetime.min,
    )

    ###############################
    # Infos sur la synchro
    ###############################
    etat_global = SynchronisationEtat.objects.filter(id=1).values("en_cours").first()

    

    return render(request, 'instruction/preinstruction.html', {
        "dossier_infos": dossier_infos,
        "num_demarche_manif_sportive": num_demarche_manif_sportive,
        "colonnes_reception_dm": colonnes_reception[TABLEAU_RECEPTION_DM],
        "colonnes_reception_dn": colonnes_reception[TABLEAU_RECEPTION_DN],
        "colonnes_reception_complet": colonnes_reception[TABLEAU_RECEPTION_COMPLET],
        "libelles_reception_dm": libelles_reception[TABLEAU_RECEPTION_DM],
        "libelles_reception_dn": libelles_reception[TABLEAU_RECEPTION_DN],
        "libelles_reception_complet": libelles_reception[TABLEAU_RECEPTION_COMPLET],
        "colonnes_reception_dm_ordonnee": configurations_colonnes_reception[TABLEAU_RECEPTION_DM],
        "colonnes_reception_dn_ordonnee": configurations_colonnes_reception[TABLEAU_RECEPTION_DN],
        "colonnes_reception_complet_ordonnee": configurations_colonnes_reception[TABLEAU_RECEPTION_COMPLET],
        "reception_dm_colspan": sum(colonnes_reception[TABLEAU_RECEPTION_DM].values()),
        "reception_dn_colspan": sum(colonnes_reception[TABLEAU_RECEPTION_DN].values()),
        "reception_complet_colspan": sum(colonnes_reception[TABLEAU_RECEPTION_COMPLET].values()),
        "dossiers_manif_sportive_DM": dossiers_manif_sportive_DM,
        "dossiers_manif_sportive_DS_infos": dossiers_manif_sportive_DS_infos,
        "dossiers_manif_sportive_complet": dossiers_manif_sportive_complet_list,
        "instructeur": instructeur,
        "django_env" : settings.ENVIRONMENT,
        "etat_actualisation_manif": etat_actualisation_manif,
        "etat_global": etat_global,
        "today": timezone.localdate(),
        })



@login_required
def preinstruction_dossier(request, numero):

    dossier = Dossier.objects.filter(numero=numero).first()
    if not dossier:
        logger.error(f"[PREINSTRUCTION DOSSIER] Erreur lors de l'affichage de la page par {request.user} : Dossier {numero} introuvable.")
        return dossier_introuvable(request, numero, "DN")

    # Normalisation du path complet
    chemin_complet = dossier.emplacement
    if not chemin_complet.startswith(os.getenv('NAS_ROOT')):
        chemin_complet = os.path.join(os.getenv('NAS_ROOT'), chemin_complet)
    chemin_complet = _normalize_unc_path(chemin_complet)
    
    ########################################
    # Menu déroulant avec les choix d'étapes
    ########################################

    etape_actuelle = dossier.id_etape_dossier if hasattr(dossier, "id_etape_dossier") else None

    dossier_sppn = dossier.id_demarche.service == 'SPPN'
    # etapes_custom = get_etapes_custom(
    #     present_sur_ds=dossier.present_sur_ds,
    #     dossier_sppn=dossier_sppn,
    #     etape_actuelle=etape_actuelle.etape if etape_actuelle else "",
    #     demarche_type=dossier.id_demarche.type
    # )



    ####################################
    # Charger les fonds de carte GeoJSON
    ####################################
    fond_coeur_de_parc = load_geojson("instruction/static/instruction/carto/fond_coeur_de_parc.geojson")
    fond_aire_adhesion = load_geojson("instruction/static/instruction/carto/aire_adhesion.geojson")
    fond_mafate = load_geojson("instruction/static/instruction/carto/COT_MAFATE.geojson")
    perimetre_secteurs = load_geojson("instruction/static/instruction/carto/perimetre_secteur.geojson")
    pois_json = load_geojson("instruction/static/instruction/carto/pois.json")


    ####################################
    # Champs du formulaire DS
    ####################################
    champs_prepares, nb_cartes = build_champs_prepares(dossier)


    ####################################
    # Groupe Instructeurs
    ####################################
    # Groupes Instructeurs de la Démarche
    groupes_instructeurs = Groupeinstructeur.objects.filter(groupeinstructeurdemarche__id_demarche=dossier.id_demarche).order_by("nom")

    # Instructeurs du Dossier
    instructeurs_dossier = set(DossierInstructeur.objects.filter(id_dossier=dossier).values_list("id_instructeur_id", flat=True))

    # Instructeur connecté
    instructeur_connecte = (Instructeur.objects.filter(email=request.user.email).select_related("id_agent_autorisations").first())
    
    # Membres du groupe instructeur associé au Dossier
    membres_groupe = []
    if dossier.id_groupeinstructeur:
        membres_groupe = [
            m.id_instructeur
            for m in dossier.id_groupeinstructeur
                .groupeinstructeurinstructeur_set
                .select_related("id_instructeur__id_agent_autorisations")
        ]

    membres_groupe_ids = {instructeur.id for instructeur in membres_groupe}
    autres_instructeurs_du_dossier = list(
        Instructeur.objects
        .filter(id__in=instructeurs_dossier - membres_groupe_ids)
        .select_related("id_agent_autorisations")
        .order_by("id_agent_autorisations__nom", "id_agent_autorisations__prenom", "email")
    )


    ###################################################
    # Infos sur le bénéficiaire/demandeur intermediaire
    ###################################################
    beneficiaire = get_beneficiaire_for_dossier(dossier)
    demandeur_intermediaire = None
    interlocuteur = DossierInterlocuteur.objects.filter(id_dossier=dossier).first()
    if interlocuteur and interlocuteur.id_demandeur_intermediaire:
        demandeur_intermediaire = interlocuteur.id_demandeur_intermediaire


    #####################################################
    # TIMELINE : Mapping entre les actions et leurs logos
    #####################################################
    dossier_actions = build_timeline_for_dossier(dossier)


    ################################
    #  Notes & Annexes Instructeur
    ################################
    liaison_notes = DossierManifestationLiaison.objects.filter(id_dossier=dossier).first()
    filtre_notes = Q(id_dossier=dossier)
    if liaison_notes:
        filtre_notes |= Q(id_dossier_manif_sportive=liaison_notes.id_dossier_manif)
    notes_queryset = DossierNote.objects.filter(filtre_notes).select_related(
        "id_instructeur__id_agent_autorisations"
    ).order_by("-date")

    notes = [
        {
            "id": n.id,
            "note": n.note,
            "date": n.date,
            "instructeur_id": n.id_instructeur.id,
            "origine_dm": n.id_dossier_manif_sportive_id is not None,
            "instructeur": f"{n.id_instructeur.id_agent_autorisations.prenom} {n.id_instructeur.id_agent_autorisations.nom}" 
                            if n.id_instructeur.id_agent_autorisations 
                            else n.id_instructeur.email
        }
        for n in notes_queryset
    ]


    # -----------------------------------
    # Documents du dossier
    # -----------------------------------
    dossier_documents = DossierDocument.objects.filter(id_dossier=dossier).select_related("id_document__id_nature")
    emplacements_documents = [ f"{doc.id_document.emplacement}{doc.id_document.titre}" for doc in dossier_documents]


    # Documents de nature "Annexe instructeur"
    annexes_instructeur = [
        dd.id_document
        for dd in dossier_documents
        if (dd.id_document.id_nature and (dd.id_document.id_nature.nature or "").lower() == "annexe instructeur")
    ]
    annexes_instructeur = preparer_annexes_notes(annexes_instructeur, dossier, request.user)

    # Résumé PDF du dossier
    resume_pdf_titre = f"dossier-{dossier.numero}.pdf"


    ####################################
    # Dossier Déclaration Manifestations
    ####################################
    doss_manif_sportive = None
    avis_manif_sportive = None
    docs_DM = {}
    # pjs_demandeur_DM = None
    liaison = None
    date_evenement_passee = False
    date_evenement_dans_moins_un_mois = False
    date_debut_manifestation = None
    if dossier.id_demarche.type == "Manifestations sportives":
        sources_date_activite = list(
            DemarcheDateActiviteChamp.objects.filter(id_demarche=dossier.id_demarche)
            .order_by("ordre", "id")
        )
        liaison = DossierManifestationLiaison.objects.filter(id_dossier=dossier).select_related("id_dossier_manif").first()
        if liaison:
            doss_manif_sportive = liaison.id_dossier_manif
            avis_manif_sportive = get_avis_dm_le_plus_recent(doss_manif_sportive)
            
            # Récupération des PJ sur DM + emplacement NAS
            docs_DM = documents_deposes_sur_DM(doss_manif_sportive)

            # Les PJ du demandeur sur Déclaration Manifestations
            # pjs_demandeur_DM = Document.objects.filter(dossiermanifsportivedocument__id_dossier_manif_sportive=doss_manif_sportive, id_nature__nature="Pièce jointe demandeur")

        date_debut_manifestation = (
            dossier.date_debut_activite
            if sources_date_activite
            else (doss_manif_sportive.date_debut_evenement if doss_manif_sportive else None)
        )
        if date_debut_manifestation:
            date_evenement = date_debut_manifestation.date()
            today = timezone.localdate()
            date_evenement_passee = date_evenement < today
            date_evenement_dans_moins_un_mois = (
                today <= date_evenement <= today + timedelta(days=30)
            )


    ###############################
    # Messages non lus
    ###############################
    nb_messages_non_lus = count_unread_messages_for_dossier(dossier, dossier.numero)

    ###############################
    # Infos sur la synchro
    ###############################
    etat_global = SynchronisationEtat.objects.filter(id=1).values("en_cours").first()


    # -------------------------------------------------------------------
    # CLASSIFICATION DU DOSSIER DM CORRESPONDANT (lié / archivé / actif)
    # -------------------------------------------------------------------

    dossier_dm_meme_numero = None
    dossier_dm_meme_numero_deja_lie = None
    dossier_dm_meme_numero_pas_lie_archive = None
    dossier_dm_meme_numero_pas_lie_acte_pas_archive = None

    dossiers_deja_lies_dm_ids = DossierManifestationLiaison.objects.values_list("id_dossier_manif_id", flat=True)

    if dossier.id_demarche.type and dossier.id_demarche.type.lower() == "manifestations sportives":

        champ_num_dm = Champ.objects.filter(nom="Numéro du dossier sur la plateforme déclaration-manifestations").first()
        if champ_num_dm:
            dossierchamp_num_dm = DossierChamp.objects.filter(id_dossier=dossier, id_champ=champ_num_dm).first()

            if dossierchamp_num_dm and dossierchamp_num_dm.valeur:
                numero_dm = dossierchamp_num_dm.valeur.strip()
                dossier_dm_meme_numero = DossierManifSportive.objects.filter(numero_dossier_declaration_manifestations=numero_dm).first()

                if dossier_dm_meme_numero:
                    if dossier_dm_meme_numero.id in dossiers_deja_lies_dm_ids:
                        dossier_dm_meme_numero_deja_lie = dossier_dm_meme_numero
                    else:
                        if dossier_dm_meme_numero.archive:
                            dossier_dm_meme_numero_pas_lie_archive = dossier_dm_meme_numero
                        else:
                            dossier_dm_meme_numero_pas_lie_acte_pas_archive = dossier_dm_meme_numero

    
    dossiers_DM_manif_sportive_non_lie_en_reception = (
        DossierManifSportive.objects
        .filter(
            # avis__etat__iexact="nouveau",
            # avis__reponse_avis__isnull=True,
            # date_debut_evenement__gt=timezone.now(),
            archive=False,
        )
        .exclude(id__in=dossiers_deja_lies_dm_ids)
        .order_by("date_debut_evenement")
    )

    # Actions possibles
    actions_possibles = get_actions_possibles(dossier)
    from instruction.utils.actions_interface import preparer_menu
    actions_menu = preparer_menu(actions_possibles, dossier, "preinstruction")


    DM_API_URL = os.getenv('DM_API_URL')

    agents_notification = get_choix_destinataires_notification()
    auteur_notification = (
        request.user.get_full_name().strip()
        or (str(instructeur_connecte) if instructeur_connecte else "")
        or request.user.email
    )


    refresh_on_visit(dossier.numero)
    return render(request, 'instruction/preinstruction_dossier.html', {
        **tracking_context(dossier, request.user),
        **contexte_dossiers_lies(request, dossier),
        # Dossier
        "dossier": dossier,
        "etat_dossier": format_etat_dossier(dossier.id_etat_dossier.nom),
        "etape_actuelle": etape_actuelle,
        # "etapes_custom": etapes_custom,
        "chemin_complet": chemin_complet,
        "etape_dossier": dossier.id_etape_dossier.etape if dossier.id_etape_dossier else "N/A",
        "dossier_actions": dossier_actions,
        "champs": champs_prepares,
        "doss_manif_sportive": doss_manif_sportive,
        "avis_manif_sportive": avis_manif_sportive,
        # "pjs_demandeur_DM": pjs_demandeur_DM,
        **docs_DM,
        "notes": notes,
        "nb_messages_non_lus": nb_messages_non_lus,
        "synchro_globale_en_cours": etat_global["en_cours"] if etat_global else False,
        "actions_possibles": actions_possibles,
        "actions_menu": actions_menu,
        "motif_decision": get_motif_decision(dossier),

        # Manif sportive
        "dossiers_DM_manif_sportive_a_affecter": dossiers_DM_manif_sportive_non_lie_en_reception,
        "dossier_lie_manif_sportive": liaison is not None,
        "date_debut_manifestation": date_debut_manifestation,
        "date_evenement_passee": date_evenement_passee,
        "date_evenement_dans_moins_un_mois": date_evenement_dans_moins_un_mois,
        "dossier_dm_meme_numero_deja_lie" : dossier_dm_meme_numero_deja_lie,
        "dossier_dm_meme_numero_pas_lie_archive" : dossier_dm_meme_numero_pas_lie_archive,
        "dossier_dm_meme_numero_pas_lie_acte_pas_archive" : dossier_dm_meme_numero_pas_lie_acte_pas_archive,
        
        # Carto
        "coeurData": fond_coeur_de_parc,
        "adhesionData": fond_aire_adhesion,
        "mafateData": fond_mafate,
        "secteursData": perimetre_secteurs,
        "nb_cartes": nb_cartes,
        "pois_json": pois_json,
        
        # Instructeurs
        "groupes_instructeurs": groupes_instructeurs,
        "membres_groupe": membres_groupe,
        "autres_instructeurs_du_dossier": autres_instructeurs_du_dossier,
        "instructeurs_dossier_ids": instructeurs_dossier,
        "instructeur_connecte": instructeur_connecte,
        "agents_notification": agents_notification,
        "auteur_notification": auteur_notification,

        # Documents
        "emplacements_documents": emplacements_documents,
        "annexes_instructeur": annexes_instructeur,
        "resume_pdf_titre": resume_pdf_titre,

        # Contacts
        "beneficiaire": beneficiaire,
        "demandeur_intermediaire": demandeur_intermediaire,
        
        # Settings
        "NAS_ROOT": os.getenv('NAS_ROOT'),
        "is_formulaire_active": True,
        "is_messagerie_active": False,
        "preinstruction_message": request.session.pop("preinstruction_message", None),
        "messages_groupe_instructeur": request.session.pop("messages_bloc_groupe_instructeur", []),
        "messages_notes": request.session.pop("messages_bloc_notes", []),
        "now": timezone.now(),
        "DM_API_URL": DM_API_URL,
    })



@login_required
@require_POST
def changer_groupe_instructeur(request):

    dossier_id = request.POST.get("dossierId")
    groupe_id = request.POST.get("groupeInstructeurId")

    # -----------------
    # Vérifications
    # -----------------
    if not dossier_id :
        logger.error(f"[CHANGER GROUPE INSTRUCTEUR] User {request.user} : groupe_id_ds={groupe_id}, dossier_id non transmis via le formulaire.")
        return redirect_error(request, "❌ Paramètres manquants pour changer le groupe instructeur. Contactez le support.")

    if not groupe_id :
        logger.error(f"[CHANGER GROUPE INSTRUCTEUR] User {request.user} : dossier_id_ds={dossier_id}, groupe_id non transmis via le formulaire.")
        return redirect_error(request, "❌ Paramètres manquants pour changer le groupe instructeur. Contactez le support.")


    dossier = Dossier.objects.filter(id_ds=dossier_id).first()
    if not dossier:
        logger.error(f"[CHANGER GROUPE INSTRUCTEUR] Dossier id_ds={dossier_id} introuvable — User {request.user}")
        return redirect_error(request, "❌ Le dossier est introuvable en base. Contactez le support.")

    dossier_num = dossier.numero


    # Le référentiel Groupe/Démarche est désormais exclusivement géré par AGIDA.
    groupe_demarche = (
        GroupeinstructeurDemarche.objects
        .select_related("id_groupeinstructeur")
        .filter(
            id_groupeinstructeur_id=groupe_id,
            id_demarche=dossier.id_demarche,
        )
        .first()
    )
    if not groupe_demarche:
        logger.error(f"[DOSSIER {dossier_num}] Changement de Groupe Instructeur par {request.user} : Groupe id={groupe_id} introuvable.")
        ajouter_message_groupe_instructeur(
            request,
            "Ce groupe instructeur n'est pas disponible pour cette démarche.",
            "error",
        )
        return redirect(request.META.get('HTTP_REFERER', '/'))

    nom_groupe = groupe_demarche.id_groupeinstructeur.nom
    try:
        with transaction.atomic():
            dossier.id_groupeinstructeur_id = groupe_id
            dossier.save(update_fields=["id_groupeinstructeur"])

            instructeur = Instructeur.objects.filter(email=request.user.email).first()
            safe_enregistrer_action(
                dossier,
                instructeur,
                "Affectation au groupe",
                request,
                description=nom_groupe,
            )

        logger.info(f"[DOSSIER {dossier_num}] Groupe Instructeur AGIDA mis à jour par {request.user} --> Affecté au groupe {nom_groupe}.")
        ajouter_message_groupe_instructeur(
            request, f"Le dossier a bien été affecté au groupe {nom_groupe}.", "success"
        )

    except Exception as e:
        logger.error(f"[DOSSIER {dossier_num}] Erreur de mise à jour du Groupe Instructeur AGIDA par {request.user} : {e}")
        ajouter_message_groupe_instructeur(request, "Erreur interne lors du changement de groupe. Contactez le support.", "error")
        return redirect(request.META.get('HTTP_REFERER', '/'))
   
    return redirect(request.META.get('HTTP_REFERER', '/'))




# @login_required
# def dossier_manif_sportive_sans_ds(request, numero):
#     """
#     Affichage en Reception des Dossiers DM (qui ne sont pas liés à un Dossier DN)
#     """

#     doss_manif_sportive = get_object_or_404(DossierManifSportive, numero_dossier_declaration_manifestations=numero)

#      # Récupération de l'avis lié (OneToOne → un seul)
#     try:
#         avis_manif_sportive = doss_manif_sportive.avis  # grâce à related_name='avis'
#     except Exception:
#         avis_manif_sportive = None  # Aucun avis encore associé

#     # Charger le fond de carte GeoJSON (une seule fois)
#     fond_coeur_de_parc = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/fond_coeur_de_parc.geojson")
#     with open(fond_coeur_de_parc, encoding="utf-8") as f:
#         fond_coeur_de_parc = json.load(f)

#     fond_aire_adhesion = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/aire_adhesion.geojson")
#     with open(fond_aire_adhesion, encoding="utf-8") as f:
#         fond_aire_adhesion = json.load(f)

#     pois_json = os.path.join(settings.BASE_DIR, "instruction/static/instruction/carto/pois.json")
#     with open(pois_json, encoding="utf-8") as f:
#         pois_json = json.load(f)

#     # Les PJ du demandeur sur Déclaration Manifestations
#     pjs_demandeur_DM = Document.objects.filter(dossiermanifsportivedocument__id_dossier_manif_sportive=doss_manif_sportive)


#     # -------------------------------------------------------------------
#     # CLASSIFICATION DES DOSSIERS DN (lié/pas lié, acte envoyé/pas envoyé)
#     # -------------------------------------------------------------------
#     dossiers_deja_lies_ids = DossierManifestationLiaison.objects.values_list("id_dossier_id", flat=True)

#     etapes_avec_acte_deja_envoye = ["À publier au RAA", "Non soumis à autorisation", "Refusé", "Accepté",]
    
#     # DOSSIER DN PAS ARCHIVÉ, PAS LIÉ
#     dossiers_DN_manif_sportive_non_lie = (
#         Dossier.objects
#         .filter(id_demarche__type="Manifestations sportives", date_depot__gte=timezone.now() - timedelta(days=365))
#         .exclude(id__in=dossiers_deja_lies_ids)
#         .exclude(id_etape_dossier__etape__in=etapes_avec_acte_deja_envoye)
#         .select_related("id_demarche", "id_etape_dossier")
#         .order_by("date_depot")
#     )
#     for d in dossiers_DN_manif_sportive_non_lie :
#         champ_nom_manifestation = DossierChamp.objects.filter(id_dossier=d, id_champ__nom="Nom de la manifestation").first()
#         d.nom_manifestation = champ_nom_manifestation.valeur if champ_nom_manifestation and champ_nom_manifestation.valeur else "N/A"
    

#     # DOSSIER DN ARCHIVÉ, PAS LIÉ
#     dossiers_DN_archive_manif_sportive_non_lie = (
#         Dossier.objects
#         .filter(id_demarche__type="Manifestations sportives", date_depot__gte=timezone.now() - timedelta(days=365), id_etape_dossier__etape__in=etapes_avec_acte_deja_envoye)
#         .exclude(id__in=dossiers_deja_lies_ids)
#         .select_related("id_demarche", "id_etape_dossier")
#         .order_by("date_depot")
#     )
#     for d in dossiers_DN_archive_manif_sportive_non_lie :
#         champ_nom_manifestation = DossierChamp.objects.filter(id_dossier=d, id_champ__nom="Nom de la manifestation").first()
#         d.nom_manifestation = champ_nom_manifestation.valeur if champ_nom_manifestation and champ_nom_manifestation.valeur else "N/A"



#     champ_num_dm = Champ.objects.get(nom="Numéro du dossier sur la plateforme déclaration-manifestations")

#     dossier_dn_meme_numero = (
#         Dossier.objects
#         .filter(
#             id_demarche__type="Manifestations sportives",
#             dossierchamp__id_champ=champ_num_dm,
#             dossierchamp__valeur=str(doss_manif_sportive.numero_dossier_declaration_manifestations),
#         )
#         .select_related("id_etape_dossier")
#         .distinct()
#         .first()
#     )

#     dossier_dn_meme_numero_deja_lie = None
#     dossier_dn_meme_numero_pas_lie_acte_envoye = None
#     dossier_dn_meme_numero_pas_lie_acte_pas_envoye = None

#     if dossier_dn_meme_numero:
#         est_deja_lie = DossierManifestationLiaison.objects.filter(id_dossier=dossier_dn_meme_numero).exists()

#         if est_deja_lie:
#             dossier_dn_meme_numero_deja_lie = dossier_dn_meme_numero
#         else:
#             if dossier_dn_meme_numero.id_etape_dossier.etape in etapes_avec_acte_deja_envoye:
#                 dossier_dn_meme_numero_pas_lie_acte_envoye = dossier_dn_meme_numero
#             else:
#                 dossier_dn_meme_numero_pas_lie_acte_pas_envoye = dossier_dn_meme_numero


#     # On récupère le path du Dossier
#     chemin_complet = doss_manif_sportive.emplacement
#     if not chemin_complet.startswith(os.getenv('NAS_ROOT')):
#         chemin_complet = os.path.join(os.getenv('NAS_ROOT'), chemin_complet)
#     chemin_complet = _normalize_unc_path(chemin_complet)

#     # Actions possibles
#     actions_possibles = get_actions_possibles_DM(doss_manif_sportive)


#     # On récupère les actes/annexe déposées sur DM
#     documents_DM = [ d.id_document for d in DossierManifSportiveDocument.objects.filter( id_dossier_manif_sportive=doss_manif_sportive)]

#     actes_natures = {"Avis conforme", "Avis simple", "Déliberation CA", "Arrêté directeur",}

#     actes_deposes_sur_DM = [
#         doc for doc in documents_DM
#         if doc.id_nature.nature in actes_natures
#     ]

#     annexes_deposees_sur_DM = [
#         doc for doc in documents_DM
#         if doc.id_nature.nature == "Annexe instructeur"
#     ]



#     return render(request, 'instruction/dossier_manif_sportive_sans_ds.html', {
#         "doss_manif_sportive": doss_manif_sportive,
#         "pjs_demandeur_DM": pjs_demandeur_DM,
#         "avis_manif_sportive": avis_manif_sportive,
#         "coeurData": fond_coeur_de_parc,
#         "adhesionData": fond_aire_adhesion,
#         "pois_json": pois_json,
#         "dossiers_DN_manif_sportive_non_lie": dossiers_DN_manif_sportive_non_lie,
#         "dossiers_DN_archive_manif_sportive_non_lie": dossiers_DN_archive_manif_sportive_non_lie,
#         "chemin_complet": chemin_complet,
#         "dossier_dn_meme_numero_deja_lie" : dossier_dn_meme_numero_deja_lie,
#         "dossier_dn_meme_numero_pas_lie_acte_envoye" : dossier_dn_meme_numero_pas_lie_acte_envoye,
#         "dossier_dn_meme_numero_pas_lie_acte_pas_envoye" : dossier_dn_meme_numero_pas_lie_acte_pas_envoye,
#         "actions_possibles": actions_possibles,
#         "actes_deposes_sur_DM": actes_deposes_sur_DM,
#         "annexes_deposees_sur_DM": annexes_deposees_sur_DM,
#     })




# @login_required
# @require_POST
# def lier_dossier_manif_sportive_a_DN(request):
#     """
#     Lier manuellement un Dossier DM à un Dossier DN
#     """
    
#     id_dossier_dm = request.POST.get("id_dossier_dm")
#     id_dossier_dn = request.POST.get("id_dossier_dn")

#     # ---------------------------------------------------------
#     # Liaison faite depuis un Dossier Déclaration Manifestations
#     # ---------------------------------------------------------
#     if id_dossier_dm :
#         # --- Récupération du dossier DM ---
#         dossier_manif = get_object_or_404(DossierManifSportive, id=id_dossier_dm)
#         # --- Récupération du dossier DN sélectionné ---
#         id_dossier_dn = request.POST.get("dossier_dn_id")

#         if not id_dossier_dn :
#             return redirect(request.META.get("HTTP_REFERER", "/"))
        
#         dossier_dn = get_object_or_404(Dossier, id=id_dossier_dn)

    
#     # ------------------------------------------------------
#     # Liaison faite depuis un Dossier Démarche Numérique
#     # ------------------------------------------------------
#     elif id_dossier_dn :
#         # --- Récupération du dossier DM ---
#         id_dossier_dm = request.POST.get("dossier_dm_id")
#         # --- Récupération du dossier DN sélectionné ---
#         dossier_dn= get_object_or_404(Dossier, id=id_dossier_dn)

#         if not id_dossier_dm:
#             return redirect(request.META.get("HTTP_REFERER", "/"))

#         dossier_manif = get_object_or_404(DossierManifSportive, id=id_dossier_dm)


#     else :
#         logger.error((f"[RECEPTION] User {request.user} : Tentative de liaison manuelle échouée (Manifestations Sportives). La vue lier_dossier_manif_sportive_a_DN a été appelée sans fournir l'id du Dossier ou l'id du DossierManifSportive"))
#         return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Contactez le support.")

#     # --- Sécurité : vérifier que Dossier DN "Manifestations sportives" + "À affecter" ---
#     if (dossier_dn.id_demarche.type != "Manifestations sportives" or dossier_dn.id_etape_dossier.etape != "À affecter"):
#         return redirect(request.META.get("HTTP_REFERER", "/"))


#     # --- Création liaison + Déplacement/Suppression des fichiers (0 - En attente d'un dossier Démarche Numérique) ---
#     logger.info(f"[RECEPTION] User {request.user} : Tentative de liaison manuelle entre le Dossier DM {dossier_manif.numero_dossier_declaration_manifestations} et le Dossier DN  {dossier_dn.numero} ({dossier_manif.nom_dossier})")
#     success = lier_dossier_dm_au_dossier_dn(dossier_manif, dossier_dn, dossier_dn.emplacement, logger)

#     if not success :
#         return redirect_error(request, f"Erreur lors de la liaison entre les deux dossiers. Contactez le support.")

#     # logger.info(f"[RECEPTION] User {request.user} : Liaison manuelle créée entre le Dossier DM {dossier_manif.numero_dossier_declaration_manifestations} et le Dossier DN  {dossier_dn.numero} ({dossier_manif.nom_dossier})")

#     # --- Redirection ---
#     messages.info(request, f"Liaison créée entre le dossier Déclaration Manifestations {dossier_manif.numero_dossier_declaration_manifestations} et le dossier Démarche Numérique {dossier_dn.numero} ")
#     return redirect(reverse("preinstruction_dossier", kwargs={"numero": dossier_dn.numero}))
