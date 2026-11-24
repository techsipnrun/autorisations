from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from document_generation.services import tracking_cycle as cycle
from document_generation.services.tracking_storage import digest, TrackingReviewError, journal_bytes


class MemoryStorage:
    def __init__(self, path):
        self.files = {path: b'old PDF'}
        self.fail_publish_once = False

    def read(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def create(self, path, data):
        if path in self.files:
            raise FileExistsError(path)
        self.files[path] = data

    def ensure(self, path):
        pass

    def path(self, path):
        return path

    def publish(self, operation):
        data = journal_bytes(self, operation, 'prepared')
        self.files.setdefault(operation['target'], data)
        if digest(self.read(operation['target'])) != operation['after_sha256']:
            raise TrackingReviewError('Collision')
        if self.fail_publish_once:
            self.fail_publish_once = False
            raise OSError('Interruption après publication')


class TrackingReplacementTests(SimpleTestCase):
    def setUp(self):
        self.user = SimpleNamespace(pk=5, is_authenticated=True, is_superuser=False)
        self.document = SimpleNamespace(titre='Fiche_de_suivi_34865338.pdf', emplacement='Dossier/', save=Mock())
        self.fiche = SimpleNamespace(pk=1, etat_cycle='signe', id_document_signe_id=2, id_deposant_id=5,
            id_document_signe=self.document, operation_cycle={},
            id_dossier=SimpleNamespace(emplacement='Dossier/', numero=34865338), save=Mock())
        self.source = 'Dossier/' + self.document.titre
        self.archive = 'Dossier/Work/' + self.document.titre
        self.storage = MemoryStorage(self.source)

    def run_replace(self, *, locked=False):
        def update(**values):
            for key, value in values.items():
                setattr(self.fiche, key, value)
        def move(source, target):
            if locked:
                raise PermissionError('PDF ouvert')
            if target in self.storage.files:
                raise FileExistsError(target)
            self.storage.files[target] = self.storage.files.pop(source)
        with patch.object(cycle, 'enabled', return_value=True), \
             patch.object(cycle, 'cycle_lock', return_value=nullcontext()), \
             patch.object(cycle.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(cycle, 'validate_signed_upload', return_value=b'new PDF'), \
             patch.object(cycle, 'available_name', return_value=self.archive), \
             patch.object(cycle.smbclient, 'rename', side_effect=move) as rename, \
             patch.object(cycle.FicheSuivi, 'objects') as fiches:
            fiches.select_related.return_value.get.return_value = self.fiche
            fiches.select_for_update.return_value.get.return_value = self.fiche
            fiches.filter.return_value.update.side_effect = update
            cycle.replace_signed(1, Mock(), self.user, self.storage)
            return rename.call_count

    def test_replacement_archives_previous_and_keeps_one_root_pdf(self):
        self.assertEqual(self.run_replace(), 1)
        self.assertEqual(self.storage.files[self.source], b'new PDF')
        self.assertEqual(self.storage.files[self.archive], b'old PDF')
        self.assertEqual(self.fiche.operation_cycle, {})
        self.assertEqual(self.fiche.id_deposant_id, 5)

    def test_locked_old_file_keeps_original_and_does_not_confirm(self):
        with self.assertRaises(PermissionError):
            self.run_replace(locked=True)
        self.assertEqual(self.storage.files[self.source], b'old PDF')
        self.assertNotIn(self.archive, self.storage.files)
        self.document.save.assert_not_called()
        self.assertEqual(self.fiche.operation_cycle['kind'], 'replace')

    def test_retry_after_publication_does_not_archive_new_pdf_again(self):
        self.storage.fail_publish_once = True
        with self.assertRaises(OSError):
            self.run_replace()
        self.assertEqual(self.run_replace(), 0)
        self.assertEqual(self.storage.files[self.archive], b'old PDF')
        self.assertEqual(self.storage.files[self.source], b'new PDF')
        self.assertEqual(self.fiche.operation_cycle, {})

    def test_other_user_cannot_replace(self):
        self.user.pk = 7
        with self.assertRaises(PermissionDenied):
            self.run_replace()
        self.assertEqual(self.storage.files, {self.source: b'old PDF'})

    def test_permissions_for_superuser_and_legacy_unknown_author(self):
        with patch.object(cycle, 'enabled', return_value=True):
            self.fiche.id_deposant_id = None
            self.assertFalse(cycle.can_replace_signed(self.fiche, self.user))
            self.user.is_superuser = True
            self.assertTrue(cycle.can_replace_signed(self.fiche, self.user))
        with patch.object(cycle, 'enabled', return_value=False):
            self.assertFalse(cycle.can_replace_signed(self.fiche, self.user))
