from django.urls import path
from . import views, history_views, number_views, tracking_views, export_views

app_name = "document_generation"
urlpatterns = [
    path('dossier/<int:num_dossier>/fiche-suivi/export-pdf/', export_views.export_pdf, name='export_tracking_pdf'),
    path('dossier/<int:num_dossier>/fiche-suivi/signer/', tracking_views.sign_tracking, name='sign_tracking'),
    path('dossier/<int:num_dossier>/fiche-suivi/edition/', tracking_views.edit_controls, name='edit_tracking_controls'),
    path('dossier/<int:num_dossier>/fiche-suivi/recreer/', tracking_views.recreate_docx, name='recreate_tracking_docx'),
    path('dossier/<int:num_dossier>/fiche-suivi/actualisation/', tracking_views.check_refresh, name='check_tracking_refresh'),
    path('dossier/<int:num_dossier>/fiche-suivi/remplacer/', tracking_views.replace_pdf, name='replace_tracking_pdf'),
    path('dossier/<int:num_dossier>/historique/actes/verifier/', history_views.act_status, name='act_history_status'),
    path('dossier/<int:num_dossier>/template/<int:template_id>/numeros/', number_views.choices, name='number_choices'),
    path('dossier/<int:num_dossier>/template/<int:template_id>/numero/', number_views.select, name='number_select'),
    path('dossier/<int:num_dossier>/historique/verifier/', history_views.status, name='history_status'),
    path('dossier/<int:num_dossier>/generation/<int:generation_id>/fichiers/', history_views.choices, name='history_choices'),
    path('dossier/<int:num_dossier>/generation/<int:generation_id>/supprimer/', history_views.remove, name='history_remove'),
    path('dossier/<int:num_dossier>/generation/<int:generation_id>/associer/', history_views.relink, name='history_relink'),
    path('dossier/<int:num_dossier>/generation/<int:generation_id>/telecharger/', views.download_generated, name='download_generated'),
    path("dossier/<int:num_dossier>/", views.dossier_generation, name="dossier_generation"),
    path("preview/<int:num_dossier>/<int:template_id>/", views.preview_pdf, name="preview_pdf"),
    path("dossier/<int:num_dossier>/template/<int:template_id>/", views.generer_document, name="generer_document"),
]
