import json
from datetime import date
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings
from autorisations.models.models_instruction import DossierChamp
from document_generation.services.sources.catalogue_sources import resolve_catalogue_source
from backoffice.views.balises import valider_sources


class FormSourcePriorityTests(SimpleTestCase):
    def test_duplicate_blocks_for_same_demarche_are_rejected(self):
        rows=[{'bloc':index,'id_demarche':14,'id_champ':index+1} for index in (0,1)]
        with self.assertRaisesMessage(ValidationError,'Une démarche ne peut avoir qu’un seul bloc'):
            valider_sources(json.dumps(rows),'FORMULAIRE','TEXT')

    def test_date_only_accepts_multiple_date_sources(self):
        rows=[{'id_demarche':14,'id_champ':pk,'conversion_booleenne':{'condition':'date_only'}} for pk in (42,43)]
        with patch('backoffice.views.balises.Champ.objects.filter') as fields:
            fields.return_value.in_bulk.return_value={pk:NS(id_demarche_id=14,id_champ_type_id=1,id_champ_type=NS(type='datetime'),nom='Date') for pk in (42,43)}
            self.assertEqual(valider_sources(json.dumps(rows),'FORMULAIRE','DATE'),[(14,42),(14,43)])

    @override_settings(TIME_ZONE='Indian/Reunion')
    def test_date_only_uses_application_timezone(self):
        from document_generation.services.sources.same_day import calendar_day
        self.assertEqual(calendar_day('2026-12-21T22:30:00Z'),date(2026,12,22))

    def test_date_only_with_priority_sources(self):
        mappings=[NS(id_demarche_id=14,id_champ_id=pk,priorite=pk,conversion_booleenne={'condition':'date_only'},
                     id_champ=NS(id_demarche_id=14,id_champ_type_id=1,id_champ_type=NS(type='datetime'))) for pk in (1,2)]
        balise=NS(code='form.date',source='FORMULAIRE',mode='CONNUE',type='DATE',source_propriete='',sources_champs=Mock())
        balise.sources_champs.all.return_value=mappings
        source=NS(dossier=NS(id_demarche_id=14))
        for answers,expected in [([None,'22/12/2026 14:30'],date(2026,12,22)),
                                 (['22 décembre 2026 14:30'],date(2026,12,22)),([None,' '],None)]:
            with self.subTest(answers=answers),patch.object(DossierChamp.objects,'filter') as fields:
                fields.return_value.order_by.return_value.values_list.return_value.first.side_effect=answers
                self.assertEqual(resolve_catalogue_source(balise,source),expected)

    def test_date_only_requires_date_type_and_date_source(self):
        from document_generation.services.sources.catalogue_sources import formulaire_type_error
        rule={'condition':'date_only'}
        self.assertEqual(formulaire_type_error('datetime','DATE',rule),'')
        self.assertTrue(formulaire_type_error('text','DATE',rule))
        self.assertTrue(formulaire_type_error('datetime','BOOLEAN',rule))

    def test_first_nonempty_answer_and_priority_order(self):
        mappings=[NS(id_demarche_id=14,id_champ_id=2,priorite=2,conversion_booleenne={}),
                  NS(id_demarche_id=14,id_champ_id=1,priorite=1,conversion_booleenne={})]
        for mapping in mappings:mapping.id_champ=NS(id_demarche_id=14,id_champ_type_id=1,id_champ_type=NS(type='text'))
        balise=NS(code='form.resultat',source='FORMULAIRE',mode='CONNUE',type='TEXT',source_propriete='',sources_champs=Mock())
        balise.sources_champs.all.return_value=mappings
        source=NS(dossier=NS(id_demarche_id=14))
        for answers,expected,calls in [(['Premier'],'Premier',1),(['  ','Second'],'Second',2),
                                       ([None,'Second'],'Second',2),(['Non'],'Non',1),(['0'],'0',1),([None,' '],None,2)]:
            with self.subTest(answers=answers),patch.object(DossierChamp.objects,'filter') as fields:
                fields.return_value.order_by.return_value.values_list.return_value.first.side_effect=answers
                self.assertEqual(resolve_catalogue_source(balise,source),expected)
                self.assertEqual(fields.call_count,calls)
                self.assertEqual(fields.call_args_list[0].kwargs['id_champ_id'],1)

    def test_server_accepts_ordered_direct_sources(self):
        rows=[{'id_demarche':14,'id_champ':42},{'id_demarche':14,'id_champ':43}]
        with patch('backoffice.views.balises.Champ.objects.filter') as fields:
            fields.return_value.in_bulk.return_value={pk:NS(id_demarche_id=14,id_champ_type_id=1,id_champ_type=NS(type='text'),nom='Champ') for pk in (42,43)}
            self.assertEqual(valider_sources(json.dumps(rows),'FORMULAIRE','TEXT'),[(14,42),(14,43)])

    def test_fallback_uses_its_own_conversion_and_keeps_false(self):
        mappings=[NS(id_demarche_id=14,id_champ_id=pk,priorite=pk,conversion_booleenne=rule,
                     id_champ=NS(id_demarche_id=14,id_champ_type_id=1,id_champ_type=NS(type='text')))
                  for pk,rule in [(1,{'condition':'contains','texte':'tente'}),(2,{'condition':'equals','texte':'bivouac'})]]
        balise=NS(code='form.resultat',source='FORMULAIRE',mode='CONNUE',type='BOOLEAN',source_propriete='',sources_champs=Mock())
        balise.sources_champs.all.return_value=mappings
        source=NS(dossier=NS(id_demarche_id=14))
        for answers,expected in [([None,'bivouac'],True),(['autre'],False),([None,'tente'],False)]:
            with self.subTest(answers=answers),patch.object(DossierChamp.objects,'filter') as fields:
                fields.return_value.order_by.return_value.values_list.return_value.first.side_effect=answers
                self.assertEqual(resolve_catalogue_source(balise,source),expected)
        rows=[{'id_demarche':14,'id_champ':m.id_champ_id,'conversion_booleenne':m.conversion_booleenne} for m in mappings]
        with patch('backoffice.views.balises.Champ.objects.filter') as fields:
            fields.return_value.in_bulk.return_value={m.id_champ_id:m.id_champ for m in mappings}
            self.assertEqual(valider_sources(json.dumps(rows),'FORMULAIRE','BOOLEAN'),[(14,1),(14,2)])
