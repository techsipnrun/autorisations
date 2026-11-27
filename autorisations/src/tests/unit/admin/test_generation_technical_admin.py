from types import SimpleNamespace

from django.contrib import admin
from django.test import SimpleTestCase

from autorisations.models.models_generation import DocumentTag, DocumentTagSourceChamp, FicheSuiviSynchronisation, ManualActPreparation
import document_generation.admin  # noqa: F401 - inscription explicite en environnement de test


class GenerationTechnicalAdminTests(SimpleTestCase):
    def test_new_models_are_registered_and_read_only_even_for_superuser(self):
        request=SimpleNamespace(user=SimpleNamespace(is_superuser=True,has_perm=lambda *args:True))
        for model in (DocumentTag,DocumentTagSourceChamp,FicheSuiviSynchronisation,ManualActPreparation):
            with self.subTest(model=model.__name__):
                self.assertTrue(admin.site.is_registered(model))
                model_admin=admin.site._registry[model]
                self.assertTrue(model_admin.has_view_permission(request))
                self.assertFalse(model_admin.has_add_permission(request))
                self.assertFalse(model_admin.has_change_permission(request))
                self.assertFalse(model_admin.has_delete_permission(request))
                self.assertEqual(model_admin.get_readonly_fields(request),tuple(field.name for field in model._meta.fields))
                self.assertEqual(model_admin.get_actions(request),{})

    def test_search_and_list_fields_pass_django_admin_checks(self):
        for model in (DocumentTag,DocumentTagSourceChamp,FicheSuiviSynchronisation,ManualActPreparation):
            with self.subTest(model=model.__name__):
                self.assertEqual(admin.site._registry[model].check(),[])
