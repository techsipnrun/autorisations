from contextlib import ExitStack, nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import SimpleTestCase, RequestFactory
from pypdf import PdfWriter

from document_generation.services.tracking_cycle import validate_signed_upload
from document_generation.services.tracking_storage import TrackingReviewError
from instruction.views import changement_etape as views


class SignedPdfTests(SimpleTestCase):
    def pdf(self, encrypted=False):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        if encrypted:
            writer.encrypt('secret')
        data = BytesIO()
        writer.write(data)
        return data.getvalue()

    def test_real_pdf_is_accepted_without_changing_upload_position(self):
        data = self.pdf()
        upload = SimpleUploadedFile('fiche.PDF', data)
        self.assertEqual(validate_signed_upload(upload), data)
        self.assertEqual(upload.tell(), 0)

    def test_missing_renamed_and_encrypted_files_are_rejected(self):
        for upload in (None, SimpleUploadedFile('fiche.pdf', b'word data'),
                       SimpleUploadedFile('fiche.docx', self.pdf()),
                       SimpleUploadedFile('fiche.pdf', self.pdf(encrypted=True)),
                       SimpleUploadedFile('fiche.pdf', b'%PDF-garbage\n%%EOF')):
            with self.subTest(upload=upload):
                with self.assertRaises(TrackingReviewError):
                    validate_signed_upload(upload)


class ReopeningCycleViewTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().post('/', {'dossierId': 'dn'})
        self.request.user = SimpleNamespace(is_authenticated=True)
        self.stack = self.enterContext(ExitStack())
        self.stack.enter_context(patch.object(views, 'fiche_suivi_active', return_value=True))
        self.stack.enter_context(patch.object(views, 'get_dossier_or_redirect',
            return_value=(SimpleNamespace(numero=34865338), None)))
        self.stack.enter_context(patch.object(views, 'get_instructeur_or_redirect', return_value=(Mock(), None)))
        self.fiches = self.stack.enter_context(patch('autorisations.models.models_generation.FicheSuivi.objects'))
        self.fiches.select_related.return_value.filter.return_value.first.return_value = SimpleNamespace(pk=1, etat_cycle='signe')
        self.fiches.select_for_update.return_value.get.return_value = SimpleNamespace(
            etat_cycle='reouverture', operation_cycle={'token': 'token'})
        self.stack.enter_context(patch.object(views.tracking_cycle, 'cycle_finished', return_value=True))
        self.prepare = self.stack.enter_context(patch.object(views.tracking_cycle, 'prepare_reopening', return_value='token'))
        self.confirm = self.stack.enter_context(patch.object(views.tracking_cycle, 'confirm_reopening'))
        self.cancel = self.stack.enter_context(patch.object(views.tracking_cycle, 'cancel_reopening'))
        self.impl = self.stack.enter_context(patch.object(views, '_repasser_en_instruction_impl'))
        self.stack.enter_context(patch.object(views.transaction, 'atomic', side_effect=lambda: nullcontext()))
        self.stack.enter_context(patch.object(views, 'redirect_error', return_value=HttpResponse(status=400)))

    def test_locked_pdf_blocks_before_any_business_or_dn_action(self):
        self.prepare.side_effect = PermissionError('PDF ouvert')
        with self.assertLogs(views.logger, 'ERROR'):
            response = views.repasser_en_instruction(self.request)
        self.assertEqual(response.status_code, 400)
        self.impl.assert_not_called()
        self.confirm.assert_not_called()

    def test_business_refusal_restores_pdf_and_does_not_reset_cycle(self):
        self.impl.return_value = HttpResponse(status=302)
        response = views.repasser_en_instruction(self.request)
        self.assertEqual(response.status_code, 302)
        self.cancel.assert_called_once_with(1, 'token')
        self.confirm.assert_not_called()

    def test_success_confirms_new_cycle_after_business_changes(self):
        calls = []
        def business(request):
            calls.append('business')
            request._tracking_reopening_completed = True
            return HttpResponse(status=302)
        self.impl.side_effect = business
        self.confirm.side_effect = lambda *args: calls.append('confirm')
        self.assertEqual(views.repasser_en_instruction(self.request).status_code, 302)
        self.assertEqual(calls, ['business', 'confirm'])
        self.cancel.assert_not_called()

    def test_uncertain_failure_keeps_journal_for_retry(self):
        self.impl.side_effect = RuntimeError('DB after DN')
        with self.assertLogs(views.logger, 'ERROR'):
            self.assertEqual(views.repasser_en_instruction(self.request).status_code, 400)
        self.cancel.assert_not_called()
        self.confirm.assert_not_called()
