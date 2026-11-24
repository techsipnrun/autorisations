from datetime import datetime, timezone
from io import StringIO
from unittest.mock import patch
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from instruction.management.commands.importer_actions_prod import Command, index_unique, planifier


class ImportActionsTests(SimpleTestCase):
    def row(self, **changes):
        return {'id': 900, 'id_dossier__numero': 123, 'date': datetime(2026, 11, 19, tzinfo=timezone.utc),
                'id_action__action': 'Passage en instruction', 'id_instructeur__email': ' Agent@exemple.fr ',
                'description': 'Historique', **changes}

    def plan(self, rows, existing=()):
        return planifier(rows, {123: 7}, {'Passage en instruction': 8}, {'agent@exemple.fr': 9}, existing)

    def test_import_preserves_values_and_maps_ids(self):
        imports, duplicates, errors = self.plan([self.row()])
        self.assertEqual((duplicates, errors), (0, []))
        entry = imports[0]
        self.assertIsNone(entry.pk)
        self.assertEqual((entry.id_dossier_id, entry.id_action_id, entry.id_instructeur_id), (7, 8, 9))
        self.assertEqual(entry.date, self.row()['date'])
        self.assertEqual(entry.description, 'Historique')

    def test_repeated_actions_and_rerun(self):
        row = self.row()
        key = (7, row['date'], 8, 9, row['description'])
        imports, duplicates, errors = self.plan([row, self.row(id=901)], [key])
        self.assertEqual((len(imports), duplicates, errors), (1, 1, []))
        imports, duplicates, errors = self.plan([row, self.row(id=901)], [key, key])
        self.assertEqual((imports, duplicates, errors), ([], 2, []))

    def test_extra_dev_actions_are_preserved(self):
        row = self.row()
        key = (7, row['date'], 8, 9, row['description'])
        self.assertEqual(self.plan([row], [key, key]), ([], 1, []))

    def test_null_and_empty_descriptions_remain_distinct(self):
        row = self.row(description=None)
        imports, duplicates, errors = self.plan([row], [(7, row['date'], 8, 9, '')])
        self.assertEqual((len(imports), duplicates, errors), (1, 0, []))
        self.assertIsNone(imports[0].description)

    def test_missing_references_and_null_date_are_reported(self):
        imports, duplicates, errors = self.plan([self.row(**{'id_action__action': 'Inconnue',
            'id_instructeur__email': 'absent@exemple.fr', 'date': None})])
        self.assertEqual(imports, [])
        self.assertEqual(len(errors), 3)

    def test_ambiguous_mappings_are_rejected(self):
        with self.assertRaises(CommandError):
            index_unique([{'id': 1, 'email': 'AGENT@exemple.fr'}, {'id': 2, 'email': 'agent@exemple.fr'}],
                         lambda row: row['email'].casefold(), 'instructeur')

    @override_settings(ENVIRONMENT='prod')
    def test_refuses_prod_environment_before_connecting(self):
        with patch('instruction.management.commands.importer_actions_prod.connections') as connections:
            with self.assertRaises(CommandError):
                Command().verifier_bases()
            connections.__getitem__.assert_not_called()

    def test_simulation_does_not_insert(self):
        module = 'instruction.management.commands.importer_actions_prod.'
        with patch(module+'Command.verifier_bases'), patch(module+'Dossier') as dossiers, \
             patch(module+'DossierAction') as history, patch(module+'Action'), patch(module+'Instructeur'), \
             patch(module+'transaction.atomic'), patch(module+'connections'):
            dossiers.objects.using.return_value.exclude.return_value.values.return_value = []
            Command(stdout=StringIO()).handle(execute=False, dossiers=None, details=False)
            history.objects.using.return_value.bulk_create.assert_not_called()
