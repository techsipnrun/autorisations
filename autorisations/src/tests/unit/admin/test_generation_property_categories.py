from datetime import datetime, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from document_generation.services.providers import ResolutionSource
from document_generation.services.catalogue_sources import (
    AVAILABLE_PROPERTIES, PROPERTY_LABELS, PROPERTY_DESCRIPTIONS,
    PROPERTY_CATEGORIES, grouped_property_choices,
)


class PropertyCategoryTests(SimpleTestCase):
    def test_service_raccourci_uses_assigned_team_and_handles_absences(self):
        resolve = AVAILABLE_PROPERTIES['dossier.service_raccourci']
        source = self.source()
        source.dossier.id_groupeinstructeur = None
        self.assertIsNone(resolve(source))
        source.dossier.id_groupeinstructeur = SimpleNamespace(id_equipe=None)
        self.assertIsNone(resolve(source))
        for value, expected in [('AD','AD'), (' PN ','PN'), (None,None), (' ',None)]:
            source.dossier.id_groupeinstructeur.id_equipe = SimpleNamespace(raccourci_nom=value)
            self.assertEqual(resolve(source), expected)

    def test_derniers_complements_exige_demande_et_depot(self):
        from document_generation.services.sources import providers
        source = self.source()
        source.historique_dates = []
        with patch.object(providers.DossierChamp, 'objects') as fields:
            self.assertIsNone(AVAILABLE_PROPERTIES['date.reception_derniers_complements'](source))
            source.historique_dates = [('Demande de compléments', datetime(2026, 1, 3, tzinfo=dt_timezone.utc))]
            self.assertIsNone(AVAILABLE_PROPERTIES['date.reception_derniers_complements'](source))
            fields.filter.assert_not_called()

    def test_derniers_complements_recherche_derniere_saisie_apres_demande_et_depot(self):
        from document_generation.services.sources import providers
        source = self.source()
        depot = datetime(2026, 1, 2, tzinfo=dt_timezone.utc)
        demande = datetime(2026, 1, 3, tzinfo=dt_timezone.utc)
        source.dossier.date_depot = depot
        source.historique_dates = [('Demande de compléments', demande),
            ('Demande de compléments', datetime(2026, 1, 10, tzinfo=dt_timezone.utc))]
        with patch.object(providers.DossierChamp, 'objects') as fields:
            query = fields.filter.return_value.exclude.return_value.order_by.return_value
            query.values_list.return_value.first.return_value = datetime(2026, 1, 5, tzinfo=dt_timezone.utc)
            self.assertEqual(AVAILABLE_PROPERTIES['date.reception_derniers_complements'](source), '05/01/2026')
            fields.filter.assert_called_once_with(id_dossier=source.dossier, date_saisie__gt=demande)
            fields.filter.return_value.exclude.return_value.order_by.assert_called_once_with('-date_saisie', '-pk')
            query.values_list.return_value.first.return_value = None
            self.assertIsNone(AVAILABLE_PROPERTIES['date.reception_derniers_complements'](source))

    def test_demande_complements_zero_une_ou_plusieurs(self):
        from document_generation.services.docx_renderer import format_word_value
        source=self.source()
        for actions, expected in [([],False),([('Passage en instruction',None)],False),
                                  ([('Demande de compléments',None)],True),
                                  ([('Demande de compléments',None),('Repassage en instruction',None),('Demande de compléments',None)],True)]:
            source.historique_dates=actions
            value=AVAILABLE_PROPERTIES['dossier.demande_complements'](source)
            self.assertIs(value,expected)
            self.assertEqual(format_word_value(value),'Oui' if expected else 'Non')

    def source(self):
        return ResolutionSource(SimpleNamespace(pk=1, date_debut_instruction=None, date_depot=None))

    def test_catalogue_complet_et_categories(self):
        self.assertEqual(set(AVAILABLE_PROPERTIES), set(PROPERTY_LABELS))
        self.assertEqual(set(AVAILABLE_PROPERTIES), set(PROPERTY_DESCRIPTIONS))
        self.assertEqual(set(AVAILABLE_PROPERTIES), set(PROPERTY_CATEGORIES))
        self.assertEqual([group for group, _ in grouped_property_choices()], ['Année', 'Date', 'Dossier', 'Démarche', 'Document', 'Pétitionnaire', 'Avis'])

    def test_annees_jusqua_cinq_et_pas_de_cache_global(self):
        source=self.source()
        source.annee_courante=2026
        for n in range(6):
            self.assertEqual(AVAILABLE_PROPERTIES[f'annee.n_plus_{n}'](source), 2026+n)
        self.assertNotIn('annee.n_plus_6', AVAILABLE_PROPERTIES)
        with patch('document_generation.services.providers.timezone.localdate') as today:
            today.return_value.year=2027
            self.assertEqual(AVAILABLE_PROPERTIES['annee.n_plus_0'](self.source()),2027)

    def test_dates_historique_et_absences(self):
        source=self.source()
        dates=[datetime(2026,1,day,12,tzinfo=dt_timezone.utc) for day in (2,3,4,5)]
        source.historique_dates=[('Passage en instruction',dates[0]),('Demande de compléments',dates[1]),('Passage en instruction',dates[2]),('Repassage en instruction',dates[3])]
        source.dossier.date_depot=dates[0]
        for code, expected in [('premier_passage_instruction','02/01/2026'),('dernier_passage_instruction','05/01/2026'),('instruction_apres_complements','05/01/2026'),('derniere_demande_complements','03/01/2026'),('reception_dossier','02/01/2026')]:
            self.assertEqual(AVAILABLE_PROPERTIES[f'date.{code}'](source),expected)
        source.historique_dates.append(('Demande de compléments',datetime(2026,2,1,tzinfo=dt_timezone.utc)))
        self.assertIsNone(AVAILABLE_PROPERTIES['date.instruction_apres_complements'](source))
        source.historique_dates=[]
        source.dossier.date_debut_instruction=dates[0]
        self.assertEqual(AVAILABLE_PROPERTIES['date.premier_passage_instruction'](source),'02/01/2026')
        self.assertIsNone(AVAILABLE_PROPERTIES['date.derniere_demande_complements'](source))

    def test_intermediaire_absent_et_identite(self):
        source=self.source()
        source.demandeur_intermediaire=None
        self.assertIsNone(AVAILABLE_PROPERTIES['demandeur_intermediaire.prenom_nom'](source))
        source.demandeur_intermediaire=SimpleNamespace(prenom=' Louis ',nom=' Calu ',raison_sociale=' ',organisation=' Association ')
        self.assertEqual(AVAILABLE_PROPERTIES['demandeur_intermediaire.prenom_nom'](source),'Louis CALU')
        self.assertEqual(AVAILABLE_PROPERTIES['demandeur_intermediaire.raison_sociale'](source),'Association')

    def test_preinstruction_retient_premier_passage_date_et_accepte_absence(self):
        from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES
        code = 'date.premier_passage_preinstruction'
        source = self.source()
        source.historique_dates = []
        self.assertIsNone(AVAILABLE_PROPERTIES[code](source))
        source.historique_dates = [
            ('Passage en pré-instruction', None),
            ('Passage en instruction', datetime(2026, 1, 1, tzinfo=dt_timezone.utc)),
            ('Passage en pré-instruction', datetime(2026, 2, 5, tzinfo=dt_timezone.utc)),
            ('Passage en pré-instruction', datetime(2026, 1, 2, tzinfo=dt_timezone.utc)),
        ]
        self.assertEqual(AVAILABLE_PROPERTIES[code](source), '02/01/2026')
        self.assertEqual(PROPERTY_CATEGORIES[code], 'Date')
        self.assertTrue(AGIDA_PROPERTIES[code].tag_compatible)
        self.assertTrue(PROPERTY_DESCRIPTIONS[code])
