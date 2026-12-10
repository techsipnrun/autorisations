from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import RequestFactory, SimpleTestCase, override_settings

from autorisations.models.models_generation import DocumentTag, DocumentTemplate
from backoffice.views import tags


@override_settings(ENVIRONMENT='dev')
class TagsTests(SimpleTestCase):
    def request(self, method='get', data=None):
        request = getattr(RequestFactory(), method)('/', data or {})
        request.user = SimpleNamespace(is_authenticated=True, is_superuser=True)
        return request

    def test_non_admin_is_rejected_before_database(self):
        request = self.request()
        request.user.is_superuser = False
        with self.assertRaises(PermissionDenied):
            tags.catalogue(request)

    def test_tag_accepts_only_existing_agida_sources(self):
        self.assertIsNone(DocumentTag().obligatoire)
        self.assertTrue(DocumentTag._meta.get_field('source_propriete').unique)
        tag = DocumentTag(code='dossier.custom', libelle='Numero', source_propriete='dossier.numero')
        tag.clean()
        tag.source_propriete = 'form.test'
        with self.assertRaises(ValidationError):
            tag.clean()
        tag.source_propriete = 'dossier.numero'
        tag.code = 'avec espace'
        with self.assertRaises(ValidationError):
            tag.clean()

    def test_unused_tag_deletes_without_reanalysis(self):
        tag=SimpleNamespace(code='test.louis',delete=lambda:None)
        with patch.object(tags.transaction,'atomic',return_value=nullcontext()), \
             patch.object(DocumentTag,'objects'), \
             patch.object(tags,'get_object_or_404',return_value=tag), \
             patch.object(tags,'templates_utilisateurs',return_value=[]), \
             patch('document_generation.services.verification.TemplateVerificationService.verify') as verify:
            response=tags.supprimer(self.request('post'),13)
        self.assertEqual(response.status_code,200)
        verify.assert_not_called()

    def test_card_chip_changes_only_obligation_and_unchecking_restores_null(self):
        for value, expected in [('on',True),('',None)]:
            with self.subTest(value=value):
                tag=DocumentTag(id=2,code='date.reception',libelle='Réception',source_propriete='date.reception_dossier')
                with patch.object(tags.transaction,'atomic',return_value=nullcontext()), \
                     patch.object(DocumentTag,'objects'),patch.object(tags,'get_object_or_404',return_value=tag), \
                     patch.object(tag,'save') as save:
                    response=tags.obligation(self.request('post',{'obligatoire':value}),2)
                self.assertEqual(response.status_code,200)
                self.assertIs(tag.obligatoire,expected)
                self.assertEqual(tag.code,'date.reception')
                self.assertEqual(tag.libelle,'Réception')
                save.assert_called_once_with(update_fields=['obligatoire'])

    def test_chip_refuses_non_admin_before_database(self):
        request=self.request('post',{'obligatoire':'on'});request.user.is_superuser=False
        with patch.object(tags,'get_object_or_404') as get:
            with self.assertRaises(PermissionDenied):tags.obligation(request,2)
            get.assert_not_called()

    def test_usage_includes_unknown_detected_tags_and_cached_mappings(self):
        a = SimpleNamespace(sources_suivi={'test': 'dossier.numero'}, rapport_validation=None)
        b = SimpleNamespace(sources_suivi={}, rapport_validation={'balises': [{'code': 'test'}]})
        c = SimpleNamespace(sources_suivi={}, rapport_validation=None)
        with patch.object(DocumentTemplate, 'objects') as manager:
            manager.filter.return_value.order_by.return_value = [a,b,c]
            self.assertEqual(tags.templates_utilisateurs('test'), [a,b])

    def test_edit_preserves_identity_and_reanalyses_all_users(self):
        tag = DocumentTag(id=2, code='test', libelle='Old', source_propriete='dossier.numero')
        affected = [SimpleNamespace(pk=15), SimpleNamespace(pk=16)]
        with patch.object(tags.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(tags, 'get_object_or_404', return_value=tag), \
             patch.object(DocumentTag, 'objects'), patch.object(tag, 'full_clean'), \
             patch.object(tag, 'save'), patch.object(tags, 'templates_utilisateurs', return_value=affected), \
             patch('document_generation.services.verification.TemplateVerificationService.verify') as verify:
            response=tags.enregistrer(self.request('post', {'code':'renamed', 'libelle':'New',
                'source_propriete':'dossier.emplacement','obligatoire':'on'}), tag_id=2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tag.code, 'test')
        self.assertIs(tag.obligatoire, True)
        self.assertEqual(tag.source_propriete, 'dossier.emplacement')
        self.assertEqual([call.args[0] for call in verify.call_args_list], [15,16])

    def test_verification_uses_shared_sources_without_docxtpl_links(self):
        from document_generation.services.verification import TemplateVerificationService
        from document_generation.services.tracking_analysis import TrackingReport
        template=DocumentTemplate(id=15, usage='fiche_suivi', sources_suivi={'old':'dossier.numero'})
        report=TrackingReport(balises=[{'code':'new','statut':'CONNUE'}], analyse_complete=True)
        with patch('document_generation.services.verification.transaction.atomic', return_value=nullcontext()), \
             patch.object(DocumentTemplate.objects,'select_for_update') as manager, \
             patch('document_generation.services.tracking.tag_sources.catalogue_sources',return_value={'new':'dossier.numero'}), \
             patch('document_generation.services.tracking_analysis.analyze_tracking',return_value=report) as analyze, \
             patch('document_generation.services.verification.TemplateBalise.objects') as links, \
             patch('document_generation.services.verification.Balise.objects') as balises, \
             patch.object(template,'save'):
            manager.return_value.get.return_value=template
            TemplateVerificationService().verify(15)
        self.assertEqual(template.sources_suivi, {'new':'dossier.numero'})
        self.assertEqual(analyze.call_args.kwargs['sources'], {'new':'dossier.numero'})
        balises.filter.assert_not_called()
        self.assertEqual(links.update_or_create.call_args.kwargs['defaults'], {'id_balise_id':None})
