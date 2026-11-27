import json
from types import SimpleNamespace as NS
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from backoffice.views.tags import correspondances_valides
from document_generation.services.sources.form_location import FIELD_TYPES, resolve_location
from document_generation.services.sources.form_sources import validate_mapping
from document_generation.services.tracking.configuration import resolve_values


def config():
    return {'origine':'FORMULAIRE','traitement':'localisation',
            'correspondances':[{'demarche_id':9,'debut_id':[10],'fin_id':[]}]}


class TagFormLocationTests(SimpleTestCase):
    def test_one_field_only_and_no_end(self):
        validate_mapping(config())
        for start,end in (([],[]),([10,11],[]),([10],[11])):
            data=config();data['correspondances'][0].update(debut_id=start,fin_id=end)
            with self.subTest(start=start,end=end),self.assertRaises(ValidationError):validate_mapping(data)

    def test_only_allowed_field_types_and_matching_demarche(self):
        for kind in (*FIELD_TYPES,'carte','date','text'):
            with self.subTest(kind=kind),patch('backoffice.views.tags.Champ.objects') as manager:
                manager.select_related.return_value.in_bulk.return_value={10:NS(id_demarche_id=9,id_champ_type=NS(type=kind))}
                if kind in FIELD_TYPES:
                    self.assertEqual(correspondances_valides(json.dumps(config()['correspondances']),'localisation'),config()['correspondances'])
                else:
                    with self.assertRaises(ValidationError):correspondances_valides(json.dumps(config()['correspondances']),'localisation')
        with patch('backoffice.views.tags.Champ.objects') as manager:
            manager.select_related.return_value.in_bulk.return_value={10:NS(id_demarche_id=8,id_champ_type=NS(type='address'))}
            with self.assertRaises(ValidationError):correspondances_valides(json.dumps(config()['correspondances']),'localisation')

    def test_latest_response_is_returned_verbatim_or_empty(self):
        dossier=NS(id_demarche_id=9)
        with patch('document_generation.services.sources.form_location.DossierChamp.objects') as manager:
            query=manager.filter.return_value.order_by.return_value.values_list.return_value
            for value in ('  Saint-Denis\nRue du projet  ',None,'','   '):
                query.first.return_value=value
                self.assertEqual(resolve_location(dossier,config()),value if value and value.strip() else None)
            manager.filter.assert_called_with(id_dossier=dossier,id_champ_id=10)
            manager.filter.reset_mock()
            self.assertIsNone(resolve_location(NS(id_demarche_id=8),config()))
            manager.filter.assert_not_called()

    def test_tracking_uses_the_same_source(self):
        with patch('document_generation.services.sources.form_location.resolve_location',return_value='Saint-Paul'):
            self.assertEqual(resolve_values(NS(pk=1),{'form.localisation':config()}),({'form.localisation':'Saint-Paul'},{}))
