from contextlib import ExitStack, contextmanager
from io import BytesIO, StringIO
import ntpath
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, override_settings

from document_generation.services import tracking_prototype as p
from document_generation.services.output import DocumentOutputError
from .test_tracking_sdt import package, control, manual_edit, texts


class SimulatedCrash(BaseException):
    pass


class PrototypeTests(SimpleTestCase):
    def memory(self, stack):
        self.folder = r'\\fake\dev\Templates\prototype_test'
        self.path = ntpath.join(self.folder, p.FILENAME)
        self.files = {self.path: package(control(1, 'test')),
                      ntpath.join(self.folder, 'initial_state.json'): b'{}'}
        self.dirs, self.locks, self.changed = [], set(), []

        @contextmanager
        def open_file(path, mode, share_access=None, **kwargs):
            if path in self.locks:
                error = OSError('locked')
                error.ntstatus = 0xC0000043
                raise error
            if mode == 'xb' and path in self.files:
                raise FileExistsError(path)
            if mode != 'xb' and path not in self.files:
                raise FileNotFoundError(2, 'absent', path)
            stream = BytesIO(self.files.get(path, b''))
            exclusive = share_access is None
            if exclusive:
                self.locks.add(path)
            before = stream.getvalue()
            try:
                yield stream
            finally:
                if stream.getvalue() != before or mode == 'xb':
                    self.files[path] = stream.getvalue()
                    self.changed.append(path)
                if exclusive:
                    self.locks.remove(path)
                stream.close()

        stack.enter_context(patch.object(p, 'run_folder', return_value=self.folder))
        stack.enter_context(patch.object(p.smbclient, 'open_file', side_effect=open_file))
        stack.enter_context(patch.object(p.smbclient, 'mkdir', side_effect=self.dirs.append))
        stack.enter_context(patch.object(p, 'operations', side_effect=lambda folder: sorted(self.dirs)))

    def test_write_is_backed_up_journalled_and_idempotent(self):
        with ExitStack() as stack:
            self.memory(stack)
            before = self.files[self.path]
            first = p.inject('run', {'test': 'AGIDA'})
            operation = first['operation']
            self.assertEqual(self.files[ntpath.join(operation, 'backup.docx')], before)
            self.assertLess(self.changed.index(ntpath.join(operation, 'intent.json')), self.changed.index(self.path))
            self.assertEqual(texts(self.files[self.path]), ['AGIDA'])
            self.changed.clear()
            second = p.inject('run', {'test': 'AGIDA'})
            self.assertFalse(second['document_written'])
            self.assertNotIn(self.path, self.changed)

    def test_locked_file_is_deferred_without_backup_or_write(self):
        with ExitStack() as stack:
            self.memory(stack)
            self.locks.add(self.path)
            for operation in (lambda: p.inject('run', {'test': 'A'}), lambda: p.recover('run'), lambda: p.check('run')):
                self.assertEqual(operation()['status'], 'deferred_locked')
            self.assertFalse(self.changed)
            self.assertFalse(self.dirs)

    def test_check_blocks_concurrent_open_without_writing(self):
        with ExitStack() as stack:
            self.memory(stack)
            self.assertEqual(p.check('run')['concurrent_write'], 'blocked')
            self.assertFalse(self.changed)

    def test_crash_after_full_write_recovers_state_without_rewriting(self):
        with ExitStack() as stack:
            self.memory(stack)
            stack.enter_context(patch.object(p.os, '_exit', side_effect=SimulatedCrash))
            with self.assertRaises(SimulatedCrash):
                p.inject('run', {'test': 'A'}, 'complete')
            with self.assertRaises(DocumentOutputError):
                p.inject('run', {'test': 'B'})
            self.changed.clear()
            self.assertEqual(p.recover('run')['status'], 'applied')
            self.assertNotIn(self.path, self.changed)
            next_result = p.inject('run', {'test': 'B'})
            self.assertTrue(next_result['document_written'])
            self.assertEqual(texts(self.files[self.path]), ['B'])

    def test_partial_crash_stays_blocked_and_is_never_automatically_restored(self):
        with ExitStack() as stack:
            self.memory(stack)
            # Ensure truncation to 4096 bytes produces genuinely partial content.
            self.files[self.path] = package(control(1, 'test', 'X' * 9000))
            stack.enter_context(patch.object(p.os, '_exit', side_effect=SimulatedCrash))
            with self.assertRaises(SimulatedCrash):
                p.inject('run', {'test': 'A'}, 'partial')
            damaged = self.files[self.path]
            self.changed.clear()
            self.assertEqual(p.recover('run')['status'], 'needs_review')
            self.assertEqual(self.files[self.path], damaged)
            self.assertFalse(self.changed)

    def test_manual_change_after_crash_is_preserved_and_marked_for_review(self):
        with ExitStack() as stack:
            self.memory(stack)
            stack.enter_context(patch.object(p.os, '_exit', side_effect=SimulatedCrash))
            with self.assertRaises(SimulatedCrash):
                p.inject('run', {'test': 'A'}, 'complete')
            manual = manual_edit(self.files[self.path], '>A<', '>MANUEL<')
            self.files[self.path] = manual
            self.changed.clear()
            self.assertEqual(p.recover('run')['status'], 'needs_review')
            self.assertEqual(self.files[self.path], manual)
            self.assertFalse(self.changed)

    def test_backup_tampering_stops_recovery(self):
        with ExitStack() as stack:
            self.memory(stack)
            stack.enter_context(patch.object(p.os, '_exit', side_effect=SimulatedCrash))
            with self.assertRaises(SimulatedCrash):
                p.inject('run', {'test': 'A'}, 'complete')
            self.files[ntpath.join(self.dirs[0], 'backup.docx')] = b'changed'
            self.changed.clear()
            self.assertEqual(p.recover('run')['status'], 'needs_review')
            self.assertFalse(self.changed)

    @override_settings(ENVIRONMENT='prod')
    def test_production_refused_before_any_access(self):
        with patch.object(p.smbclient, 'open_file') as opened:
            with self.assertRaises(CommandError):
                call_command('prototype_fiche_suivi', stdout=StringIO())
            with self.assertRaises(DocumentOutputError):
                p.base()
        opened.assert_not_called()

    def test_arbitrary_paths_cannot_be_used_as_run_ids(self):
        for run_id in ('../Dossier', r'\\nas\production', '', 'a' * 31):
            with self.subTest(run_id=run_id), self.assertRaises(DocumentOutputError):
                p.run_folder(run_id)
