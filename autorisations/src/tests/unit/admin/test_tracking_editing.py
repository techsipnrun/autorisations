from io import BytesIO
from zipfile import ZipFile
from unittest.mock import patch, MagicMock
from contextlib import nullcontext
from types import SimpleNamespace as NS

from django.test import SimpleTestCase

from document_generation.services.tracking.editing import inventory, apply_edits, edit_document
from document_generation.services.tracking.sdt import plan_update
from document_generation.services.tracking.storage import TrackingReviewError
from tests.unit.admin.test_tracking_sdt import package, control, texts


class TrackingEditingTests(SimpleTestCase):
    def test_edit_snapshot_uses_catalogue_label_instead_of_word_tag(self):
        from autorisations.models.models_generation import FicheSuivi, DocumentTag
        source=package(control(1,'test','Valeur',placeholder=False))
        row=NS(id_dossier=NS(id_etape_dossier=NS(est_archivage=False)),etat_cycle='actif',
            id_document_signe_id=None,id_generation_id=1,operation_en_cours={},operation_cycle={},
            id_generation=NS(id_document=NS(titre='test.docx',emplacement='Work/')),
            template_snapshot={'document_relative':'Work/test.docx'},controles={})
        storage=MagicMock();storage.exclusive.return_value=nullcontext(BytesIO(source))
        with patch('document_generation.services.tracking.cycle.cycle_lock',return_value=nullcontext()), \
             patch.object(FicheSuivi.objects,'select_related') as query, \
             patch.object(DocumentTag.objects,'filter') as tags:
            query.return_value.get.return_value=row
            tags.return_value.values_list.return_value=[('test','Commentaire du projet',True)]
            result=edit_document(1,storage=storage)
        self.assertEqual(result['controls'][0]['label'],'Commentaire du projet')
        self.assertTrue(result['controls'][0]['required'])

    def test_manual_edit_preserves_theme_color_but_automatic_fill_is_black(self):
        from lxml import etree
        from document_generation.services.tracking import sdt
        source = package(control(1, 'test', 'Ancien', placeholder=False).replace(
            '<w:b/>', '<w:b/><w:color w:val="4472C4" w:themeColor="accent1"/>'))
        updated, state = apply_edits(source, {'word/document.xml#1': 'Manuel'}, {})
        with ZipFile(BytesIO(updated)) as archive:
            color = etree.fromstring(archive.read('word/document.xml')).find('.//w:color', sdt.NS)
            self.assertEqual(color.get(sdt.q('themeColor')), 'accent1')
            self.assertEqual(color.get(sdt.q('val')), '4472C4')
        self.assertEqual(plan_update(updated, {'test': 'AGIDA'}, state).data, updated)
        automatic_source = package(control(1, 'test', 'Indicatif').replace(
            '<w:b/>', '<w:b/><w:color w:val="4472C4" w:themeColor="accent1"/>'))
        automatic = plan_update(automatic_source, {'test': 'AGIDA'})
        with ZipFile(BytesIO(automatic.data)) as archive:
            color = etree.fromstring(archive.read('word/document.xml')).find('.//w:color', sdt.NS)
            self.assertEqual(dict(color.attrib), {sdt.q('val'): '000000'})

    def test_only_clicked_occurrence_changes_and_stays_manual(self):
        original = package(control(1, 'test', 'Ancien', placeholder=False),
                           header=control(1, 'test', 'Autre', placeholder=False))
        updated, state = apply_edits(original, {'word/document.xml#1': 'Texte\nmanuel'}, {})
        self.assertIn('manuel', ''.join(texts(updated)))
        self.assertEqual(texts(updated, 'word/header1.xml'), ['Autre'])
        self.assertTrue(state['word/document.xml#1']['manual'])
        synced = plan_update(updated, {'test': 'AGIDA'}, state)
        self.assertIn('manuel', ''.join(texts(synced.data)))
        with ZipFile(BytesIO(original)) as a, ZipFile(BytesIO(updated)) as b:
            self.assertEqual(a.read('word/styles.xml'), b.read('word/styles.xml'))
            self.assertEqual(a.read('word/media/image1.png'), b.read('word/media/image1.png'))
            self.assertIn(b'<w:b', b.read('word/document.xml'))

    def test_empty_manual_control_keeps_placeholder_and_is_not_refilled(self):
        source = package(control(1, 'test', 'Ancien', placeholder=False))
        updated, state = apply_edits(source, {'word/document.xml#1': ''}, {})
        self.assertEqual(inventory(updated)[0]['value'], '')
        self.assertEqual(inventory(updated)[0]['placeholder'], '')
        self.assertEqual(plan_update(updated, {'test': 'AGIDA'}, state).data, updated)

    def test_custom_placeholder_is_exposed_without_becoming_a_value(self):
        item = inventory(package(control(1, 'libre.controle_police',
            'oui/non [justifier la demande du contrôle]')))[0]
        self.assertEqual(item['value'], '')
        self.assertEqual(item['placeholder'], 'oui/non [justifier la demande du contrôle]')

    def test_date_and_choice_validation(self):
        source = package(control(1, 'date', 'JJ/MM/AA', extra='<w:date><w:dateFormat w:val="dd/MM/yy"/></w:date>') +
                         control(2, 'choix', 'Choisir', extra='<w:dropDownList><w:listItem w:displayText="Oui" w:value="yes"/><w:listItem w:displayText="Non" w:value="no"/></w:dropDownList>'))
        updated, _ = apply_edits(source, {'word/document.xml#1': '2026-12-08', 'word/document.xml#2': 'Oui'}, {})
        self.assertEqual([i['value'] for i in inventory(updated)], ['2026-12-08', 'Oui'])
        self.assertEqual(inventory(updated)[0]['date_format'], 'dd/MM/yy')
        self.assertIn('08/12/26', ''.join(texts(updated)))
        for changes in ({'word/document.xml#1': 'wrong'}, {'word/document.xml#2': 'Invalid'}, {'word/document.xml#9': 'X'}):
            with self.assertRaises(TrackingReviewError):
                apply_edits(source, changes, {})

    def test_choice_placeholder_is_not_an_editable_choice(self):
        source = package(control(1, 'choix', 'Choisissez un élément.', extra=
            '<w:dropDownList><w:listItem w:displayText="Choisissez un élément." w:value=""/>'
            '<w:listItem w:displayText="Autorisation" w:value="Autorisation"/></w:dropDownList>'))
        self.assertEqual(inventory(source)[0]['choices'], ['Autorisation'])
        with self.assertRaises(TrackingReviewError):
            apply_edits(source, {'word/document.xml#1': 'Choisissez un élément.'}, {})

    def test_content_locked_and_duplicate_ids_not_editable(self):
        locked = control(1, 'test').replace('sdtLocked', 'contentLocked')
        self.assertEqual(inventory(package(locked)), [])
        self.assertEqual(inventory(package(control(1, 'test') + control(1, 'test'))), [])

    def test_busy_file_and_stale_version_never_write(self):
        from autorisations.models.models_generation import FicheSuivi
        row = NS(id_dossier=NS(id_etape_dossier=NS(est_archivage=False)), etat_cycle='actif',
                 id_document_signe_id=None, id_generation_id=1, operation_en_cours={}, operation_cycle={},
                 id_generation=NS(id_document=NS(titre='test.docx', emplacement='Work/')),
                 template_snapshot={'document_relative':'Work/test.docx'})
        storage=MagicMock()
        with patch('document_generation.services.tracking.cycle.cycle_lock', return_value=nullcontext()), \
             patch.object(FicheSuivi.objects, 'select_related') as query:
            query.return_value.get.return_value=row
            storage.exclusive.side_effect=PermissionError('Word')
            with self.assertRaises(PermissionError):
                edit_document(1,storage=storage)
            storage.checkpoint.assert_not_called()
            storage.exclusive.side_effect=None
            storage.exclusive.return_value=nullcontext(BytesIO(package(control(1,'test'))))
            with self.assertRaises(TrackingReviewError):
                edit_document(1,version='stale',generation=1,changes={'word/document.xml#1':'X'},storage=storage)
            storage.checkpoint.assert_not_called()

    def test_write_failure_keeps_recoverable_journal_and_manual_state(self):
        from autorisations.models.models_generation import FicheSuivi
        from document_generation.services.tracking.storage import TrackingStorage, digest
        original=package(control(1, 'test', 'Ancien', placeholder=False))
        row = NS(id_dossier=NS(id_etape_dossier=NS(est_archivage=False)), etat_cycle='actif',
                 id_document_signe_id=None, id_generation_id=1, operation_en_cours={}, operation_cycle={},
                 id_generation=NS(id_document=NS(titre='test.docx', emplacement='Work/')),
                 template_snapshot={'document_relative':'Work/test.docx'}, controles={},
                 revision_demandee=3, save=MagicMock())
        storage=MagicMock()
        storage.exclusive.return_value=nullcontext(BytesIO(original))
        storage.checkpoint.side_effect=lambda *args: TrackingStorage.checkpoint(None,*args)
        with patch('document_generation.services.tracking.cycle.cycle_lock', return_value=nullcontext()), \
             patch('django.db.transaction.atomic', return_value=nullcontext()), \
             patch.object(FicheSuivi.objects, 'select_related') as query, \
             patch.object(FicheSuivi.objects, 'select_for_update') as locked, \
             patch('document_generation.services.tracking.editing.write_verified', side_effect=OSError('Interrupted')):
            query.return_value.get.return_value=row
            locked.return_value.get.return_value=row
            with self.assertRaises(OSError):
                edit_document(1,version=digest(original),generation=1,changes={'word/document.xml#1':'Manuel'},storage=storage)
        self.assertEqual(row.statut,FicheSuivi.Statut.EN_ATTENTE)
        self.assertEqual(row.revision_demandee,4)
        self.assertEqual(row.operation_en_cours['kind'],'update')
        self.assertTrue(row.operation_en_cours['fields_after']['word/document.xml#1']['manual'])

    def test_waiting_save_merges_only_when_selected_values_are_unchanged(self):
        from autorisations.models.models_generation import FicheSuivi
        from document_generation.services.tracking.storage import TrackingStorage
        for original_value, generation, accepted in [('Ancien', 1, True), ('Autre', 1, False), ('Ancien', 2, False)]:
            with self.subTest(original_value=original_value, generation=generation):
                row = NS(id_dossier=NS(id_etape_dossier=NS(est_archivage=False)), etat_cycle='actif',
                    id_document_signe_id=None, id_generation_id=1, operation_en_cours={}, operation_cycle={},
                    id_generation=NS(id_document=NS(titre='test.docx', emplacement='Work/')),
                    template_snapshot={'document_relative':'Work/test.docx'}, controles={},
                    revision_demandee=3, save=MagicMock())
                storage = MagicMock()
                storage.exclusive.return_value = nullcontext(BytesIO(package(control(1, 'test', 'Ancien', placeholder=False))))
                storage.checkpoint.side_effect = lambda *args: TrackingStorage.checkpoint(None, *args)
                with patch('document_generation.services.tracking.cycle.cycle_lock', return_value=nullcontext()), \
                     patch('django.db.transaction.atomic', return_value=nullcontext()), \
                     patch.object(FicheSuivi.objects, 'select_related') as query, \
                     patch.object(FicheSuivi.objects, 'select_for_update') as locked, \
                     patch('document_generation.services.tracking.editing.write_verified', side_effect=OSError('Stop before NAS write')):
                    query.return_value.get.return_value = locked.return_value.get.return_value = row
                    with self.assertRaises(OSError if accepted else TrackingReviewError):
                        edit_document(1, version='before-sync', generation=generation,
                            changes={'word/document.xml#1':'Manuel'},
                            original_values={'word/document.xml#1':original_value}, storage=storage)
                self.assertEqual(storage.checkpoint.called, accepted)


class TrackingEditingViewTests(SimpleTestCase):
    def test_feature_flag_and_dossier_permission_checked_before_nas(self):
        from django.test import RequestFactory
        from django.http import Http404
        from django.core.exceptions import PermissionDenied
        from document_generation.tracking_views import edit_controls
        request=RequestFactory().post('/edit',data='{"action":"open"}',content_type='application/json')
        request.user=NS(is_authenticated=True)
        with patch('document_generation.tracking_views.enabled',return_value=False), \
             patch('document_generation.services.tracking.editing.edit_document') as edit:
            with self.assertRaises(Http404):
                edit_controls(request,123)
            edit.assert_not_called()
        with patch('document_generation.tracking_views.enabled',return_value=True), \
             patch('document_generation.views._dossier_context',side_effect=PermissionDenied), \
             patch('document_generation.services.tracking.editing.edit_document') as edit:
            with self.assertRaises(PermissionDenied):
                edit_controls(request,123)
            edit.assert_not_called()
