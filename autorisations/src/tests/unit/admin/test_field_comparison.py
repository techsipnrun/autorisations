from django.test import SimpleTestCase, override_settings
from document_generation.services.sources.field_comparison import compare, validate
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


@override_settings(TIME_ZONE='Indian/Reunion',USE_TZ=True)
class FieldComparisonTests(SimpleTestCase):
    def rule(self,op='eq',precision='day'):
        return {'condition':'compare','operateur':op,'precision':precision}

    def test_text_normalizes_both_answers(self):
        self.assertTrue(compare('Jean-Paul','JEAN PAUL',self.rule(),'TextChamp','DropDownListChamp'))
        self.assertFalse(compare('Oui','Non',self.rule(),'text','textarea'))
        self.assertTrue(compare('Oui','Non',self.rule('ne'),'text','text'))

    def test_numbers_are_numeric_not_lexical(self):
        self.assertTrue(compare('2','10',self.rule('lt'),'integer_number','decimal_number'))
        self.assertTrue(compare('2,50','2.5',self.rule('le'),'decimal','number'))
        self.assertTrue(compare('0','0',self.rule(),'number','number'))
        for value in ('NaN','Infinity','wrong'):
            with self.assertRaises(ValueError):compare(value,'2',self.rule(),'number','number')

    def test_date_precision_and_order(self):
        self.assertTrue(compare('2026-12-17T21:00:00Z','2026-12-18T07:00:00+04:00',self.rule(),'datetime','date'))
        self.assertTrue(compare('2026-12-17T08:00:00','2026-12-17T09:00:00',self.rule('lt','instant'),'datetime','datetime'))
        self.assertFalse(compare('2026-12-17','2026-12-18',self.rule('ge'),'date','date'))

    def test_missing_answer_remains_missing(self):
        for kind in ('date','text','number'):
            self.assertIsNone(compare(None,'anything',self.rule(),kind,kind))

    def test_french_form_dates_preserve_day_and_time(self):
        self.assertFalse(compare('18 juillet 2026 17:00','19 juillet 2026 19:00',self.rule(),'datetime','datetime'))
        self.assertTrue(compare('18 août 2026 17:00','18 août 2026 19:00',self.rule(),'datetime','datetime'))
        self.assertFalse(compare('18 août 2026 17:00','18 août 2026 19:00',self.rule('eq','instant'),'datetime','datetime'))

    def test_invalid_type_pairs_and_operations_rejected(self):
        for rule,first,second in [(self.rule(),'text','date'),(self.rule('gt'),'text','text'),
                                  (self.rule('evil'),'number','number'),(self.rule(),'geometry','geometry')]:
            with self.assertRaises(ValueError):validate(rule,first,second)

    def test_form_source_resolves_two_answers_into_boolean(self):
        from document_generation.services.sources.catalogue_sources import resolve_catalogue_source
        from autorisations.models.models_instruction import DossierChamp
        mapping=NS(id_demarche_id=14,id_champ_id=1,id_champ_secondaire_id=2,conversion_booleenne=self.rule(),
                   id_champ=NS(id_demarche_id=14,id_champ_type=NS(type='TextChamp')),
                   id_champ_secondaire=NS(id_demarche_id=14,id_champ_type=NS(type='DropDownListChamp')))
        balise=NS(code='form.identique',source='FORMULAIRE',mode='CONNUE',type='BOOLEAN',source_propriete='',sources_champs=Mock())
        balise.sources_champs.all.return_value=[mapping]
        source=NS(dossier=NS(id_demarche_id=14))
        for answers,expected in [(('Jean-Paul','JEAN PAUL'),True),(('Oui','Non'),False),(('Oui',None),None)]:
            with patch.object(DossierChamp.objects,'filter') as fields:
                fields.return_value.order_by.return_value.values_list.return_value.first.side_effect=answers
                self.assertIs(resolve_catalogue_source(balise,source),expected)
