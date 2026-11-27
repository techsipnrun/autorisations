from datetime import date
from io import BytesIO
from zipfile import ZipFile

from django.test import SimpleTestCase
from lxml import etree

from document_generation.services.tracking_sdt import plan_update, read_package, NS, W, TrackingSdtError


def control(identity, tag, text='', extra='', placeholder=True):
    return (f'<w:sdt><w:sdtPr><w:id w:val="{identity}"/><w:tag w:val="{tag}"/>'
            '<w:lock w:val="sdtLocked"/>' + ('<w:showingPlcHdr/>' if placeholder else '') + extra +
            f'</w:sdtPr><w:sdtContent><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{text}</w:t>'
            '</w:r></w:p></w:sdtContent></w:sdt>')


def package(controls, header=''):
    output = BytesIO()
    with ZipFile(output, 'w') as z:
        z.writestr('word/document.xml', f'<w:document xmlns:w="{W}"><w:body>{controls}</w:body></w:document>')
        if header:
            z.writestr('word/header1.xml', f'<w:hdr xmlns:w="{W}">{header}</w:hdr>')
        z.writestr('word/styles.xml', b'unchanged styles')
        z.writestr('word/media/image1.png', b'unchanged image')
    return output.getvalue()


def texts(data, part='word/document.xml'):
    with ZipFile(BytesIO(data)) as z:
        return etree.fromstring(z.read(part)).xpath('//w:sdtContent//w:t/text()', namespaces=NS)


def manual_edit(data, old, new):
    output = BytesIO()
    with ZipFile(BytesIO(data)) as z, ZipFile(output, 'w') as target:
        for info in z.infolist():
            target.writestr(info, z.read(info.filename).replace(old.encode(), new.encode()))
    return output.getvalue()


class TrackingSdtTests(SimpleTestCase):
    def test_empty_incoming_preserves_placeholder_and_future_injection(self):
        for extra,text in [('', 'Choisir un avis'),('<w:date><w:dateFormat w:val="dd/MM/yyyy"/></w:date>', 'JJ/MM/AAAA')]:
            source=package(control(1,'test',text,extra=extra))
            plan=plan_update(source,{'test':None})
            self.assertIn(text, ''.join(texts(plan.data)))
            archive,trees=read_package(plan.data)
            self.assertIsNotNone(trees['word/document.xml'].find('.//w:showingPlcHdr',NS))
            archive.close()
            self.assertEqual(plan_update(plan.data,{'test':None},plan.fields).data,plan.data)
            value='2026-12-01' if extra else 'Favorable'
            filled=plan_update(plan.data,{'test':value},plan.fields)
            self.assertFalse(filled.fields['word/document.xml#1']['manual'])
            cleared=plan_update(filled.data,{'test':None},filled.fields)
            self.assertIn(text,''.join(texts(cleared.data)))

    def test_injected_text_is_black_without_theme_and_keeps_bold(self):
        source = control(1, 'test').replace('<w:b/>',
            '<w:b/><w:color w:val="808080" w:themeColor="text1" w:themeTint="99"/>')
        plan = plan_update(package(source), {'test': 'AGIDA'})
        archive, trees = read_package(plan.data)
        try:
            color = trees['word/document.xml'].find('.//w:rPr/w:color', NS)
            self.assertEqual(dict(color.attrib), {f'{{{W}}}val': '000000'})
            self.assertIsNotNone(trees['word/document.xml'].find('.//w:rPr/w:b', NS))
        finally:
            archive.close()

    def test_existing_automatic_value_becomes_black_but_manual_is_untouched(self):
        source = package(control(1, 'test', 'AGIDA', placeholder=False))
        fields = {'word/document.xml#1': {'tag': 'test', 'manual': False, 'last_injected': 'AGIDA'}}
        plan = plan_update(source, {'test': 'AGIDA'}, fields)
        self.assertNotEqual(plan.data, source)
        self.assertEqual(texts(plan.data), ['AGIDA'])
        fields['word/document.xml#1']['manual'] = True
        self.assertEqual(plan_update(source, {'test': 'AGIDA'}, fields).data, source)

    def test_cell_control_keeps_cell_formatting(self):
        source = control(1, 'dossier.equipe')
        source = source.replace('<w:sdtContent>', '<w:sdtContent><w:tc><w:tcPr><w:shd w:fill="AAAAAA"/><w:gridSpan w:val="2"/></w:tcPr>')
        source = source.replace('</w:sdtContent>', '</w:tc></w:sdtContent>')
        data = package('<w:tbl><w:tr>' + source + '</w:tr></w:tbl>')
        plan = plan_update(data, {'dossier.equipe': 'SAADD'})
        self.assertEqual(texts(plan.data), ['SAADD'])
        with ZipFile(BytesIO(plan.data)) as z:
            tree = etree.fromstring(z.read('word/document.xml'))
            self.assertEqual(tree.xpath('//w:tcPr/w:shd/@w:fill', namespaces=NS), ['AAAAAA'])
            self.assertEqual(tree.xpath('//w:tcPr/w:gridSpan/@w:val', namespaces=NS), ['2'])

    def test_multiline_text_roundtrips_without_losing_style(self):
        first = plan_update(package(control(1, 'test')), {'test': 'ligne 1\nligne 2\tfin'})
        second = plan_update(first.data, {'test': 'ligne 1\nligne 2\tfin'}, first.fields)
        self.assertEqual(first.data, second.data)
        self.assertEqual(second.events[0]['status'], 'unchanged')
        with ZipFile(BytesIO(first.data)) as z:
            self.assertIn(b'<w:br', z.read('word/document.xml'))
            self.assertIn(b'<w:tab', z.read('word/document.xml'))

    def test_first_injection_idempotence_and_untouched_parts(self):
        source = package(control(1, 'dossier.numero', 'Exemple'))
        plan = plan_update(source, {'dossier.numero': '123'})
        self.assertEqual(texts(plan.data), ['123'])
        with ZipFile(BytesIO(source)) as old, ZipFile(BytesIO(plan.data)) as new:
            self.assertEqual(old.read('word/styles.xml'), new.read('word/styles.xml'))
            self.assertEqual(old.read('word/media/image1.png'), new.read('word/media/image1.png'))
            xml = new.read('word/document.xml')
            self.assertIn(b'sdtLocked', xml)
            self.assertIn(b'<w:b', xml)
            self.assertNotIn(b'showingPlcHdr', xml)
        again = plan_update(plan.data, {'dossier.numero': '123'}, plan.fields)
        self.assertEqual(again.data, plan.data)
        self.assertEqual(again.events[0]['status'], 'unchanged')

    def test_repeated_tag_body_and_header_have_independent_states(self):
        source = package(control(1, 'dossier.numero') + control(2, 'dossier.numero'), control(1, 'dossier.numero'))
        first = plan_update(source, {'dossier.numero': '123'})
        # Use XML to target only body occurrence 1.
        output = BytesIO()
        with ZipFile(BytesIO(first.data)) as z, ZipFile(output, 'w') as dest:
            for info in z.infolist():
                content = z.read(info.filename)
                if info.filename == 'word/document.xml':
                    tree = etree.fromstring(content)
                    tree.xpath('//w:sdtContent//w:t', namespaces=NS)[0].text = 'MANUEL'
                    content = etree.tostring(tree)
                dest.writestr(info, content)
        second = plan_update(output.getvalue(), {'dossier.numero': '456'}, first.fields)
        self.assertEqual(texts(second.data), ['MANUEL', '456'])
        self.assertEqual(texts(second.data, 'word/header1.xml'), ['456'])
        self.assertEqual(len(second.fields), 3)

    def test_manual_empty_and_concordant_values_stay_manual(self):
        first = plan_update(package(control(1, 'test')), {'test': 'initial'})
        edited = manual_edit(first.data, '>initial<', '><')
        cleared = plan_update(edited, {'test': 'nouveau'}, first.fields)
        self.assertEqual(cleared.data, edited)
        self.assertTrue(next(iter(cleared.fields.values()))['manual'])
        first = plan_update(package(control(1, 'test')), {'test': 'initial'})
        edited = manual_edit(first.data, '>initial<', '>manuel<')
        matching = plan_update(edited, {'test': 'manuel'}, first.fields)
        following = plan_update(matching.data, {'test': 'autre'}, matching.fields)
        self.assertEqual(texts(following.data), ['manuel'])

    def test_prepopulated_first_control_and_missing_source_are_preserved(self):
        source = package(control(1, 'test', 'PREEXISTANT', placeholder=False))
        self.assertEqual(plan_update(source, {'test': 'AGIDA'}).data, source)
        absent = plan_update(source, {})
        self.assertEqual(absent.data, source)
        self.assertEqual(absent.events[0]['status'], 'source_unavailable')

    def test_date_updates_display_and_metadata_and_normalizes(self):
        extra = '<w:date><w:dateFormat w:val="dd/MM/yy"/><w:lid w:val="fr-FR"/></w:date>'
        first = plan_update(package(control(1, 'jour', 'JJ/MM/AA', extra)), {'jour': date(2026, 11, 23)})
        self.assertEqual(texts(first.data), ['23/11/26'])
        with ZipFile(BytesIO(first.data)) as z:
            self.assertIn(b'2026-11-23T00:00:00Z', z.read('word/document.xml'))
        second = plan_update(first.data, {'jour': date(2026, 11, 24)}, first.fields)
        self.assertEqual(texts(second.data), ['24/11/26'])
        invalid = manual_edit(second.data, '>24/11/26<', '>date inconnue<')
        result = plan_update(invalid, {'jour': date(2026, 11, 25)}, second.fields)
        self.assertEqual(result.data, invalid)
        self.assertEqual(result.events[0]['status'], 'invalid_value')

    def test_false_is_not_empty_and_combo_metadata_stays_consistent(self):
        extra = '<w:comboBox><w:listItem w:displayText="oui" w:value="YES"/><w:listItem w:displayText="non" w:value="NO"/></w:comboBox>'
        first = plan_update(package(control(1, 'boolean', 'oui/non', extra)), {'boolean': False})
        self.assertEqual(texts(first.data), ['non'])
        with ZipFile(BytesIO(first.data)) as z:
            self.assertIn(b'lastValue="NO"', z.read('word/document.xml'))
        second = plan_update(first.data, {'boolean': True}, first.fields)
        self.assertEqual(texts(second.data), ['oui'])

    def test_missing_renamed_duplicate_and_nested_controls_are_not_recreated(self):
        first = plan_update(package(control(1, 'test')), {'test': 'A'})
        removed = plan_update(package(''), {'test': 'B'}, first.fields)
        self.assertEqual(removed.events[0]['status'], 'missing_control')
        renamed = plan_update(package(control(1, 'autre')), {'autre': 'B'}, first.fields)
        self.assertEqual(renamed.events[0]['status'], 'renamed_control')
        duplicate = package(control(1, 'test') + control(1, 'test'))
        plan = plan_update(duplicate, {'test': 'B'})
        self.assertEqual(plan.data, duplicate)
        self.assertTrue(all(event['status'] == 'invalid_identity' for event in plan.events))
        nested = package(control(1, 'outer', control(2, 'inner')))
        plan = plan_update(nested, {'outer': 'A', 'inner': 'B'})
        self.assertEqual(plan.data, nested)

    def test_data_binding_and_revisions_are_preserved(self):
        for extra, text in [('<w:dataBinding w:xpath="/test"/>', 'texte'), ('', '<w:ins><w:r><w:t>texte</w:t></w:r></w:ins>')]:
            source = package(control(1, 'test', text, extra))
            result = plan_update(source, {'test': 'AGIDA'})
            self.assertEqual(result.data, source)
            self.assertEqual(result.events[0]['status'], 'unsupported_content')

    def test_invalid_package_rejected(self):
        with self.assertRaises(TrackingSdtError):
            read_package(b'not a docx')
