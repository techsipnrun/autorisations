from io import BytesIO
from types import SimpleNamespace as NS
from zipfile import ZipFile

from django.test import SimpleTestCase
from lxml import etree

from document_generation.services.tracking import sdt
from document_generation.services.tracking.analysis import analyze_tracking
from document_generation.services.tracking.editing import inventory, apply_edits
from tests.unit.admin.test_tracking_sdt import package, control
from tests.unit.admin.test_tracking_signing import sample, TrackingSigningTests


def grouped(data, group=True):
    result=BytesIO()
    with ZipFile(BytesIO(data)) as archive, ZipFile(result,'w') as destination:
        tree=etree.fromstring(archive.read('word/document.xml'))
        body=tree.find('w:body',sdt.NS)
        wrapper=etree.Element(sdt.q('sdt'));props=etree.SubElement(wrapper,sdt.q('sdtPr'))
        etree.SubElement(props,sdt.q('id')).set(sdt.q('val'),'90000')
        etree.SubElement(props,sdt.q('lock')).set(sdt.q('val'),'sdtLocked')
        if group:etree.SubElement(props,sdt.q('group'))
        content=etree.SubElement(wrapper,sdt.q('sdtContent'))
        for child in list(body):
            if child.tag!=sdt.q('sectPr'):content.append(child)
        body.insert(0,wrapper)
        for info in archive.infolist():
            destination.writestr(info,etree.tostring(tree) if info.filename=='word/document.xml' else archive.read(info.filename))
    return result.getvalue()


def group_properties(data):
    with ZipFile(BytesIO(data)) as archive:
        root=etree.fromstring(archive.read('word/document.xml'))
        return etree.tostring(root.find('w:body/w:sdt/w:sdtPr',sdt.NS))


class TrackingGroupTests(SimpleTestCase):
    def test_analysis_ignores_group_without_tag_but_reads_children(self):
        source=grouped(package(control(1,'libre.test','Indicatif')))
        report=analyze_tracking(NS(sources_suivi={'libre.test':{'origine':'MANUELLE'}}),source)
        self.assertTrue(report.valide,report.erreurs)
        self.assertEqual([item['tag'] for item in report.controles],['libre.test'])

    def test_automatic_update_and_manual_edit_keep_group_protection(self):
        source=grouped(package(control(1,'test','Indicatif')))
        plan=sdt.plan_update(source,{'test':'AGIDA'})
        self.assertEqual([event['status'] for event in plan.events],['injected'])
        self.assertEqual(group_properties(source),group_properties(plan.data))
        self.assertEqual([item['value'] for item in inventory(plan.data)],['AGIDA'])
        edited,state=apply_edits(plan.data,{'word/document.xml#1':'Manuel'},plan.fields)
        self.assertEqual(group_properties(source),group_properties(edited))
        self.assertEqual(sdt.plan_update(edited,{'test':'AUTRE'},state).data,edited)

    def test_other_nested_controls_are_still_rejected(self):
        source=grouped(package(control(1,'test','Indicatif')),group=False)
        plan=sdt.plan_update(source,{'test':'AGIDA'})
        self.assertEqual(plan.data,source)
        self.assertIn('unsupported_content',[event['status'] for event in plan.events])
        self.assertEqual(inventory(source),[])

    def test_signature_and_date_inside_group_keep_envelope(self):
        source=grouped(sample())
        updated,state=TrackingSigningTests().sign(source)
        self.assertEqual(group_properties(source),group_properties(updated))
        self.assertEqual(state['word/document.xml#100']['signature_role'],'instructeur')
        with ZipFile(BytesIO(updated)) as archive:
            tree=etree.fromstring(archive.read('word/document.xml'))
            self.assertEqual(len(tree.findall('w:body/w:sdt/w:sdtContent//w:sdt',sdt.NS)),4)
