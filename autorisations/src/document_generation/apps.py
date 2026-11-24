from django.apps import AppConfig


class DocumentGenerationConfig(AppConfig):
    default_auto_field = "django.db.models.AutoField"
    name = "document_generation"
    verbose_name = "Génération de documents"

    def ready(self):
        from . import tracking_events  # noqa: F401
