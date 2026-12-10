from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, RequestFactory
from pypdf import PdfWriter

from document_generation.services.tracking import pdf_export as export
from document_generation.services.tracking.storage import TrackingReviewError, digest
from tests.unit.admin.test_tracking_sdt import package, control


class RequiredTagsTests(SimpleTestCase):
    def test_missing_placeholder_and_whitespace_never_count_as_values(self):
        for data in (package(control(1, 'test', 'Indication')),
                     package(control(1, 'test', '    ', placeholder=False)), package(control(1, 'other'))):
            self.assertEqual(export.required_missing(data, {'test':'Mon champ'}), ['Mon champ'])

    def test_each_occurrence_is_required_and_no_is_a_filled_value(self):
        data = package(control(1, 'test', 'Non', placeholder=False))
        self.assertEqual(export.required_missing(data, {'test':'Oui/Non'}), [])
        data = package(control(1, 'test', 'Oui', placeholder=False)+control(2, 'test'))
        self.assertEqual(export.required_missing(data, {'test':'Oui/Non'}), ['Oui/Non'])

    def test_date_and_choice_indications_are_rejected(self):
        data = package(control(1, 'date', 'JJ/MM/AA', placeholder=False,
            extra='<w:date><w:dateFormat w:val="dd/MM/yy"/></w:date>')+
            control(2, 'choice', 'Choisissez un élément.', placeholder=False))
        self.assertEqual(export.required_missing(data, {'date':'Date','choice':'Choix'}), ['Date','Choix'])
        data = package(control(1, 'date', '10/12/26', placeholder=False,
            extra='<w:date><w:dateFormat w:val="dd/MM/yy"/></w:date>'))
        self.assertEqual(export.required_missing(data, {'date':'Date'}), [])

    def test_real_picture_and_date_are_recognized(self):
        from datetime import datetime, timezone
        from tests.unit.admin.test_tracking_signing import sample, png
        from document_generation.services.tracking.signing import apply_signature
        data = sample()
        required = {'signature.instructeur':'Signature','date.signature_instructeur':'Date'}
        self.assertEqual(export.required_missing(data, required), ['Signature','Date'])
        signed, _ = apply_signature(data, png((100, 50), 'black'), 'instructeur', {},
            user_id=1, instructeur_id=1, name='Agent', instant=datetime(2026,12,10,tzinfo=timezone.utc))
        self.assertEqual(export.required_missing(signed, required), [])

    def test_no_required_tags_does_not_block(self):
        self.assertEqual(export.required_missing(package(control(1, 'test')), {}), [])

    def test_count_only_matching_pdf_files(self):
        entries = [NS(name=name, is_file=lambda:True) for name in
            ('fiche.pdf','fiche_2.pdf','fiche_12.PDF','fiche_1.pdf','fiche_autre.pdf','fiche.docx','autre.pdf')]
        storage = NS(path=lambda path:r'\\server\dev\Work\.check')
        with patch.object(export.smbclient, 'scandir', return_value=iter(entries)):
            self.assertEqual(export.count_files(storage, 'Work/fiche.docx'), 3)


class ExportWorkerTests(SimpleTestCase):
    def execute(self, *, changed=False, missing_after=False, failure=None):
        writer=PdfWriter();writer.add_blank_page(width=595,height=842)
        buffer=BytesIO();writer.write(buffer);pdf=buffer.getvalue()
        data=package(control(1,'test','Valeur',placeholder=False))
        row=NS(pk=1,id_generation_id=12,id_dossier=NS(numero=34865338))
        job=NS(pk=4,id_fiche_id=1,generation_id=12,source='Work/fiche.docx',user_id=3)
        storage=MagicMock()
        storage.exclusive.side_effect=[nullcontext(BytesIO(data)),nullcontext(BytesIO(b'changed' if changed else data))]
        storage.read.return_value=pdf
        with patch.object(export.FicheSuiviExportPdf,'objects') as jobs, \
             patch.object(export,'TrackingStorage',return_value=storage), \
             patch.object(export,'get_row',return_value=(row,job.source)), \
             patch.object(export,'synchronize'), \
             patch.object(export,'cycle_lock',side_effect=lambda pk:nullcontext()), \
             patch.object(export,'requirements',side_effect=[[],['Date'] if missing_after else []]), \
             patch.object(export,'available_name',return_value='Work/fiche_2.pdf'), \
             patch.object(export.PdfPreviewService,'convert_docx_to_pdf',return_value=NS(read_bytes=lambda:pdf),side_effect=failure):
            jobs.get.return_value=job
            export.process(4)
            updates=[call.kwargs for call in jobs.filter.return_value.update.call_args_list]
        return storage,updates

    def test_success_records_hash_path_actor_and_uses_exclusive_publication(self):
        storage,updates=self.execute()
        storage.create.assert_called_once()
        self.assertEqual(storage.create.call_args.args[0],'Work/fiche_2.pdf')
        self.assertEqual(updates[-1]['statut'],'succes')
        self.assertEqual(len(updates[0]['empreinte_pdf']),64)
        self.assertEqual(len(updates[0]['empreinte_source']),64)
        self.assertEqual(storage.exclusive.call_count,2)

    def test_changed_docx_is_never_published(self):
        storage,updates=self.execute(changed=True)
        storage.create.assert_not_called()
        self.assertEqual(updates[-1]['statut'],'erreur')
        self.assertIn('changé',updates[-1]['erreur'])

    def test_new_required_field_blocks_publication(self):
        storage,updates=self.execute(missing_after=True)
        storage.create.assert_not_called()
        self.assertEqual(updates[-1]['statut'],'erreur')

    def test_conversion_failure_leaves_word_untouched(self):
        storage,updates=self.execute(failure=RuntimeError('LibreOffice'))
        storage.create.assert_not_called()
        self.assertEqual(updates[-1]['statut'],'erreur')

    def test_atomic_claim_prevents_duplicate_threads(self):
        with patch.object(export,'enabled',return_value=True), \
             patch.object(export.FicheSuiviExportPdf,'objects') as jobs, patch.object(export,'Thread') as thread:
            jobs.filter.return_value.update.return_value=0
            export.launch(1)
            thread.assert_not_called()
            jobs.filter.return_value.update.return_value=1
            export.launch(1)
            thread.return_value.start.assert_called_once()

    def test_interrupted_job_recovers_success_only_for_verified_pdf(self):
        for same in (True,False):
            with self.subTest(same=same):
                job=NS(pk=1,cible='Work/export.pdf',empreinte_pdf=digest(b'pdf'))
                with patch.object(export.FicheSuiviExportPdf,'objects') as jobs,patch.object(export,'TrackingStorage') as storage:
                    jobs.filter.return_value.__iter__.return_value=iter([job])
                    storage.return_value.read.return_value=b'pdf' if same else b'partial'
                    export.expire_jobs(1)
                    result=jobs.filter.return_value.update.call_args.kwargs
                    self.assertEqual(result['statut'],'succes' if same else 'erreur')
                    storage.return_value.create.assert_not_called()

    def test_confirmation_must_match_source_version_and_count(self):
        row=NS(pk=1,id_generation_id=12)
        storage=MagicMock();data=package(control(1,'test'))
        storage.exclusive.return_value=nullcontext(BytesIO(data))
        with patch.object(export,'expire_jobs'),patch.object(export,'cycle_lock',return_value=nullcontext()), \
             patch.object(export,'get_row',return_value=(row,'Work/x.docx')), \
             patch.object(export,'TrackingStorage',return_value=storage),patch.object(export,'requirements',return_value=[]), \
             patch.object(export,'count_files',return_value=2),patch.object(export.FicheSuiviExportPdf,'objects') as jobs:
            with self.assertRaises(TrackingReviewError):
                export.enqueue(1,NS(pk=3),generation=12,version=digest(data),count=1)
            jobs.create.assert_not_called()


class ExportViewTests(SimpleTestCase):
    def test_flag_and_dossier_permissions_are_checked_before_reading_word(self):
        from django.http import Http404
        from django.core.exceptions import PermissionDenied
        from document_generation import export_views
        request=RequestFactory().get('/export');request.user=NS(is_authenticated=True)
        with patch.object(export_views,'enabled',return_value=False),patch.object(export,'status') as status:
            with self.assertRaises(Http404):export_views.export_pdf(request,123)
            status.assert_not_called()
        with patch.object(export_views,'enabled',return_value=True), \
             patch.object(export_views,'_dossier_context',side_effect=PermissionDenied),patch.object(export,'status') as status:
            with self.assertRaises(PermissionDenied):export_views.export_pdf(request,123)
            status.assert_not_called()

    def test_explicit_confirmation_is_required(self):
        from document_generation import export_views
        request=RequestFactory().post('/export',data='{}',content_type='application/json')
        request.user=NS(is_authenticated=True)
        with patch.object(export_views,'enabled',return_value=True),patch.object(export_views,'_dossier_context'), \
             patch.object(export_views,'get_object_or_404',return_value=NS(pk=1)),patch.object(export,'enqueue') as enqueue:
            response=export_views.export_pdf(request,123)
            self.assertEqual(response.status_code,409);enqueue.assert_not_called()
