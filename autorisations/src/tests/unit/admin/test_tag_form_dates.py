from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings

from document_generation.services.sources.form_dates import format_period, resolve_period, validate_mapping
from document_generation.services.tracking.configuration import resolve_values, source_type, template_snapshot
from backoffice.views.tags import correspondances_valides


def config():
    return {'origine':'FORMULAIRE','traitement':'date_periode',
        'correspondances':[{'demarche_id':9,'debut_id':10,'fin_id':11}]}


@override_settings(TIME_ZONE='Indian/Reunion')
class TagFormDatesTests(SimpleTestCase):
    def test_dates_normalize_and_collapse_same_day(self):
        for start,end,expected in [
            (None,None,None),(' ',None,None),('2026-06-12',None,'12/06/26'),
            (None,'2026-06-14','14/06/26'),('12/06/2026','14/06/2026','12/06/26 - 14/06/26'),
            ('2026-06-12T05:00','2026-06-12T22:00','12/06/26'),
            ('12 juin 2026 07:00','12 juin 2026 09:00','12/06/26'),
            ('12/06/2026 23:30',None,'12/06/26'),
            ('2026-06-12T22:00:00Z',None,'13/06/26'),
            ('2026-06-12T23:00:00+04:00',None,'12/06/26'),
        ]:
            with self.subTest(start=start,end=end):
                self.assertEqual(format_period(start,end),expected)

    def test_invalid_or_reversed_dates_raise_instead_of_empty_or_reordering(self):
        for start,end in [('not a date',None),('2026-02-30',None),('2026-06-15','2026-06-12')]:
            with self.subTest(start=start,end=end),self.assertRaises(ValueError):
                format_period(start,end)

    def test_no_mapping_returns_empty_without_reading_another_demarche(self):
        with patch('document_generation.services.sources.form_dates.DossierChamp.objects') as manager:
            self.assertIsNone(resolve_period(NS(id_demarche_id=8),config()))
            self.assertEqual(manager.mock_calls,[])

    def test_last_response_per_field_wins_even_when_manually_cleared(self):
        dossier=NS(pk=1,id_demarche_id=9)
        with patch('document_generation.services.sources.form_dates.DossierChamp.objects') as manager:
            manager.filter.return_value.order_by.return_value.values_list.return_value=[
                (10,None),(10,'2026-06-01'),(11,'2026-06-14')]
            self.assertEqual(resolve_period(dossier,config()),'14/06/26')
            manager.filter.assert_called_once_with(id_dossier=dossier,id_champ_id__in=[10,11])

    def test_schema_rejects_unknown_processing_duplicate_demarche_and_same_fields(self):
        for change in ('traitement','duplicate','identifier'):
            data=config()
            if change=='traitement':data['traitement']='python'
            if change=='duplicate':data['correspondances']*=2
            if change=='same_field':data['correspondances'][0]['fin_id']=10
            if change=='identifier':data['correspondances'][0]['debut_id']=True
            with self.subTest(change=change),self.assertRaises(ValidationError):validate_mapping(data)

    def test_server_rejects_wrong_demarche_or_non_date_fields(self):
        import json
        for demarche,kind in [(8,'date'),(9,'text')]:
            with self.subTest(demarche=demarche,kind=kind),patch('backoffice.views.tags.Champ.objects') as manager:
                manager.select_related.return_value.in_bulk.return_value={10:NS(id_demarche_id=demarche,id_champ_type=NS(type=kind))}
                mappings=[{'demarche_id':9,'debut_id':10,'fin_id':None}]
                with self.assertRaises(ValidationError):correspondances_valides(json.dumps(mappings))

    def test_server_accepts_date_and_datetime_pair(self):
        import json
        with patch('backoffice.views.tags.Champ.objects') as manager:
            manager.select_related.return_value.in_bulk.return_value={
                10:NS(id_demarche_id=9,id_champ_type=NS(type='date')),
                11:NS(id_demarche_id=9,id_champ_type=NS(type='datetime'))}
            self.assertEqual(correspondances_valides(json.dumps(config()['correspondances'])),config()['correspondances'])

    def test_period_is_text_and_errors_are_not_injected_as_empty(self):
        data=config()
        self.assertEqual(source_type(data),'TEXT')
        with patch('document_generation.services.sources.form_dates.resolve_period',side_effect=ValueError('Invalid date')):
            values,errors=resolve_values(NS(pk=1),{'form.dates_du_projet':data})
        self.assertEqual(values,{})
        self.assertIn('form.dates_du_projet',errors)

    def test_snapshot_keeps_mapping_even_if_catalogue_changes(self):
        data=config()
        template=NS(pk=1,nom='Test',chemin_relatif='test.docx',sources_suivi={'form.dates_du_projet':data},
            destination_relative='Work/',nom_fichier='test.docx',rapport_validation={})
        frozen=template_snapshot(template,b'template')
        data['correspondances'][0]['debut_id']=99
        self.assertEqual(frozen['sources']['form.dates_du_projet']['correspondances'][0]['debut_id'],10)

    def test_word_requires_text_control_for_a_period(self):
        from tests.unit.admin.test_tracking_sdt import control,package
        from document_generation.services.tracking.analysis import analyze_tracking
        template=NS(sources_suivi={'form.dates_du_projet':config()})
        report=analyze_tracking(template,package(control(1,'form.dates_du_projet')))
        self.assertEqual(report.erreurs,[])
        self.assertEqual(report.balises[0]['origine'],'FORMULAIRE')
        date_control=control(1,'form.dates_du_projet',extra='<w:date><w:dateFormat w:val="dd/MM/yyyy"/></w:date>')
        report=analyze_tracking(template,package(date_control))
        self.assertTrue(any('contrôle Word Texte' in error for error in report.erreurs))

    def test_catalogue_serializes_form_configuration_without_evaluating_it(self):
        from document_generation.services.tracking.tag_sources import tag_source
        tag=NS(source='FORMULAIRE',traitement='date_periode',sources_champs=NS(all=lambda:[
            NS(id_demarche_id=9,id_champ_id=10,role='debut'), NS(id_demarche_id=9,id_champ_id=11,role='fin')]))
        self.assertEqual(tag_source(tag),config())

    def test_multiple_dates_use_earliest_start_and_latest_end(self):
        data=config();data['correspondances'][0].update(debut_id=[10,12,13],fin_id=[11,14])
        validate_mapping(data)
        with patch('document_generation.services.sources.form_dates.DossierChamp.objects') as manager:
            manager.filter.return_value.order_by.return_value.values_list.return_value=[
                (10,'2026-06-12'),(12,'2026-06-10'),(13,None),(13,'2026-01-01'),
                (11,'2026-06-15'),(14,'2026-06-19')]
            self.assertEqual(resolve_period(NS(id_demarche_id=9),data),'10/06/26 - 19/06/26')
            manager.filter.return_value.order_by.return_value.values_list.return_value=[
                (10,'2026-06-12'),(12,'2026-06-12'),(11,'2026-06-12'),(14,None)]
            self.assertEqual(resolve_period(NS(id_demarche_id=9),data),'12/06/26')
            manager.filter.return_value.order_by.return_value.values_list.return_value=[(10,None),(14,'')]
            self.assertIsNone(resolve_period(NS(id_demarche_id=9),data))

    def test_multiple_mapping_rejects_empty_start_duplicate_and_invalid_ids(self):
        for ids in ([],[10,10],[True],[0],['10']):
            data=config();data['correspondances'][0]['debut_id']=ids
            with self.subTest(ids=ids),self.assertRaises(ValidationError):validate_mapping(data)

    def test_form_tag_model_does_not_accept_agida_property_or_arbitrary_processing(self):
        from autorisations.models.models_generation import DocumentTag
        tag=DocumentTag(code='form.dates_du_projet',libelle='Dates',source='FORMULAIRE',traitement='date_periode',source_propriete=None)
        tag.clean()
        tag.traitement='python'
        with self.assertRaises(ValidationError):tag.clean()
        tag.traitement='date_periode';tag.source_propriete='dossier.numero'
        with self.assertRaises(ValidationError):tag.clean()
