from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from autorisations.models.models_generation import Balise
from document_generation.forms import DynamicDocumentForm
from document_generation.services.generation.default_values import validate_default


class DefaultValueTests(SimpleTestCase):
    def test_global_definition_defaults_are_isolated_by_template(self):
        from unittest.mock import patch
        from autorisations.models.models_generation import DocumentTemplate
        from document_generation.services.generation.preparation import DocumentPreparationService
        from document_generation.services.templates.analyzer import AnalysisReport
        definition=self.balise('SELECT','A')
        report=AnalysisReport(balises=[{'code':'test','statut':'A_RENSEIGNER'}],syntaxe_valide=True,analyse_complete=True)
        with patch('document_generation.services.generation.preparation.TemplateAnalyzer.analyze_with_source',return_value=(b'word',report)), patch(
            'document_generation.services.generation.preparation.Balise.objects.filter') as definitions, patch(
            'document_generation.services.generation.preparation.TemplateBalise.objects.filter') as links, patch(
            'document_generation.services.generation.preparation.DocumentContextBuilder.build',return_value={}):
            definitions.return_value.prefetch_related.return_value=[definition]
            for template_id,default in [(1,'B'),(2,None)]:
                links.return_value.values_list.side_effect=lambda *fields: [('test',default)] if fields[-1]=='valeur_defaut' else [('test',True)]
                result=DocumentPreparationService().prepare(object(),DocumentTemplate(id=template_id))
                self.assertEqual(result['balises'][0].valeur_defaut,default)
            self.assertEqual(definition.valeur_defaut,'A')

    def balise(self, kind, value):
        return Balise(id=1, code='test', libelle='Test', type=kind, source='MANUELLE',
                      mode='A_RENSEIGNER', valeur_defaut=value, choix=['A','B'])

    def test_all_supported_types_are_validated_and_prefilled(self):
        for kind, value in [('TEXT','Texte'),('TEXTAREA','Ligne 1\nLigne 2'),('INTEGER',0),
                            ('DECIMAL','2.50'),('DATE','2026-12-18'),('BOOLEAN',False),
                            ('LIST',['A','B']),('MULTISELECT',['B']),('SELECT','B')]:
            with self.subTest(kind=kind):
                balise=self.balise(kind,value)
                self.assertEqual(validate_default(balise),value)
                form=DynamicDocumentForm(balises=[balise])
                self.assertEqual(form['balise_1'].value(), 'false' if kind=='BOOLEAN' else value)

    def test_bound_empty_input_is_never_replaced(self):
        for kind,value in [('TEXT','Texte'),('LIST',['A']),('MULTISELECT',['B'])]:
            form=DynamicDocumentForm({'balise_1':''},balises=[self.balise(kind,value)])
            self.assertNotEqual(form['balise_1'].value(),value)

    def test_explicit_initial_and_lists_remain_independent(self):
        balise=self.balise('LIST',['A'])
        form=DynamicDocumentForm(balises=[balise]);form.initial['balise_1'].append('B')
        self.assertEqual(balise.valeur_defaut,['A'])
        form=DynamicDocumentForm(balises=[balise],initial={'balise_1':[]})
        self.assertEqual(form.initial['balise_1'],[])

    def test_invalid_defaults_rejected(self):
        for kind,value in [('BOOLEAN','false'),('INTEGER','abc'),('DATE','wrong'),
                            ('MULTISELECT',['Missing']),('LIST',[]),('LIST',[{}]),('TEXT',{})]:
            with self.subTest(kind=kind),self.assertRaises(ValidationError):
                validate_default(self.balise(kind,value))
        balise=self.balise('TEXT','Test');balise.source='AGIDA'
        with self.assertRaises(ValidationError):validate_default(balise)
