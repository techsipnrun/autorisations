from contextlib import nullcontext
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import patch, MagicMock
from zipfile import ZipFile

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, RequestFactory
from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Inches
from lxml import etree
from PIL import Image

from document_generation.services.tracking import sdt
from document_generation.services.tracking.signing import apply_signature, signer_for, picture_signature_roles, signature_context, R, A, WP
from document_generation.services.tracking.editing import inventory, edit_document
from document_generation.services.tracking.storage import TrackingReviewError, TrackingStorage, digest
from document_generation.services.tracking.analysis import analyze_tracking
from tests.unit.admin.test_tracking_sdt import control


def png(size, color):
    result = BytesIO()
    Image.new('RGBA', size, color).save(result, format='PNG')
    return result.getvalue()


def sample():
    document = Document()
    document.add_picture(BytesIO(png((20, 20), 'red')), width=Inches(.5))
    for i, role in enumerate(('instructeur', 'valideur')):
        paragraph = document.add_paragraph()
        run = paragraph.add_run()
        run.add_picture(BytesIO(png((100, 50), 'white')), width=Inches(2), height=Inches(1))
        element = OxmlElement('w:sdt'); props = OxmlElement('w:sdtPr')
        for name, value in [('id', str(100 + i)), ('tag', 'signature.' + role), ('lock', 'sdtLocked')]:
            child = OxmlElement('w:' + name); child.set(sdt.q('val'), value); props.append(child)
        props.append(OxmlElement('w:picture')); props.append(OxmlElement('w:showingPlcHdr'))
        content = OxmlElement('w:sdtContent'); content.append(run._r)
        element.extend([props, content]); paragraph._p.append(element)
        date_xml = control(200 + i, 'date.signature_' + role, 'JJ/MM/AA',
            extra='<w:date><w:dateFormat w:val="dd/MM/yy"/></w:date>')
        wrapper = etree.fromstring(('<w:p xmlns:w="' + sdt.W + '">' + date_xml + '</w:p>').encode())
        document._element.body.insert(len(document._element.body) - 1, wrapper)
    result = BytesIO(); document.save(result)
    return result.getvalue()


class TrackingSigningTests(SimpleTestCase):
    def test_return_to_instruction_clears_both_signatures_and_dates_only(self):
        from document_generation.services.tracking.signing import clear_signatures
        data, state = self.sign()
        data, state = self.sign(data, role='valideur', fields=state)
        state['manual-note'] = {'tag':'libre.commentaire_instructeur', 'manual':True}
        cleared, fields = clear_signatures(data, state)
        manually_signed, _ = clear_signatures(data, {})
        self.assertEqual(picture_signature_roles(manually_signed), set())
        with ZipFile(BytesIO(data)) as original, ZipFile(BytesIO(cleared)) as result:
            for name in original.namelist():
                if name.startswith('word/media/'):
                    self.assertEqual(original.read(name), result.read(name))
        self.assertEqual(picture_signature_roles(cleared), set())
        self.assertEqual(fields, {'manual-note': state['manual-note']})
        archive, trees = sdt.read_package(cleared)
        with archive:
            for tree in trees.values():
                for control in tree.findall('.//w:sdt', sdt.NS):
                    tag = control.find('w:sdtPr/w:tag', sdt.NS).get(sdt.q('val'))
                    if tag in sdt.SIGNATURE_DATE_TAGS:
                        self.assertEqual(sdt.content_text(control.find('w:sdtContent', sdt.NS)), '')
                        self.assertNotIn(sdt.q('fullDate'), control.find('w:sdtPr/w:date', sdt.NS).attrib)
        signed_again, _ = self.sign(cleared, fields=fields)
        self.assertEqual(picture_signature_roles(signed_again), {'instructeur'})

    def test_signature_added_in_word_is_displayed_without_inventing_an_author(self):
        updated, _ = self.sign()
        self.assertEqual(picture_signature_roles(sample()), set())
        self.assertEqual(picture_signature_roles(updated), {'instructeur'})
        fiche = NS(controles={}, id_dossier=NS(pk=1))
        with patch('document_generation.services.tracking.signing.signer_for', side_effect=PermissionDenied):
            rows = signature_context(fiche, None, picture_signature_roles(updated))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['signe'])
        self.assertEqual(rows[0]['nom'], 'ajoutée dans Word')
        self.assertFalse(rows[0]['peut_signer'])

    def sign(self, data=None, role='instructeur', fields=None):
        return apply_signature(data or sample(), png((300, 60), (0, 0, 0, 180)), role, fields or {},
            user_id=9, instructeur_id=12, name='Louis Calu', instant=datetime(2026, 12, 9, 12, tzinfo=timezone.utc))

    def test_picture_and_date_are_written_together_without_touching_other_images(self):
        source = sample(); updated, state = self.sign(source)
        with ZipFile(BytesIO(source)) as before, ZipFile(BytesIO(updated)) as after:
            for name in before.namelist():
                if name.startswith('word/media/'):
                    self.assertEqual(before.read(name), after.read(name))
            tree = etree.fromstring(after.read('word/document.xml'))
            picture = tree.xpath('//w:sdt[w:sdtPr/w:tag/@w:val="signature.instructeur"]', namespaces=sdt.NS)[0]
            self.assertIsNone(picture.find('w:sdtPr/w:showingPlcHdr', sdt.NS))
            extent = picture.find('.//{' + WP + '}extent')
            self.assertAlmostEqual(int(extent.get('cx')) / int(extent.get('cy')), 5)
            self.assertIn('09/12/26', ''.join(tree.xpath('//w:t/text()', namespaces=sdt.NS)))
            self.assertEqual(len([n for n in after.namelist() if '/signature_' in n]), 1)
            self.assertEqual(state['word/document.xml#100']['signed_by_user_id'], 9)
            self.assertTrue(state['word/document.xml#200']['manual'])
        # python-docx relit l'archive et ses relations apres insertion.
        self.assertEqual(len(Document(BytesIO(updated)).inline_shapes), 1)  # logo hors SDT
        self.assertEqual(inventory(updated), [])  # dates et images non editables a la main

    def test_both_roles_can_sign_once_and_auto_sync_preserves_them(self):
        first, state = self.sign()
        second, state = self.sign(first, 'valideur', state)
        with self.assertRaises(TrackingReviewError):
            self.sign(second, fields=state)
        plan = sdt.plan_update(second, {}, state, manual_tags=sdt.SIGNATURE_TAGS | sdt.SIGNATURE_DATE_TAGS)
        self.assertEqual(plan.data, second)
        self.assertEqual(plan.fields, state)

    def test_missing_or_duplicate_date_never_produces_a_partial_signature(self):
        source = sample()
        with ZipFile(BytesIO(source)) as archive:
            result = BytesIO()
            with ZipFile(result, 'w') as destination:
                for info in archive.infolist():
                    data = archive.read(info.filename)
                    if info.filename == 'word/document.xml':
                        data = data.replace(b'date.signature_instructeur', b'other.date')
                    destination.writestr(info, data)
        with self.assertRaises(TrackingReviewError):
            self.sign(result.getvalue())

    def test_existing_date_does_not_block_empty_picture_and_is_replaced(self):
        source = sample()
        with ZipFile(BytesIO(source)) as archive:
            tree = etree.fromstring(archive.read('word/document.xml'))
            date_control = tree.xpath('//w:sdt[w:sdtPr/w:tag/@w:val="date.signature_instructeur"]', namespaces=sdt.NS)[0]
            date_control.find('.//w:t', sdt.NS).text = '01/01/20'
            props = date_control.find('w:sdtPr', sdt.NS)
            props.remove(props.find('w:showingPlcHdr', sdt.NS))
            result = BytesIO()
            with ZipFile(result, 'w') as destination:
                for info in archive.infolist():
                    destination.writestr(info, etree.tostring(tree) if info.filename == 'word/document.xml' else archive.read(info.filename))
        updated, state = self.sign(result.getvalue(), fields={'word/document.xml#200': {
            'tag':'date.signature_instructeur', 'manual':True, 'signature_role':'instructeur', 'signed_at':'2020-01-01'}})
        with ZipFile(BytesIO(updated)) as archive:
            text = archive.read('word/document.xml')
            self.assertIn(b'09/12/26', text)
            self.assertNotIn(b'01/01/20', text)
        self.assertEqual(state['word/document.xml#200']['signed_by_user_id'], 9)

    def test_image_added_in_word_without_database_trace_cannot_be_overwritten(self):
        updated, _ = self.sign()
        with self.assertRaises(TrackingReviewError):
            self.sign(updated, fields={})

    def test_only_empty_date_of_a_manual_word_signature_is_editable(self):
        from document_generation.services.tracking.editing import apply_edits
        updated, state = self.sign()
        with ZipFile(BytesIO(updated)) as archive:
            tree = etree.fromstring(archive.read('word/document.xml'))
            date_control = tree.xpath('//w:sdt[w:sdtPr/w:tag/@w:val="date.signature_instructeur"]', namespaces=sdt.NS)[0]
            date_control.find('.//w:t', sdt.NS).text='JJ/MM/AA'
            props=date_control.find('w:sdtPr',sdt.NS)
            etree.SubElement(props,sdt.q('showingPlcHdr'))
            result=BytesIO()
            with ZipFile(result,'w') as destination:
                for info in archive.infolist():
                    destination.writestr(info,etree.tostring(tree) if info.filename=='word/document.xml' else archive.read(info.filename))
        manual=result.getvalue()
        controls=inventory(manual,{})
        self.assertEqual([item['tag'] for item in controls],['date.signature_instructeur'])
        fixed, fields=apply_edits(manual,{'word/document.xml#200':'2026-12-10'}, {})
        with ZipFile(BytesIO(fixed)) as archive:self.assertIn(b'10/12/26',archive.read('word/document.xml'))
        self.assertEqual(inventory(fixed,fields),[])
        # L'image apposee depuis AGIDA garde sa date protegee, meme effacee ensuite dans Word.
        self.assertEqual(inventory(manual,state),[])
        with self.assertRaises(TrackingReviewError):
            apply_edits(manual,{'word/document.xml#201':'2026-12-10'}, {})

    def test_analysis_accepts_reserved_image_and_manual_date_controls(self):
        tags = sdt.SIGNATURE_TAGS | sdt.SIGNATURE_DATE_TAGS
        template = NS(sources_suivi={tag: {'origine': 'MANUELLE'} for tag in tags})
        report = analyze_tracking(template, sample())
        self.assertEqual(report.erreurs, [])
        self.assertEqual({row['type'] for row in report.controles}, {'DATE', 'IMAGE'})

    def test_only_assigned_role_is_allowed_even_for_superuser(self):
        from document_generation.services.tracking import signing
        user = NS(is_authenticated=True, is_superuser=True, email='user@example.org', _instruction_group_names_cache=set())
        with patch.object(signing.Instructeur.objects, 'filter') as people, \
             patch.object(signing.DossierInstructeur.objects, 'filter') as assigned:
            signer = NS(pk=12); people.return_value.first.return_value = signer
            assigned.return_value.exists.return_value = False
            with self.assertRaises(PermissionDenied):
                signer_for(NS(pk=1), user, 'instructeur')
            assigned.return_value.exists.return_value = True
            self.assertIs(signer_for(NS(pk=1), user, 'instructeur'), signer)
        with self.assertRaises(PermissionDenied):
            signer_for(NS(pk=1), user, 'admin')

    def test_shortcut_only_applies_in_current_cycle_for_any_demarche(self):
        from document_generation.services.tracking.signing import raccourci_signature
        from autorisations.models.models_instruction import DossierAction
        dossier=NS(id_demarche=NS(type='Demarche de test'),id_groupeinstructeur=NS(nom='Autre groupe'),
            id_etape_dossier=NS(etape='En attente de signature'))
        cases=[(['Prêt à la signature','Passage en instruction'],True),
            (['Prêt à la signature','Validé avant signature'],False),
            (['Repassage en instruction','Prêt à la signature'],False),([],False)]
        for actions, expected in cases:
            with self.subTest(actions=actions), patch.object(DossierAction.objects,'filter') as query:
                query.return_value.order_by.return_value.values_list.return_value=actions
                self.assertIs(raccourci_signature(dossier),expected)
        dossier.id_etape_dossier.etape='En instruction'
        with patch.object(DossierAction.objects,'filter') as query:
            self.assertFalse(raccourci_signature(dossier));query.assert_not_called()

    def test_assigned_instructor_can_sign_validator_slot_only_for_shortcut(self):
        from document_generation.services.tracking import signing
        user=NS(is_authenticated=True,email='user@example.org',_instruction_group_names_cache=set())
        with patch.object(signing.Instructeur.objects,'filter') as people, \
             patch.object(signing.DossierValideur.objects,'filter') as validators, \
             patch.object(signing.DossierInstructeur.objects,'filter') as instructors, \
             patch.object(signing,'raccourci_signature',return_value=True) as shortcut:
            signer=NS(pk=12);people.return_value.first.return_value=signer
            validators.return_value.exists.return_value=False
            instructors.return_value.exists.return_value=True
            self.assertIs(signer_for(NS(pk=1),user,'valideur'),signer)
            shortcut.return_value=False
            with self.assertRaises(PermissionDenied):signer_for(NS(pk=1),user,'valideur')
            shortcut.return_value=True;instructors.return_value.exists.return_value=False
            with self.assertRaises(PermissionDenied):signer_for(NS(pk=1),user,'valideur')

    def test_interrupted_nas_write_keeps_signature_trace_in_recovery_journal(self):
        from autorisations.models.models_generation import FicheSuivi
        source = sample()
        row = NS(id_dossier=NS(id_etape_dossier=NS(est_archivage=False)), etat_cycle='actif',
            id_document_signe_id=None, id_generation_id=1, operation_en_cours={}, operation_cycle={},
            id_generation=NS(id_document=NS(titre='test.docx', emplacement='Work/')),
            template_snapshot={'document_relative':'Work/test.docx'}, controles={}, revision_demandee=3, save=MagicMock())
        storage = MagicMock(); storage.exclusive.return_value = nullcontext(BytesIO(source))
        storage.checkpoint.side_effect = lambda *args: TrackingStorage.checkpoint(None, *args)
        with patch('document_generation.services.tracking.cycle.cycle_lock', return_value=nullcontext()), \
             patch('django.db.transaction.atomic', return_value=nullcontext()), \
             patch.object(FicheSuivi.objects, 'select_related') as query, \
             patch.object(FicheSuivi.objects, 'select_for_update') as locked, \
             patch('document_generation.services.tracking.editing.write_verified', side_effect=OSError('Interrupted')):
            query.return_value.get.return_value = locked.return_value.get.return_value = row
            with self.assertRaises(OSError):
                edit_document(1, storage=storage, transform=lambda data, row: self.sign(data))
        self.assertEqual(row.operation_en_cours['fields_before'], {})
        self.assertEqual(row.operation_en_cours['fields_after']['word/document.xml#100']['signed_by_user_id'], 9)
        self.assertEqual(row.controles, {})

    def test_feature_flag_blocks_signature_endpoint(self):
        from django.http import Http404
        from document_generation.tracking_views import sign_tracking
        request = RequestFactory().post('/sign', {'role': 'instructeur'})
        request.user = NS(is_authenticated=True)
        with patch('document_generation.tracking_views.enabled', return_value=False), self.assertRaises(Http404):
            sign_tracking(request, 34865338)
