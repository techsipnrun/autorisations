from unittest.mock import patch
from django.test import SimpleTestCase, override_settings
from document_generation.services.files import output
from document_generation.services.rendering.pdf_preview import preview_root


class GenerationEnvironmentTests(SimpleTestCase):
    def test_each_environment_uses_its_own_share(self):
        for environment in ('dev', 'prod'):
            with self.subTest(environment=environment), override_settings(ENVIRONMENT=environment), patch.object(
                output, 'dotenv_values', side_effect=lambda path: {'NAS_ROOT': r'\\nas\prod' if path.name=='.env.prod' else r'\\nas\dev'}
            ):
                self.assertEqual(output.active_nas_root().rstrip('\\'), '\\\\nas\\'+environment)

    def test_missing_production_root_does_not_fall_back_to_dev(self):
        with override_settings(ENVIRONMENT='prod'), patch.object(output, 'dotenv_values', side_effect=lambda path: {} if path.name=='.env.prod' else {'NAS_ROOT': r'\\nas\dev'}):
            with self.assertRaises(output.DocumentOutputError):
                output.active_nas_root()

    def test_overlapping_roots_rejected_in_both_environments(self):
        for environment in ('dev', 'prod'):
            with self.subTest(environment=environment), override_settings(ENVIRONMENT=environment), patch.object(output, 'dotenv_values', return_value={'NAS_ROOT': r'\\nas\shared'}):
                with self.assertRaises(output.DocumentOutputError):
                    output.active_nas_root()

    @override_settings(ENVIRONMENT='prod')
    def test_pdf_temporary_storage_available_in_production(self):
        self.assertTrue(preview_root().is_absolute())
