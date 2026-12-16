"""Routes historiques du Back Office, sans namespace supplémentaire."""
from django.urls import path

from backoffice.views import accueil, actions, avis, cartographie, demarches, nom_dossier, services, types_actes
from backoffice.views import documents
from backoffice.views import balises
from backoffice.views import tags
from backoffice.views import utilisateurs


urlpatterns = [
    path('back-office/utilisateurs/', utilisateurs.catalogue, name='back_office_utilisateurs'),
    path('back-office/utilisateurs/<int:utilisateur_id>/signature/', utilisateurs.enregistrer, name='back_office_utilisateur_signature'),
    path('back-office/utilisateurs/<int:utilisateur_id>/signature/image/', utilisateurs.image, name='back_office_utilisateur_signature_image'),
    path('back-office/documents/tags/', tags.catalogue, name='back_office_tags'),
    path('back-office/documents/tags/champs/<int:demarche_id>/', tags.champs_dates, name='back_office_tag_champs'),
    path('back-office/documents/tags/creer/', tags.enregistrer, name='back_office_tag_creer'),
    path('back-office/documents/tags/<int:tag_id>/enregistrer/', tags.enregistrer, name='back_office_tag_enregistrer'),
    path('back-office/documents/tags/<int:tag_id>/obligation/', tags.obligation, name='back_office_tag_obligation'),
    path('back-office/documents/tags/<int:tag_id>/supprimer/', tags.supprimer, name='back_office_tag_supprimer'),
    path('back-office/types-actes/rapport-ca/nommage/', types_actes.enregistrer_nommage_rapport_ca, name='back_office_nommage_rapport_ca'),
    path("back-office/documents/balises/", balises.catalogue, name="back_office_balises"),
    path("back-office/documents/balises/creer/", balises.enregistrer, name="back_office_balise_creer"),
    path("back-office/documents/balises/<int:balise_id>/enregistrer/", balises.enregistrer, name="back_office_balise_enregistrer"),
    path("back-office/documents/balises/<int:balise_id>/supprimer/", balises.supprimer, name="back_office_balise_supprimer"),
    path("back-office/documents/balises/champs/<int:demarche_id>/", balises.champs, name="back_office_balise_champs"),
    path("back-office/documents/templates/verifier/", documents.verifier_tous, name="back_office_templates_verifier"),
    path("back-office/documents/templates/options/", documents.options_edition, name="back_office_template_options"),
    path("back-office/documents/templates/creer/", documents.enregistrer, name="back_office_template_creer"),
    path("back-office/documents/templates/<int:template_id>/enregistrer/", documents.enregistrer, name="back_office_template_enregistrer"),
    path("back-office/documents/templates/<int:template_id>/supprimer/", documents.supprimer, name="back_office_template_supprimer"),
    path("back-office/documents/templates/<int:template_id>/reservations/<uuid:reservation_id>/supprimer/", documents.supprimer_reservation, name="back_office_reservation_supprimer"),
    path("back-office/documents/templates/", documents.catalogue, name="back_office_templates"),
    path("back-office/documents/templates/<int:template_id>/verifier/", documents.verifier, name="back_office_template_verifier"),
    path("back-office/documents/templates/<int:template_id>/obligation/", documents.enregistrer_obligation, name="back_office_template_obligation"),
    path("back-office/documents/templates/<int:template_id>/telecharger/", documents.telecharger, name="back_office_template_telecharger"),
    path("back-office/", accueil.back_office, name="back_office"),
    path("back-office/actions/", actions.catalogue, name="back_office_actions"),
    path("back-office/actions/priorites/", actions.enregistrer_priorites, name="back_office_actions_priorites"),
    path("back-office/actions/configuration/", actions.enregistrer_configuration, name="back_office_actions_configuration"),
    path("back-office/actions/tester/", actions.tester, name="back_office_actions_tester"),
    path("back-office/actions/dossiers/", actions.rechercher_dossiers, name="back_office_actions_dossiers"),
    path("back-office/avis/formulaires/<slug:contexte>/", avis.configurer_formulaire, name="back_office_avis_formulaire"),
    path("back-office/avis/thematiques/", avis.configurer_thematiques, name="back_office_avis_thematiques"),
    path("back-office/cartographie/", cartographie.catalogue, name="back_office_cartographie"),
    path("back-office/cartographie/convertir/", cartographie.convertir_source, name="back_office_cartographie_convertir"),
    path("back-office/cartographie/source/", cartographie.enregistrer_source, name="back_office_cartographie_ajouter_source"),
    path("back-office/cartographie/source/<int:source_id>/", cartographie.enregistrer_source, name="back_office_cartographie_source"),
    path("back-office/cartographie/source/<int:source_id>/supprimer/", cartographie.supprimer_source, name="back_office_cartographie_supprimer_source"),
    path("back-office/cartographie/carte/<slug:code>/", cartographie.enregistrer_configuration, name="back_office_cartographie_carte"),
    path("back-office/types-actes/<int:type_id>/", types_actes.enregistrer_type_acte, name="back_office_enregistrer_type_acte"),
    path("back-office/types-actes/<int:type_id>/ordre/", types_actes.deplacer_type_acte, name="back_office_deplacer_type_acte"),
    path("back-office/demarche/<int:demarche_id>/noms/", nom_dossier.enregistrer_regles_nom_dossier, name="back_office_enregistrer_noms"),
    path("back-office/demarche/<int:demarche_id>/noms/apercu/", nom_dossier.previsualiser_nom_dossier, name="back_office_apercu_nom"),
    path("back-office/demarche/<int:demarche_id>/noms/recalculer/", nom_dossier.recalculer_noms_dossiers, name="back_office_recalculer_noms"),
    path("back-office/demarche/<int:demarche_id>/noms/numeros/", nom_dossier.autocomplete_numeros_dossiers, name="back_office_autocomplete_numeros_noms"),
    path("back-office/demarche/<int:demarche_id>/date-activite/", demarches.back_office_enregistrer_date_activite, name="back_office_enregistrer_date_activite"),
    path("back-office/demarche/<int:demarche_id>/personnalisation-tableau/", demarches.back_office_enregistrer_personnalisation_tableau, name="back_office_enregistrer_personnalisation_tableau"),
    path("back-office/services-status/", services.back_office_services_status, name="back_office_services_status"),
]
