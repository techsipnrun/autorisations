from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from document_generation.services import tracking_cycle as cycle
from document_generation.services.tracking_storage import TrackingReviewError, digest


class TrackingCycleTests(SimpleTestCase):
    def test_archived_deposit_requires_archived_dossier(self):
        fiche = SimpleNamespace(id_dossier=SimpleNamespace(
            id_etape_dossier=SimpleNamespace(est_archivage=False)))
        with patch.object(cycle, 'cycle_lock', side_effect=lambda pk: nullcontext()), \
             patch.object(cycle.FicheSuivi, 'objects') as fiches:
            fiches.select_related.return_value.get.return_value = fiche
            storage = Mock()
            with self.assertRaises(TrackingReviewError):
                cycle.prepare_signature(1, b'%PDF-test\n%%EOF', storage, archived=True)
            storage.publish.assert_not_called()

    def test_archived_confirmation_links_signed_pdf_without_stage_change(self):
        dossier = SimpleNamespace(id_etape_dossier=SimpleNamespace(est_archivage=True, etape='Archivé'))
        fiche = SimpleNamespace(etat_cycle='signature', id_dossier=dossier, save=Mock(),
            operation_cycle={'kind':'sign', 'token':'abc', 'filename':'fiche.pdf', 'root':'Dossier/'})
        with patch.object(cycle, 'enabled', return_value=True), \
             patch.object(cycle, 'connection', SimpleNamespace(in_atomic_block=True)), \
             patch.object(cycle.FicheSuivi, 'objects') as fiches, \
             patch.object(cycle.Document, 'objects') as documents, \
             patch.object(cycle.DocumentNature, 'objects'), \
             patch.object(cycle.DocumentFormat, 'objects'), \
             patch.object(cycle.DossierDocument, 'objects') as links:
            fiches.select_for_update.return_value.select_related.return_value.get.return_value = fiche
            user = Mock()
            cycle.confirm_signature(1, 'abc', user=user, archived=True)
            links.create.assert_called_once_with(id_dossier=dossier, id_document=documents.create.return_value)
            self.assertEqual(fiche.etat_cycle, 'signe')
            self.assertIs(fiche.id_deposant, user)
            self.assertEqual(dossier.id_etape_dossier.etape, 'Archivé')

    def test_intermediate_return_keeps_cycle(self):
        fiche = SimpleNamespace(id_document_signe_id=None,
            id_dossier=SimpleNamespace(id_etape_dossier=SimpleNamespace(est_archivage=False)))
        self.assertFalse(cycle.cycle_finished(fiche))
        fiche.id_dossier.id_etape_dossier.est_archivage = True
        self.assertTrue(cycle.cycle_finished(fiche))

    def test_signed_cycle_is_finished_even_before_archival(self):
        self.assertTrue(cycle.cycle_finished(SimpleNamespace(id_document_signe_id=3)))

    def test_collision_names_use_suffix_without_replacing_files(self):
        storage = Mock()
        storage.read.side_effect = [b'old', b'old2', FileNotFoundError()]
        with patch.object(cycle.Document, 'objects') as documents:
            documents.filter.return_value.exists.return_value = False
            self.assertEqual(cycle.available_name(storage, 'Dossier/Work/', 'fiche.docx'),
                             'Dossier/Work/fiche_3.docx')
        storage.create.assert_not_called()

    def test_move_recovery_accepts_destination_hash_without_second_move(self):
        storage = Mock()
        storage.read.side_effect = [FileNotFoundError(), b'pdf']
        with patch.object(cycle.smbclient, 'rename') as rename:
            cycle.resume_move(storage, {'source': 'root/f.pdf', 'target': 'root/Work/f.pdf', 'sha256': digest(b'pdf')})
        rename.assert_not_called()

    def test_move_never_replaces_existing_target(self):
        storage = Mock()
        storage.read.side_effect = [b'pdf', b'other']
        with patch.object(cycle.smbclient, 'rename') as rename:
            with self.assertRaises(TrackingReviewError):
                cycle.resume_move(storage, {'source': 'a', 'target': 'b', 'sha256': digest(b'pdf')})
        rename.assert_not_called()

    def test_locked_move_is_reported_without_deleting_file(self):
        storage = Mock()
        storage.read.side_effect = [b'pdf', FileNotFoundError()]
        with patch.object(cycle.smbclient, 'rename', side_effect=PermissionError('Word ouvert')):
            with self.assertRaises(PermissionError):
                cycle.resume_move(storage, {'source': 'a', 'target': 'b', 'sha256': digest(b'pdf')})
        storage.create.assert_not_called()

    def test_disabled_cycle_does_not_acquire_lock(self):
        with patch.object(cycle, 'enabled', return_value=False):
            with self.assertRaises(TrackingReviewError):
                with cycle.cycle_lock(1):
                    self.fail('Cycle désactivé')

    def test_reopening_journal_is_saved_before_move(self):
        fiche = SimpleNamespace(etat_cycle='signe', operation_cycle={}, operation_en_cours={},
            id_document_signe_id=4, numero_cycle=1,
            id_document_signe=SimpleNamespace(emplacement='Dossier/', titre='fiche.pdf'),
            id_dossier=SimpleNamespace(emplacement='Dossier/'))
        storage = Mock()
        storage.read.return_value = b'pdf'
        calls = []
        with patch.object(cycle, 'cycle_lock', return_value=nullcontext()), \
             patch.object(cycle.FicheSuivi, 'objects') as fiches, \
             patch.object(cycle, 'available_name', return_value='Dossier/Work/fiche_2.pdf'), \
             patch.object(cycle, 'resume_move', side_effect=lambda *args: calls.append('move')):
            fiches.select_related.return_value.get.return_value = fiche
            fiches.filter.return_value.update.side_effect = lambda **kw: calls.append('journal')
            token = cycle.prepare_reopening(1, storage)
        self.assertTrue(token)
        self.assertEqual(calls, ['journal', 'move'])

    def test_intermediate_return_does_not_move_anything(self):
        fiche = SimpleNamespace(etat_cycle='actif', operation_cycle={}, operation_en_cours={},
            id_document_signe_id=None, id_dossier=SimpleNamespace(
                id_etape_dossier=SimpleNamespace(est_archivage=False)))
        storage = Mock()
        with patch.object(cycle, 'cycle_lock', return_value=nullcontext()), \
             patch.object(cycle.FicheSuivi, 'objects') as fiches:
            fiches.select_related.return_value.get.return_value = fiche
            self.assertIsNone(cycle.prepare_reopening(1, storage))
        self.assertEqual(storage.mock_calls, [])

    def test_failed_signature_confirmation_does_not_link_document(self):
        fiche = SimpleNamespace(etat_cycle='signature', operation_cycle={'kind': 'sign', 'token': 'abc'},
            id_dossier=SimpleNamespace(id_etape_dossier=SimpleNamespace(etape='Prêt à signer')))
        with patch.object(cycle, 'enabled', return_value=True), \
             patch.object(cycle, 'connection', SimpleNamespace(in_atomic_block=True)), \
             patch.object(cycle.FicheSuivi, 'objects') as fiches, \
             patch.object(cycle.Document, 'objects') as documents:
            fiches.select_for_update.return_value.select_related.return_value.get.return_value = fiche
            with self.assertRaises(TrackingReviewError):
                cycle.confirm_signature(1, 'abc')
        documents.create.assert_not_called()

    def test_archived_without_signed_pdf_keeps_upload_block(self):
        from document_generation.services import tracking_display as display
        document = SimpleNamespace(emplacement='Dossier/', titre='fiche.pdf')
        fiche = SimpleNamespace(etat_cycle='signe', id_document_signe_id=2, id_document_signe=document, template_snapshot={},
            id_dossier=SimpleNamespace(id_etape_dossier=SimpleNamespace(est_archivage=True)))
        with patch.object(display, 'enabled', return_value=True), \
             patch.object(display.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(display, 'dev_nas_root', return_value='\\\\server\\dev'), \
             patch.object(display.FicheSuivi, 'objects') as fiches:
            fiches.select_related.return_value.filter.return_value.first.return_value = fiche
            result = display.tracking_context(SimpleNamespace(pk=1, id_etape_dossier=SimpleNamespace(est_archivage=True)))
            self.assertEqual(result['fiche_suivi_info']['icone'], 'instruction/img/logo_pdf.png')
            fiche.id_document_signe_id = None
            self.assertTrue(display.tracking_context(SimpleNamespace(pk=1, id_etape_dossier=SimpleNamespace(est_archivage=True)))['fiche_suivi_archive_sans_pdf'])
