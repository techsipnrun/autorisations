import json
from types import SimpleNamespace as NS
from unittest.mock import patch
from django.test import SimpleTestCase
from django.core.exceptions import ValidationError
from shapely.geometry import box, mapping
from backoffice.views.tags import correspondances_valides
from document_generation.services.sources.form_sectors import intersected_sectors, resolve_sectors
from document_generation.services.sources.form_sources import validate_mapping


def config():
    return {'origine':'FORMULAIRE','traitement':'secteurs_intersectes',
        'correspondances':[{'demarche_id':9,'debut_id':[10],'fin_id':[]}]}


def layer():
    return {'type':'FeatureCollection','features':[
        {'type':'Feature','properties':{'secteur':name},'geometry':mapping(box(x,0,x+1,1))}
        for name,x in [('est',6),('nord',0),('ouest',4),('sud',2)]]}


class TagFormSectorsTests(SimpleTestCase):
    def test_multiple_sectors_stable_order_duplicates_and_boundaries(self):
        data=layer();data['features'].append(data['features'][1])
        with patch('document_generation.services.sources.form_sectors.load_geojson',return_value=data):
            self.assertEqual(intersected_sectors(mapping(box(.5,.2,2.5,.8))),'Secteur nord, Secteur sud')
            self.assertEqual(intersected_sectors({'type':'Feature','geometry':mapping(box(1,0,1.5,1))}),'Secteur nord')
            self.assertIsNone(intersected_sectors(mapping(box(20,20,21,21))))
            self.assertEqual(intersected_sectors(json.dumps({'type':'FeatureCollection','features':[{'type':'Feature','geometry':mapping(box(.2,.2,.8,.8))}]})),'Secteur nord')

    def test_invalid_empty_or_calculation_failure_returns_empty(self):
        for value in (None,'',{},'{broken',{'type':'FeatureCollection','features':[]}):
            with self.subTest(value=value),patch('document_generation.services.sources.form_sectors.logger'):
                self.assertIsNone(intersected_sectors(value))
        for data in ({}, {'features':layer()['features'][:1]}):
            with patch('document_generation.services.sources.form_sectors.load_geojson',return_value=data),patch('document_generation.services.sources.form_sectors.logger'):
                self.assertIsNone(intersected_sectors(mapping(box(0,0,1,1))))

    def test_reads_only_latest_geojson_of_selected_field_and_demarche(self):
        dossier=NS(id_demarche_id=9)
        with patch('document_generation.services.sources.form_sectors.DossierChamp.objects') as manager,patch('document_generation.services.sources.form_sectors.intersected_sectors',return_value='Secteur nord') as calculation:
            manager.filter.return_value.order_by.return_value.values_list.return_value=[(10,{'type':'Point','coordinates':[55,-21]})]
            self.assertEqual(resolve_sectors(dossier,config()),'Secteur nord')
            manager.filter.assert_called_once_with(id_dossier=dossier,id_champ_id__in=[10])
            manager.filter.return_value.order_by.return_value.values_list.assert_called_once_with('id_champ_id','geometrie')
            calculation.assert_called_once()
            manager.filter.reset_mock()
            self.assertIsNone(resolve_sectors(NS(id_demarche_id=8),config()))
            manager.filter.assert_not_called()

    def test_only_map_fields_from_matching_demarche(self):
        validate_mapping(config())
        data=config();data['correspondances'][0]['debut_id']=[10,11]
        validate_mapping(data)
        for kind in ('carte','text','address'):
            with self.subTest(kind=kind),patch('backoffice.views.tags.Champ.objects') as manager:
                manager.select_related.return_value.in_bulk.return_value={10:NS(id_demarche_id=9,id_champ_type=NS(type=kind))}
                if kind=='carte':correspondances_valides(json.dumps(config()['correspondances']),'secteurs_intersectes')
                else:
                    with self.assertRaises(ValidationError):correspondances_valides(json.dumps(config()['correspondances']),'secteurs_intersectes')

    def test_real_sector_layer_is_supported(self):
        from instruction.utils.files_utils import load_geojson
        data=load_geojson('instruction/static/instruction/carto/perimetre_secteur.geojson')
        from shapely.geometry import shape
        for feature in data['features']:
            point=shape(feature['geometry']).representative_point()
            self.assertIn('Secteur '+feature['properties']['secteur'],intersected_sectors(mapping(point)))

    def test_multiple_maps_union_without_duplicates_and_latest_empty_is_preserved(self):
        data=config();data['correspondances'][0]['debut_id']=[10,11,12,13]
        with patch('document_generation.services.sources.form_sectors.DossierChamp.objects') as manager,patch('document_generation.services.sources.form_sectors.intersected_sectors',side_effect=lambda geo: {1:'Secteur sud',2:'Secteur nord, Secteur sud'}.get(geo)):
            manager.filter.return_value.order_by.return_value.values_list.return_value=[(10,1),(11,2),(12,None),(12,1)]
            self.assertEqual(resolve_sectors(NS(id_demarche_id=9),data),'Secteur sud, Secteur nord')
