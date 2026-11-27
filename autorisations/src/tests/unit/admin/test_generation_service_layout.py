from importlib import import_module
from pathlib import Path
import re

from django.test import SimpleTestCase
from document_generation import services


class GenerationServiceLayoutTests(SimpleTestCase):
    def test_all_legacy_imports_are_the_same_module_as_new_paths(self):
        root=Path(services.__file__).parent
        shims=list((root/'_compat').glob('*.py'))
        self.assertEqual(len(shims),40)
        for shim in shims:
            with self.subTest(module=shim.stem):
                target=re.search(r'import_module\("([^"]+)"\)',shim.read_text(encoding='utf-8'))[1]
                old=import_module(f'document_generation.services.{shim.stem}')
                new=import_module(target)
                self.assertIs(old,new)
                # Les modules contenant des caches, classes et loggers ne sont
                # pas instancies une seconde fois via les anciens imports.
                self.assertIs(old.__dict__,new.__dict__)

    def test_services_root_only_contains_package_entrypoint(self):
        self.assertEqual([p.name for p in Path(services.__file__).parent.glob('*.py')],['__init__.py'])
