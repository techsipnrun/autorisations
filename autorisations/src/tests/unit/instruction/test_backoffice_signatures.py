from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, RequestFactory
from backoffice.views import utilisateurs as views
from backoffice.logging import rubrique


class BackofficeSignatureTests(SimpleTestCase):
    def request(self, method='get', data=None, admin=True):
        request = getattr(RequestFactory(), method)('/back-office/utilisateurs/7/signature/', data or {})
        request.user = NS(is_authenticated=True, is_superuser=admin)
        return request

    def test_all_endpoints_require_administrator_before_database_access(self):
        for view, method, args in [(views.catalogue,'get',()), (views.image,'get',(7,)), (views.enregistrer,'post',(7,))]:
            with self.subTest(view=view), self.assertRaises(PermissionDenied):
                view(self.request(method, admin=False), *args)

    def test_admin_can_replace_and_delete_target_signature(self):
        for action in ('enregistrer','supprimer'):
            row = Mock(signature_png=b'old',signature_modifiee_le=None)
            with patch.object(views,'get_object_or_404',return_value=row) as lookup, \
                 patch.object(views,'signature_png',return_value=b'new'):
                response=views.enregistrer(self.request('post',{'action':action}),7)
            self.assertEqual(response.status_code,200)
            lookup.assert_called_once_with(views.Instructeur,pk=7)
            self.assertEqual(row.signature_png,b'new' if action=='enregistrer' else None)
            row.save.assert_called_once_with(update_fields=['signature_png','signature_modifiee_le'])

    def test_invalid_upload_keeps_old_signature(self):
        row=Mock(signature_png=b'old')
        with patch.object(views,'get_object_or_404',return_value=row), \
             patch.object(views,'signature_png',side_effect=ValidationError('PNG invalide')), \
             patch.object(views.logger,'warning') as log:
            response=views.enregistrer(self.request('post',{'action':'enregistrer'}),7)
        self.assertEqual(response.status_code,400)
        self.assertEqual(row.signature_png,b'old')
        row.save.assert_not_called()
        log.assert_called_once()

    def test_admin_image_is_private_and_not_cached(self):
        with patch.object(views,'get_object_or_404',return_value=NS(signature_png=b'png')):
            response=views.image(self.request(),7)
        self.assertEqual(response.content,b'png')
        self.assertIn('no-store',response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'],'nosniff')

    def test_catalogue_defers_image_bytes(self):
        row=NS(pk=7,email='user@example.org',id_agent_autorisations=NS(prenom='Louis',nom='Calu'),signature_modifiee_le=None)
        with patch.object(views.Instructeur.objects,'defer') as query:
            query.return_value.select_related.return_value.order_by.return_value=[row]
            response=views.catalogue(self.request())
        query.assert_called_once_with('signature_png')
        self.assertContains(response,'Louis Calu')
        self.assertContains(response,'image_url')

    def test_errors_are_classified_in_users_section(self):
        self.assertEqual(rubrique(self.request()),'Utilisateurs > Signatures')
