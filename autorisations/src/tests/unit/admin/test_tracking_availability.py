from types import SimpleNamespace as NS
from unittest.mock import patch, MagicMock
from contextlib import contextmanager
from django.test import SimpleTestCase
from document_generation.services.tracking import availability as service
from document_generation.services.tracking.storage import TrackingReviewError


class TrackingAvailabilityTests(SimpleTestCase):
    def fiche(self):
        return NS(id_document_signe_id=None,id_generation_id=1,
            id_generation=NS(id_document=NS(emplacement='Work/',titre='fiche.docx')))

    def test_available_missing_and_unreachable_are_distinct(self):
        for side,expected in (([NS()], 'available'),([FileNotFoundError(),NS()], 'missing'),
                              ([FileNotFoundError(),OSError()], 'unavailable'),([PermissionError()], 'unavailable')):
            with self.subTest(expected=expected),patch.object(service,'TrackingStorage') as storage,patch.object(service.smbclient,'stat',side_effect=side):
                storage.return_value.path.return_value='file';storage.return_value.root='root'
                self.assertEqual(service.file_state(self.fiche()),expected)

    def test_disabled_or_busy_recreation_is_refused(self):
        with patch.object(service,'enabled',return_value=False):
            with self.assertRaises(TrackingReviewError):service.recreate_missing(1)
        @contextmanager
        def busy(pk):
            yield False
        with patch.object(service,'enabled',return_value=True),patch.object(service,'advisory_lock',busy):
            with self.assertRaises(TrackingReviewError):service.recreate_missing(1)

    def test_signed_or_archived_file_cannot_be_recreated(self):
        @contextmanager
        def acquired(pk):
            yield True
        for active,archived in ((False,False),(True,True)):
            with patch.object(service,'enabled',return_value=True),patch.object(service,'advisory_lock',acquired),patch.object(service.transaction,'atomic',return_value=MagicMock()),patch.object(service.FicheSuivi,'objects') as manager,patch.object(service,'active_docx',return_value=active):
                fiche=NS(id_dossier=NS(id_etape_dossier=NS(est_archivage=archived)))
                manager.select_for_update.return_value.get.return_value=fiche
                with self.assertRaises(TrackingReviewError):service.recreate_missing(1)
