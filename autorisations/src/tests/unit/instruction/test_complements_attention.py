from contextlib import ExitStack
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch
from django.test import SimpleTestCase
from instruction.views import instruction
from instruction import utils_instru
from instruction.utils import complements_attention


class ComplementsAttentionTests(SimpleTestCase):
    def test_grouped_badge_only_for_assigned_instructors_with_returns(self):
        with ExitStack() as stack:
            for model in (instruction.DossierInstructeur, instruction.DossierValideur,
                          instruction.DossierRelecteurQualite, instruction.DossierPublicationRAA,
                          instruction.DossierEnvoiActe, instruction.DossierIntermediaireSignature,
                          instruction.DossierRelecteur):
                manager = stack.enter_context(patch.object(model, 'objects'))
                # Même un relecteur avec une tâche ne reçoit pas cette pastille.
                manager.filter.return_value.values_list.return_value = [1, 2] if model is instruction.DossierInstructeur else [3]
            links = stack.enter_context(patch.object(instruction.DossierManifestationLiaison, 'objects'))
            links.filter.return_value.values_list.return_value = []
            stack.enter_context(patch.object(instruction, '_messages_non_lus_par_dossier', return_value={}))
            stack.enter_context(patch.object(complements_attention, 'dossiers_complements_a_traiter', return_value={2, 3}))
            dossiers = MagicMock()
            dossiers.values_list.return_value = [(pk, 'En attente de compléments', 'Test') for pk in (1, 2, 3)]
            self.assertEqual(instruction._actions_a_faire_ids(dossiers, NS(pk=7)), {2})

    def test_shared_badge_rule_does_not_assign_waiting_dossiers_to_other_roles(self):
        for assigned, returned, expected in ((True, False, set()), (True, True, {1}), (False, True, set())):
            with self.subTest(assigned=assigned, returned=returned), ExitStack() as stack:
                dossiers = [NS(pk=1, id=1, id_etape_dossier=NS(etape='En attente de compléments'))]
                manager = stack.enter_context(patch.object(utils_instru.DossierInstructeur, 'objects'))
                manager.filter.return_value.exists.return_value = assigned
                stack.enter_context(patch.object(complements_attention, 'dossiers_complements_a_traiter', return_value={1} if returned else set()))
                results = stack.enter_context(patch.object(utils_instru.Dossier, 'objects'))
                utils_instru.dossiers_action_a_faire(dossiers, NS(pk=7))
                results.filter.assert_called_once_with(id__in=expected)

    def test_query_compiles_with_latest_request_and_external_unread_messages(self):
        from django.db.models.query import QuerySet
        captured = []
        def capture(query):
            captured.append(str(query.query))
            query._result_cache = []
        with patch.object(QuerySet, '_fetch_all', capture):
            self.assertEqual(complements_attention.dossiers_complements_a_traiter([1]), set())
        sql = captured[0]
        self.assertIn('EXISTS', sql)
        self.assertIn('Demande de compléments', sql)
        self.assertIn('Formulaire modifié', sql)
        self.assertIn('date_saisie', sql)
        self.assertIn('reunion-parcnational.fr', sql)
