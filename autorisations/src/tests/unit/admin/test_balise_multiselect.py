from types import SimpleNamespace as NS
from io import BytesIO
from unittest.mock import patch
from django.test import SimpleTestCase
from django.http import QueryDict
from autorisations.models.models_generation import Balise
from document_generation.forms import DynamicDocumentForm, BaliseConfigurationForm
from document_generation.services.generation.validation import GenerationContextValidator
from document_generation.services.rendering.docx_renderer import DocxRenderer
from docx import Document


def balise(required=False):
    return NS(pk=1,code='transports',libelle='Transports',type='MULTISELECT',source='MANUELLE',
        mode='A_RENSEIGNER',source_propriete='',required=required,help_text='',actif=True,choix=['Drone','Hélicoptère','ULM'])


class BaliseMultiselectTests(SimpleTestCase):
    def test_other_single_choice_requires_text_and_renders_actual_value(self):
        b=balise(required=True);b.type='SELECT';b.autoriser_autre=True
        data={'balise_1':'__agida_other__','balise_1_other':'  Parapente  '}
        form=DynamicDocumentForm(data,balises=[b])
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.to_manual_values(),{'transports':'Parapente'})
        result=GenerationContextValidator().validate([b],{},form.to_manual_values())
        self.assertEqual(result['errors'],[])
        self.assertEqual(result['resolved']['transports'],'Parapente')
        self.assertIn('Parapente',str(form['balise_1']))
        for text in ('','  ','x'*201):
            self.assertFalse(DynamicDocumentForm({**data,'balise_1_other':text},balises=[b]).is_valid())
        self.assertFalse(DynamicDocumentForm({'balise_1':'Intrus'},balises=[b]).is_valid())

    def test_other_multiselect_preview_and_word_use_separator(self):
        from document_generation.services.rendering.partial_preview import partial_preview_context
        b=balise(required=True);b.autoriser_autre=True;b.separateur=' et '
        form=DynamicDocumentForm(QueryDict('balise_1=Drone&balise_1=__agida_other__&balise_1_other=Parapente'),balises=[b])
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.to_manual_values()['transports'],['Drone','Parapente'])
        result=GenerationContextValidator().validate([b],{},form.to_manual_values())
        self.assertEqual(result['errors'],[])
        self.assertEqual(result['resolved']['transports'],'Drone et Parapente')
        context,missing=partial_preview_context({'balises':[b],'known_context':{}},form,None)
        self.assertEqual(context['transports'],'Drone et Parapente')
        doc=Document();doc.add_paragraph('{{ transports }}');source=BytesIO();doc.save(source)
        with DocxRenderer().render_to_memory(source.getvalue(),result['resolved']) as output:
            self.assertEqual(Document(output).paragraphs[0].text,'Drone et Parapente')
        self.assertIn('data-other-choice',str(form['balise_1']))
        restored=DynamicDocumentForm(initial={'balise_1':['Drone','Parapente']},balises=[b])
        self.assertIn('value="Parapente"',str(restored['balise_1']))

    def test_custom_separator_in_preview_context_and_word(self):
        from document_generation.services.rendering.partial_preview import partial_preview_context
        b=balise();b.separateur=' et '
        form=DynamicDocumentForm(QueryDict('balise_1=ULM&balise_1=Drone'),balises=[b])
        self.assertTrue(form.is_valid(),form.errors)
        result=GenerationContextValidator().validate([b],{},form.to_manual_values())
        self.assertEqual(result['resolved'],{'transports':'Drone et ULM'})
        context,missing=partial_preview_context({'balises':[b],'known_context':{}},form,None)
        self.assertEqual(context,{'transports':'Drone et ULM'})
        doc=Document();doc.add_paragraph('{{ transports }}');source=BytesIO();doc.save(source)
        with DocxRenderer().render_to_memory(source.getvalue(),result['resolved']) as output:
            self.assertEqual(Document(output).paragraphs[0].text,'Drone et ULM')
        self.assertEqual(BaliseConfigurationForm().fields['separateur'].clean(' et '),' et ')

    def test_single_choice_accepts_one_option_and_rejects_unknown(self):
        b=balise(required=True);b.type='SELECT'
        form=DynamicDocumentForm({'balise_1':'Drone'},balises=[b])
        self.assertTrue(form.is_valid(),form.errors)
        self.assertIn('<select',str(form['balise_1']))
        self.assertEqual(form.to_manual_values(),{'transports':'Drone'})
        result=GenerationContextValidator().validate([b],{},form.to_manual_values())
        self.assertEqual(result['resolved'],{'transports':'Drone'})
        for value in ('','Intrus'):
            self.assertFalse(DynamicDocumentForm({'balise_1':value},balises=[b]).is_valid())
        self.assertTrue(GenerationContextValidator().validate([b],{}, {'transports':'Intrus'})['errors'])

    def test_form_accepts_multiple_values_and_remembers_them(self):
        data=QueryDict('balise_1=ULM&balise_1=Drone')
        form=DynamicDocumentForm(data,balises=[balise()])
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.to_manual_values(),{'transports':['ULM','Drone']})
        html=str(form['balise_1'])
        self.assertIn('data-multiselect',html)
        self.assertEqual(html.count('checked'),2)
        self.assertIn('type="checkbox"',html)

    def test_server_rejects_unknown_selection_and_required_empty(self):
        for data,required in ((QueryDict('balise_1=Intrus'),False),(QueryDict(''),True)):
            form=DynamicDocumentForm(data,balises=[balise(required)])
            self.assertFalse(form.is_valid())

    def test_context_is_ordered_deduplicated_and_rendered_in_word(self):
        result=GenerationContextValidator().validate([balise()],{}, {'transports':['ULM','Drone','Drone']})
        self.assertEqual(result['errors'],[])
        self.assertEqual(result['resolved'],{'transports':'Drone, ULM'})
        doc=Document();doc.add_paragraph('{{ transports }}')
        source=BytesIO();doc.save(source)
        with DocxRenderer().render_to_memory(source.getvalue(),result['resolved']) as output:
            self.assertEqual(Document(output).paragraphs[0].text,'Drone, ULM')
        self.assertEqual(GenerationContextValidator().validate([balise()],{})['resolved'],{'transports':''})
        self.assertTrue(GenerationContextValidator().validate([balise()],{}, {'transports':['Intrus']})['errors'])

    def test_config_parser_preserves_order_and_trims_lines(self):
        form=BaliseConfigurationForm()
        form.cleaned_data={'type':'MULTISELECT','choix':' Drone \nULM\n'}
        self.assertEqual(form.clean_choix(),['Drone','ULM'])

    def test_partial_word_preview_replaces_marker_with_selected_labels(self):
        from document_generation.services.rendering.partial_preview import partial_preview_context
        b=balise(required=True)
        form=DynamicDocumentForm(QueryDict('balise_1=ULM&balise_1=Drone'),balises=[b])
        context,missing=partial_preview_context({'balises':[b],'known_context':{}},form,None)
        self.assertEqual(missing,[])
        self.assertEqual(context,{'transports':'Drone, ULM'})
        doc=Document();doc.add_paragraph('{{ transports }}')
        source=BytesIO();doc.save(source)
        with DocxRenderer().render_to_memory(source.getvalue(),context,missing_markers=missing) as output:
            self.assertEqual(Document(output).paragraphs[0].text,'Drone, ULM')
