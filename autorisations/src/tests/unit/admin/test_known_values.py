from datetime import date
from django.http import QueryDict
from django.test import SimpleTestCase
from unittest.mock import patch
from autorisations.models.models_generation import Balise
from document_generation.services.known_values import refresh_known_submission
from document_generation.services.catalogue_sources import resolve_catalogue_source
from document_generation.forms import DynamicDocumentForm


class KnownValuesTests(SimpleTestCase):
    def setUp(self):
        self.b=Balise(id=1,code='date_instruction',type='DATE',mode='CONNUE',source='AGIDA',
                      source_propriete='date.premier_passage_instruction')

    def refresh(self, origin='auto', value='2026-01-01', current=date(2026,7,1)):
        data=QueryDict('',mutable=True)
        data.update({'known_values_version':'2','known_origin_1':origin,'known-balise_1':value,
                     'edit_known':'1','edit_known_agida':'1'})
        return refresh_known_submission([self.b],{'date_instruction':current},data)

    def test_automatic_value_follows_current_source(self):
        self.assertEqual(self.refresh()['known-balise_1'],'2026-07-01')
        self.assertEqual(self.refresh()['known_origin_1'],'auto')

    def test_manual_value_survives_new_default(self):
        data=self.refresh('manual')
        self.assertEqual(data['known-balise_1'],'2026-01-01')
        self.assertEqual(data['known_origin_1'],'manual')

    def test_empty_manual_value_uses_current_default(self):
        self.assertEqual(self.refresh('manual','')['known-balise_1'],'2026-07-01')

    def test_empty_manual_value_on_post_remains_subject_to_validation(self):
        data=QueryDict('known_values_version=2&known_origin_1=manual&known-balise_1=&edit_known=1&edit_known_agida=1')
        result=refresh_known_submission([self.b],{'date_instruction':date(2026,7,1)},data,on_arrival=False)
        self.assertEqual(result['known-balise_1'],'')
        self.assertEqual(result['known_origin_1'],'manual')

    def test_null_source_does_not_remove_manual_value(self):
        self.assertEqual(self.refresh('manual',current=None)['known-balise_1'],'2026-01-01')
        self.assertEqual(self.refresh('auto',current=None)['known-balise_1'],'')

    def test_old_missing_known_field_moves_to_known_editor(self):
        data=QueryDict('known_values_version=2&known_origin_1=manual&balise_1=2026-05-01')
        result=refresh_known_submission([self.b],{'date_instruction':date(2026,7,1)},data)
        self.assertEqual(result['known-balise_1'],'2026-05-01')
        self.assertEqual(result['edit_known_agida'],'1')

    def test_agida_date_is_typed_and_reset_uses_iso(self):
        with patch('document_generation.services.catalogue_sources.AVAILABLE_PROPERTIES',
                   {'date.premier_passage_instruction':lambda s:'01/07/2026'}):
            value=resolve_catalogue_source(self.b,object())
        self.assertEqual(value,date(2026,7,1))
        form=DynamicDocumentForm(balises=[self.b],prefix='known',initial={'balise_1':value})
        self.assertEqual(form.fields['balise_1'].widget.attrs['data-default-value'],'2026-07-01')
