from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import patch

from django.test import SimpleTestCase

from document_generation.services import providers as p
from document_generation.services.catalogue_sources import AGIDA_PROPERTIES


class ExtraAgidaTests(SimpleTestCase):
    def test_dossier_team_follows_current_group_and_allows_no_team(self):
        group = NS(id_equipe=NS(nom='SPPN'))
        source = NS(dossier=NS(id_groupeinstructeur=group))
        self.assertEqual(AGIDA_PROPERTIES['dossier.equipe'].resolve(source), 'SPPN')
        group.id_equipe = None
        self.assertIsNone(AGIDA_PROPERTIES['dossier.equipe'].resolve(source))
        source.dossier.id_groupeinstructeur = NS(id_equipe=NS(nom='SI'))
        self.assertEqual(AGIDA_PROPERTIES['dossier.equipe'].resolve(source), 'SI')

    def test_windows_path_uses_environment_root(self):
        source = NS(dossier=NS(emplacement='Aretes/2026/123/'))
        with patch.dict(p.os.environ, {'NAS_ROOT': '//x-wing/autodev_data/'}):
            self.assertEqual(p.dossier_emplacement(source), '\\\\x-wing\\autodev_data\\Aretes\\2026\\123\\')
        source.dossier.emplacement = ''
        self.assertIsNone(p.dossier_emplacement(source))

    def test_identities_and_duplicate_assignments(self):
        agent = NS(prenom=' Jean ', nom=' Dupont ')
        rows = [NS(id_instructeur_id=2, id_instructeur=NS(id_agent_autorisations=agent))] * 2
        rows.append(NS(id_instructeur_id=3, id_instructeur=NS(id_agent_autorisations=None)))
        with patch.object(p.DossierInstructeur.objects, 'filter') as query:
            query.return_value.select_related.return_value.order_by.return_value = rows
            self.assertEqual(p.noms_instructeurs(NS(dossier=object())), 'Jean DUPONT')

    def test_cs_ignores_unusable_answer_and_uses_latest_response(self):
        def avis(pk, day, answer):
            return NS(pk=pk, date_reponse_avis=datetime(2026, 1, day, tzinfo=timezone.utc),
                      date_transmission_cs=None, date_demande_avis=None, reponse=answer,
                      get_reponse_display=lambda: dict(p.Avis.Reponse.choices).get(answer))
        source = NS(avis_cs_envoyes=[avis(1, 2, 'favorable'), avis(2, 4, None), avis(3, 3, 'defavorable')])
        self.assertEqual(p.reponse_cs(source), dict(p.Avis.Reponse.choices)['defavorable'])
        self.assertTrue(AGIDA_PROPERTIES['avis.cs'].resolve(source))
        source.avis_cs_envoyes = []
        self.assertIsNone(p.reponse_cs(source))
        self.assertIsNone(p.dernier_envoi_cs(source))
        self.assertFalse(AGIDA_PROPERTIES['avis.cs'].resolve(source))

    def test_cs_query_includes_shared_dossiers_and_excludes_drafts(self):
        source = p.ResolutionSource(NS(pk=1))
        with patch.object(p.Avis.objects, 'filter') as query, patch(
                'instruction.utils.avis_utils.avis_est_conseil_scientifique', side_effect=[True, False]):
            query.return_value.select_related.return_value.distinct.return_value = ['cs', 'other']
            self.assertEqual(source.avis_cs_envoyes, ['cs'])
            self.assertEqual(query.call_args.kwargs, {'statut': 'Envoyé'})
            self.assertEqual(len(query.call_args.args[0].children), 2)

    def test_last_cs_date_falls_back_per_notice(self):
        first = datetime(2026, 1, 1, tzinfo=timezone.utc)
        last = datetime(2026, 2, 1, tzinfo=timezone.utc)
        source = NS(avis_cs_envoyes=[NS(date_transmission_cs=first, date_demande_avis=last),
                                   NS(date_transmission_cs=None, date_demande_avis=last)])
        self.assertEqual(p.dernier_envoi_cs(source), last)

    def test_validation_selects_last_successful_action(self):
        with patch.object(p.DossierAction.objects, 'filter') as query:
            query.return_value.exclude.return_value.order_by.return_value.values_list.return_value.first.return_value = None
            self.assertIsNone(p.derniere_validation(NS(dossier=1)))
            self.assertEqual(query.call_args.kwargs['id_action__action__in'],
                             ["Validé avant demande d'avis", 'Validé avant signature'])
