from datetime import date
from types import SimpleNamespace as NS
from unittest.mock import patch
from django.test import SimpleTestCase
from document_generation.services.sources.providers import ResolutionSource
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES, PROPERTY_DESCRIPTIONS, resolve_catalogue_source
from document_generation.services.tracking.configuration import resolve_values, source_type
from document_generation.services.tracking.sdt import plan_update
from tests.unit.admin.test_tracking_sdt import control, package, texts

CODE='dossier.date_limite_instruction'
PRE='Passage en pré-instruction'
ASK='Demande de compléments'
GO='Passage en instruction'


class InstructionDeadlineTests(SimpleTestCase):
    def resolve(self, history, today=date(2026,11,30), delay=21):
        source=ResolutionSource(NS(pk=1,id_demarche=NS(delais_jours_instruction=delay)))
        with patch('document_generation.services.sources.providers.DossierAction.objects') as manager, patch('document_generation.services.sources.providers.timezone.localdate',return_value=today):
            manager.filter.return_value.order_by.return_value.values_list.return_value=history
            return AGIDA_PROPERTIES[CODE].resolve(source)

    def test_user_examples_and_no_complements(self):
        base=[(PRE,date(2026,11,20))]
        self.assertEqual(self.resolve(base),date(2026,12,11))
        self.assertEqual(self.resolve(base+[(ASK,date(2026,11,22)),(GO,date(2026,11,27))]),date(2026,12,16))
        self.assertEqual(self.resolve(base+[(ASK,date(2026,11,22))],today=date(2026,11,29)),date(2026,12,18))

    def test_multiple_pauses_and_duplicate_requests(self):
        history=[(PRE,date(2026,11,20)),(ASK,date(2026,11,22)),(ASK,date(2026,11,23)),
                 (GO,date(2026,11,27)),(ASK,date(2026,11,28))]
        self.assertEqual(self.resolve(history),date(2026,12,18))

    def test_empty_history_missing_delay_and_zero(self):
        self.assertIsNone(self.resolve([]))
        self.assertIsNone(self.resolve([(ASK,date(2026,11,20))]))
        self.assertIsNone(self.resolve([(PRE,date(2026,11,20))],delay=None))
        self.assertEqual(self.resolve([(PRE,date(2026,11,20))],delay=0),date(2026,11,20))

    def test_date_source_shared_by_balises_and_word_tags(self):
        source=ResolutionSource(NS(pk=1,id_demarche=NS(delais_jours_instruction=21)))
        expected=date(2026,12,11)
        with patch('document_generation.services.sources.providers.DossierAction.objects') as manager:
            manager.filter.return_value.order_by.return_value.values_list.return_value=[(PRE,date(2026,11,20))]
            balise=NS(code='limite',mode='CONNUE',source='AGIDA',source_propriete=CODE,type='DATE')
            self.assertEqual(resolve_catalogue_source(balise,source),expected)
            with patch('document_generation.services.tracking.configuration.ResolutionSource',return_value=source):
                self.assertEqual(resolve_values(source.dossier,{'limite':CODE}),({'limite':expected},{}))
        self.assertEqual(source_type(CODE),'DATE')
        self.assertTrue(PROPERTY_DESCRIPTIONS[CODE])
        plan=plan_update(package(control(1,'limite',extra='<w:date><w:dateFormat w:val="dd/MM/yy"/></w:date>')),{'limite':expected})
        self.assertIn('11/12/26',texts(plan.data))
