from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import patch, Mock

from PIL import Image
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, RequestFactory
from django.http import HttpResponse

from authent.signatures import signature_png
from authent import views


def image_file(mode='RGBA', color=(0, 0, 0, 0), fmt='PNG', size=(160, 60)):
    image = Image.new(mode, size, color)
    if mode == 'RGBA':
        image.putpixel((20, 20), (10, 20, 30, 255))
    image.info['secret'] = 'metadata'
    data = BytesIO()
    image.save(data, format=fmt)
    return SimpleUploadedFile('signature.png', data.getvalue(), content_type='image/png')


class ProfileSignatureTests(SimpleTestCase):
    def test_transparent_png_is_cleaned_and_keeps_dimensions(self):
        result = signature_png(image_file())
        with Image.open(BytesIO(result)) as image:
            self.assertEqual(image.size, (160, 60))
            self.assertEqual(image.mode, 'RGBA')
            self.assertEqual(image.getpixel((20, 20)), (10, 20, 30, 255))
            self.assertNotIn('secret', image.info)

    def test_invalid_images_are_rejected(self):
        invalid = [None, image_file('RGB', 'white'), image_file('RGB', 'white', 'JPEG'),
            image_file(size=(2001, 60)), SimpleUploadedFile('fake.png', b'not png')]
        for upload in invalid:
            with self.subTest(upload=upload), self.assertRaises(ValidationError):
                signature_png(upload)
        transparent = BytesIO()
        Image.new('RGBA', (10, 10), (0, 0, 0, 0)).save(transparent, format='PNG')
        with self.assertRaises(ValidationError):
            signature_png(SimpleUploadedFile('empty.png', transparent.getvalue()))

    def request(self, method='get', data=None):
        request = getattr(RequestFactory(), method)('/profil/', data or {})
        request.user = NS(is_authenticated=True, email='me@example.org')
        return request

    def test_signature_endpoint_only_uses_connected_identity_and_is_private(self):
        request = self.request()
        with patch.object(views.Instructeur.objects, 'filter') as query:
            query.return_value.first.return_value = NS(signature_png=b'png')
            response = views.signature_image(request)
            query.assert_called_once_with(email__iexact='me@example.org')
        self.assertEqual(response.content, b'png')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_upload_and_deletion_cannot_target_another_person(self):
        for action in ('enregistrer', 'supprimer'):
            request = self.request('post', {'action': action, 'instructeur_id': 999})
            person = Mock(signature_png=b'old', signature_modifiee_le=None)
            with patch.object(views, '_instructeur', return_value=person) as identity, \
                 patch.object(views, 'signature_png', return_value=b'new'), \
                 patch.object(views.messages, 'success'):
                response = views.profil(request)
            identity.assert_called_once_with(request.user)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(person.signature_png, b'new' if action == 'enregistrer' else None)
            person.save.assert_called_once()

    def test_failed_validation_does_not_replace_existing_signature(self):
        request = self.request('post', {'action': 'enregistrer'})
        person = Mock(signature_png=b'old', signature_modifiee_le=None)
        with patch.object(views, '_instructeur', return_value=person), \
             patch.object(views, 'render', return_value=HttpResponse(status=400)):
            response = views.profil(request)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(person.signature_png, b'old')
        person.save.assert_not_called()

    def test_profile_requires_authentication_and_instructor_for_write(self):
        request = self.request('post', {'action': 'supprimer'})
        with patch.object(views, '_instructeur', return_value=None):
            self.assertEqual(views.profil(request).status_code, 403)
        request.user.is_authenticated = False
        self.assertEqual(views.profil(request).status_code, 302)
