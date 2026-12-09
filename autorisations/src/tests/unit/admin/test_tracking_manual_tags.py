from types import SimpleNamespace as NS
from unittest.mock import patch
from django.test import SimpleTestCase
from django.core.exceptions import ValidationError

from autorisations.models.models_generation import DocumentTag
from document_generation.services.tracking.configuration import validate_sources, resolve_values
from document_generation.services.tracking.analysis import analyze_tracking
from document_generation.services.tracking.sdt import plan_update
from document_generation.services.tracking.tag_sources import tag_source
from tests.unit.admin.test_tracking_sdt import package, control, manual_edit


class ManualTagsTests(SimpleTestCase):
    def test_manual_tag_has_no_automatic_source(self):
        tag=DocumentTag(code='libre.test',libelle='Test',source='MANUELLE',source_propriete=None,traitement='')
        tag.clean()
        self.assertEqual(tag_source(tag),{'origine':'MANUELLE'})
        for field in ('source_propriete','traitement'):
            setattr(tag,field,'invalid')
            with self.assertRaises(ValidationError):
                tag.clean()
            setattr(tag,field,None if field=='source_propriete' else '')

    def test_manual_configuration_is_valid_and_does_not_resolve(self):
        sources={'libre.test':{'origine':'MANUELLE'}}
        validate_sources(sources)
        with patch('document_generation.services.tracking.configuration.ResolutionSource'):
            self.assertEqual(resolve_values(NS(),sources),({},{}))
        report=analyze_tracking(NS(sources_suivi=sources),package(control(1,'libre.test','Placeholder')))
        self.assertTrue(report.valide,report.erreurs)
        self.assertEqual(report.balises[0]['origine'],'MANUELLE')

    def test_manual_placeholders_and_word_edits_are_never_injected(self):
        original=package(control(1,'libre.test','Placeholder'))
        first=plan_update(original,{},manual_tags=['libre.test'])
        self.assertEqual(first.data,original)
        self.assertTrue(first.fields['word/document.xml#1']['manual'])
        self.assertEqual(first.events[0]['status'],'manual_preserved')
        edited=manual_edit(original,'Placeholder','Agent')
        after=plan_update(edited,{'libre.test':'AUTOMATIQUE'},first.fields,manual_tags=['libre.test'])
        self.assertEqual(after.data,edited)
        self.assertEqual(after.events[0]['status'],'manual_preserved')
