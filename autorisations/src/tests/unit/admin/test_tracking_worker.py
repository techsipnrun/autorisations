from contextlib import nullcontext
from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import SimpleTestCase

from document_generation.services import tracking_worker as worker
from document_generation.services import tracking_queue as queue
from document_generation.services.tracking_storage import digest, TrackingReviewError, recovery_decision, TrackingStorage, journal_bytes
from tests.unit.admin.test_tracking_sdt import control, package, manual_edit, texts
from document_generation.services.tracking_sdt import plan_update


class TrackingWorkerTests(SimpleTestCase):
    def test_checkpoint_keeps_recovery_bytes_in_database_journal_without_nas_files(self):
        storage = TrackingStorage.__new__(TrackingStorage)
        with patch('document_generation.services.tracking_storage.smbclient.open_file') as opened:
            intent = storage.checkpoint('Dossier/Work/', 1, b'before', b'after')
        opened.assert_not_called()
        self.assertNotIn('backup', intent)
        self.assertNotIn('prepared', intent)
        self.assertEqual(journal_bytes(storage, intent, 'backup'), b'before')
        self.assertEqual(journal_bytes(storage, intent, 'prepared'), b'after')
        worker.TrackingWorker.verify_checkpoint(storage, intent)

    def setUp(self):
        self.initial = plan_update(package(control(1, 'test')), {'test': 'avant'})
        self.row = SimpleNamespace(pk=1, etat_cycle='actif', refresh_from_db=Mock(), reservation_token=uuid4(), revision_demandee=1,
            tentatives=1, id_generation_id=1, id_dossier=SimpleNamespace(pk=2),
            template_snapshot={'sources': {'test': 'dossier.nom'}, 'document_relative': 'Work/fiche.docx'},
            id_generation=SimpleNamespace(id_document=SimpleNamespace(emplacement='Work/', titre='fiche.docx')),
            controles=self.initial.fields, operation_en_cours={})

    def process(self, data, values=None, intent=None):
        self.row.operation_en_cours = intent or {}
        held = BytesIO(data)
        storage = Mock()
        storage.exclusive.return_value = nullcontext(held)
        storage.checkpoint.return_value = {'backup': 'b', 'prepared': 'p'}
        instance = worker.TrackingWorker(lambda: storage)
        instance.finish = Mock(return_value='synchronise')
        instance.defer = Mock(return_value='reported')
        instance.checkpoint = Mock()
        instance.verify_checkpoint = Mock()
        with patch.object(worker, 'enabled', return_value=True), \
             patch.object(worker, 'advisory_lock', return_value=nullcontext(True)), \
             patch.object(worker.FicheSuivi, 'objects') as manager, \
             patch.object(worker, 'resolve_values', return_value=(values or {'test': 'apres'}, {})):
            manager.select_related.return_value.get.return_value = self.row
            result = instance.process(1, self.row.reservation_token)
        return instance, storage, held.getvalue(), result

    def test_update_persists_intent_before_write_and_confirms_new_state(self):
        instance, storage, data, result = self.process(self.initial.data)
        self.assertEqual(result, 'synchronise')
        self.assertEqual(texts(data), ['apres'])
        storage.checkpoint.assert_called_once()
        intent = instance.checkpoint.call_args.kwargs['operation_en_cours']
        self.assertEqual(intent['fields_before'], self.initial.fields)
        self.assertEqual(intent['target'], 'Work/fiche.docx')
        self.assertEqual(instance.finish.call_args.args[3], digest(data))

    def test_manual_empty_value_is_preserved_without_write(self):
        edited = manual_edit(self.initial.data, 'avant', '')
        instance, storage, data, _ = self.process(edited)
        self.assertEqual(data, edited)
        storage.checkpoint.assert_not_called()
        self.assertTrue(instance.finish.called)

    def test_cycle_suspended_after_reservation_does_not_open_word(self):
        self.row.etat_cycle = 'signature'
        instance, storage, data, result = self.process(self.initial.data)
        self.assertEqual(result, 'cycle_suspendu')
        storage.exclusive.assert_not_called()
        instance.finish.assert_not_called()

    def test_lost_reservation_prevents_file_write(self):
        held = BytesIO(self.initial.data)
        storage = Mock()
        storage.exclusive.return_value = nullcontext(held)
        storage.checkpoint.return_value = {}
        instance = worker.TrackingWorker(lambda: storage)
        instance.checkpoint = Mock(side_effect=worker.LostReservation())
        with patch.object(worker, 'enabled', return_value=True), \
             patch.object(worker, 'advisory_lock', return_value=nullcontext(True)), \
             patch.object(worker.FicheSuivi, 'objects') as manager, \
             patch.object(worker, 'resolve_values', return_value=({'test': 'apres'}, {})):
            manager.select_related.return_value.get.return_value = self.row
            self.assertEqual(instance.process(1, self.row.reservation_token), 'reservation_perdue')
        self.assertEqual(held.getvalue(), self.initial.data)

    def test_unrecognized_recovery_hash_never_overwrites_word(self):
        intent = {'kind': 'update', 'target': 'Work/fiche.docx',
                  'before_sha256': 'old', 'after_sha256': 'new'}
        instance, storage, data, result = self.process(self.initial.data, intent=intent)
        self.assertEqual(result, 'reported')
        self.assertTrue(instance.defer.call_args.kwargs['review'])
        storage.checkpoint.assert_not_called()
        self.assertEqual(data, self.initial.data)

    def test_finish_keeps_event_received_during_processing_pending(self):
        current = SimpleNamespace(reservation_token=self.row.reservation_token, revision_demandee=2,
                                  tentatives=1, derniere_reussite=None, save=Mock())
        with patch.object(worker.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(worker.FicheSuivi, 'objects') as manager:
            manager.select_for_update.return_value.get.return_value = current
            result = worker.TrackingWorker().finish(self.row, 1, {}, 'hash', {}, {}, [])
        self.assertEqual(result, 'en_attente')
        self.assertEqual(current.revision_traitee, 1)
        self.assertIsNone(current.reservation_token)

    def test_fingerprint_is_stable_across_json_date_persistence(self):
        self.assertEqual(worker.sources_digest({'d': date(2026, 11, 23)}, {}),
                         worker.sources_digest({'d': '2026-11-23'}, {}))

    def test_recovery_only_accepts_exact_before_or_after(self):
        intent = {'before_sha256': digest(b'before'), 'after_sha256': digest(b'after')}
        self.assertEqual(recovery_decision(b'before', intent), 'not_applied')
        self.assertEqual(recovery_decision(b'after', intent), 'applied')
        with self.assertRaises(TrackingReviewError):
            recovery_decision(b'partial', intent)

    def test_batch_does_not_retry_same_row_in_one_run(self):
        with patch.object(worker, 'reserve_next', side_effect=[(1, 'token'), None]) as reserve, \
             patch.object(worker.TrackingWorker, 'process', return_value='en_attente'):
            self.assertEqual(len(worker.run_batch(numero=34865338)), 1)
        self.assertEqual(reserve.call_args.kwargs, {'excluded': [1], 'numero': 34865338})

    def test_notification_waits_for_business_transaction_commit(self):
        with patch.object(queue, 'enabled', return_value=True), \
             patch.object(queue.transaction, 'on_commit') as commit, \
             patch.object(queue, 'request_sync') as request:
            queue.notify_after_commit(2)
            request.assert_not_called()
            commit.call_args.args[0]()
            request.assert_called_once_with(2, existing_only=True)

    def test_disabled_feature_does_not_access_database(self):
        with patch.object(queue, 'enabled', return_value=False), \
             patch.object(queue.FicheSuivi, 'objects') as manager:
            self.assertFalse(queue.request_sync(2))
            self.assertIsNone(queue.reserve_next())
            manager.assert_not_called()

    def test_locked_word_is_deferred_without_writing(self):
        locked = OSError('busy')
        locked.ntstatus = 0xC0000043
        storage = Mock()
        storage.exclusive.side_effect = locked
        instance = worker.TrackingWorker(lambda: storage)
        instance.defer = Mock(return_value='en_attente')
        with patch.object(worker, 'enabled', return_value=True), \
             patch.object(worker, 'advisory_lock', return_value=nullcontext(True)), \
             patch.object(worker.FicheSuivi, 'objects') as manager, \
             patch.object(worker, 'resolve_values', return_value=({'test': 'apres'}, {})):
            manager.select_related.return_value.get.return_value = self.row
            self.assertEqual(instance.process(1, self.row.reservation_token), 'en_attente')
        self.assertTrue(instance.defer.call_args.kwargs['locked'])
        storage.checkpoint.assert_not_called()

    def test_creation_recovery_publishes_persisted_version_and_links_once(self):
        self.row.id_generation_id = None
        self.row.id_template = SimpleNamespace(pk=16)
        self.row.operation_en_cours = {'kind': 'create', 'context': {'test': 'avant'},
            'source_errors': {}, 'work': 'Work/', 'filename': 'fiche.docx',
            'fields_after': self.initial.fields, 'after_sha256': digest(self.initial.data), 'events': []}
        current = SimpleNamespace(reservation_token=self.row.reservation_token,
                                  id_generation_id=None, save=Mock())
        instance = worker.TrackingWorker()
        instance.verify_checkpoint = Mock()
        storage = Mock()
        with patch.object(worker.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(worker.FicheSuivi, 'objects') as fiches, \
             patch.object(worker.Document, 'objects') as documents, \
             patch.object(worker.DocumentNature, 'objects'), \
             patch.object(worker.DocumentFormat, 'objects'), \
             patch.object(worker.DossierDocument, 'objects') as links, \
             patch.object(worker.DocumentGeneration, 'objects') as generations:
            fiches.select_for_update.return_value.get.return_value = current
            documents.filter.return_value.exists.return_value = False
            values, errors = instance.create_or_recover(self.row, storage)
        storage.publish.assert_called_once()
        documents.create.assert_called_once()
        links.create.assert_called_once()
        generations.create.assert_called_once()
        self.assertEqual(values, {'test': 'avant'})
        self.assertEqual(errors, {})
        self.assertEqual(current.operation_en_cours, {})

    def test_creation_recovery_rejects_existing_document_association(self):
        self.row.operation_en_cours = {'kind': 'create', 'context': {}, 'source_errors': {},
                                     'work': 'Work/', 'filename': 'fiche.docx'}
        instance = worker.TrackingWorker()
        instance.verify_checkpoint = Mock()
        with patch.object(worker.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(worker.FicheSuivi, 'objects') as fiches, \
             patch.object(worker.Document, 'objects') as documents:
            fiches.select_for_update.return_value.get.return_value = SimpleNamespace(
                reservation_token=self.row.reservation_token, id_generation_id=None)
            documents.filter.return_value.exists.return_value = True
            with self.assertRaises(TrackingReviewError):
                instance.create_or_recover(self.row, Mock())
        documents.create.assert_not_called()

    def test_event_keeps_both_old_and_new_dossier_when_link_moves(self):
        from document_generation import tracking_events as events
        from autorisations.models.models_utilisateurs import DossierInstructeur
        instance = DossierInstructeur(id=5, id_dossier_id=8, id_instructeur_id=1)
        instance._tracking_old_dossiers = {7}
        with patch.object(events, 'enabled', return_value=True), \
             patch.object(events.transaction, 'atomic', side_effect=lambda **kw: nullcontext()), \
             patch.object(events, 'notify_after_commit') as notify:
            events.changed(DossierInstructeur, instance)
        self.assertEqual({call.args[0] for call in notify.call_args_list}, {7, 8})

    def test_event_does_not_unblock_fiche_waiting_for_review(self):
        row = SimpleNamespace(etat_cycle='actif', statut='a_verifier', prochaine_tentative='unchanged', save=Mock())
        with patch.object(queue, 'enabled', return_value=True), \
             patch.object(queue.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(queue.FicheSuivi, 'objects') as manager:
            manager.select_for_update.return_value.filter.return_value.first.return_value = row
            self.assertTrue(queue.request_sync(2))
        self.assertEqual(row.statut, 'a_verifier')
        self.assertEqual(row.prochaine_tentative, 'unchanged')

    def test_reconciliation_simulation_compares_sources_without_queueing(self):
        from document_generation.services import tracking_reconciliation as reconciliation
        row = SimpleNamespace(id_dossier=self.row.id_dossier, id_dossier_id=2,
                              template_snapshot=self.row.template_snapshot, empreinte_sources='old')
        with patch.object(reconciliation, 'enabled', return_value=True), \
             patch.object(reconciliation.FicheSuivi, 'objects') as fiches, \
             patch.object(reconciliation.Dossier, 'objects') as dossiers, \
             patch.object(reconciliation, 'resolve_values', return_value=({'test': 'apres'}, {})), \
             patch.object(reconciliation, 'request_sync') as request:
            fiches.filter.return_value.select_related.return_value.iterator.return_value = [row]
            dossiers.filter.return_value.iterator.return_value = []
            result = reconciliation.reconcile()
        self.assertEqual(result['changements'], 1)
        self.assertEqual(result['mis_en_attente'], 0)
        request.assert_not_called()
