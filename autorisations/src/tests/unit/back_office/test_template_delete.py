import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db.models.deletion import RestrictedError
from django.test import SimpleTestCase, RequestFactory, override_settings
from backoffice.views import documents


@override_settings(ENVIRONMENT='dev')
class TemplateDeleteTests(SimpleTestCase):
    def request(self, data=None):
        request=RequestFactory().get('/') if data is None else RequestFactory().post('/',data)
        request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        return request

    def invoke(self, request, changed=False, restricted=False):
        template=MagicMock(pk=6,nom='Modèle')
        if restricted:
            template.delete.side_effect=RestrictedError('réservation', restricted if isinstance(restricted,list) else [])
        local=[SimpleNamespace(pk=8,code='form.commune',libelle='Commune',source='FORMULAIRE'),
               SimpleNamespace(pk=9,code='texte',libelle='Texte',source='MANUELLE')]
        if changed:
            local.append(SimpleNamespace(pk=10,code='nouvelle',libelle='Nouvelle',source='MANUELLE'))
        with patch.object(documents.transaction,'atomic',return_value=nullcontext()), \
             patch.object(documents,'get_object_or_404',return_value=template), \
             patch.object(documents.DocumentTemplate.objects,'select_for_update'), \
             patch.object(documents.Balise.objects,'select_for_update') as locked, \
             patch.object(documents.Balise.objects,'filter') as remaining:
            locked.return_value.filter.return_value.order_by.return_value=local
            response=documents.supprimer(request,6)
        return response,template,locked,remaining

    def test_preview_lists_only_local_types_without_deleting(self):
        response,template,locked,_=self.invoke(self.request())
        payload=json.loads(response.content)
        self.assertEqual([b['type'] for b in payload['balises']],['Connue formulaire','À renseigner'])
        self.assertEqual(locked.return_value.filter.call_args.kwargs['source__in'],['FORMULAIRE','MANUELLE','CALCULEE'])
        template.delete.assert_not_called()

    def test_confirmed_delete_preserves_global_definitions(self):
        preview,*_=self.invoke(self.request())
        token=json.loads(preview.content)['confirmation']
        response,template,_,remaining=self.invoke(self.request({'confirmation':token}))
        self.assertEqual(response.status_code,200)
        template.delete.assert_called_once()
        remaining.return_value.exclude.return_value.update.assert_called_once_with(id_template=None)
        self.assertEqual(json.loads(response.content)['balises_supprimees'],2)

    def test_changed_list_requires_new_confirmation(self):
        preview,*_=self.invoke(self.request())
        response,template,*_=self.invoke(self.request({'confirmation':json.loads(preview.content)['confirmation']}),changed=True)
        self.assertEqual(response.status_code,409)
        template.delete.assert_not_called()

    def test_invalid_confirmation_never_deletes(self):
        response,template,*_=self.invoke(self.request({'confirmation':'invalide'}))
        self.assertEqual(response.status_code,409)
        template.delete.assert_not_called()

    def test_protected_history_returns_clear_error(self):
        preview,*_=self.invoke(self.request())
        response,*_=self.invoke(self.request({'confirmation':json.loads(preview.content)['confirmation']}),restricted=True)
        self.assertEqual(response.status_code,409)
        self.assertIn('Suppression bloquée',json.loads(response.content)['erreur'])

    def test_protected_reservation_includes_number_id_and_dossier_link(self):
        reservation=SimpleNamespace(pk='reservation-test',numero='2026-011',date=None,
            _meta=SimpleNamespace(label='autorisations.NumeroReservation',verbose_name='Numéro réservé'),
            id_dossier_id=7,id_dossier=SimpleNamespace(numero=29859769))
        preview,*_=self.invoke(self.request())
        with patch.object(documents,'reverse',return_value='/instruction/29859769/'):
            response,*_=self.invoke(self.request({'confirmation':json.loads(preview.content)['confirmation']}),restricted=[reservation])
        payload=json.loads(response.content)
        self.assertEqual(payload['total_references'],1)
        self.assertEqual(payload['references'][0]['numero'],'2026-011')
        self.assertEqual(payload['references'][0]['id'],'reservation-test')
        self.assertEqual(payload['references'][0]['url'],'/instruction/29859769/')

    def test_requires_admin_and_post_confirmation(self):
        request=self.request();request.user.is_superuser=False
        with self.assertRaises(PermissionDenied):documents.supprimer(request,6)
        request=RequestFactory().put('/');request.user=SimpleNamespace(is_authenticated=True,is_superuser=True)
        self.assertEqual(documents.supprimer(request,6).status_code,405)

    def test_reservation_delete_requires_signed_confirmation(self):
        response=documents.supprimer_reservation(self.request({'confirmation':'invalid'}),6,'reservation-test')
        self.assertEqual(response.status_code,409)

    def test_reservation_delete_checks_links_and_never_deletes_used_number(self):
        for used in (False,True):
            with self.subTest(used=used):
                token=documents.signing.dumps({'template':6,'reservation':'reservation-test'},salt='supprimer-reservation')
                reservation=MagicMock()
                generation=SimpleNamespace(pk=12,id_document=SimpleNamespace(titre='test.docx'),id_dossier=SimpleNamespace(numero=29859769))
                with patch.object(documents.transaction,'atomic',return_value=nullcontext()), \
                     patch.object(documents,'get_object_or_404',return_value=reservation), \
                     patch.object(documents.DocumentNumberReservation.objects,'select_for_update'), \
                     patch.object(documents.DocumentGeneration.objects,'filter') as linked:
                    linked.return_value.select_related.return_value=[generation] if used else []
                    response=documents.supprimer_reservation(self.request({'confirmation':token}),6,'reservation-test')
                self.assertEqual(response.status_code,409 if used else 200)
                if used:
                    reservation.delete.assert_not_called()
                    self.assertIn('test.docx',json.loads(response.content)['erreur'])
                else:
                    reservation.delete.assert_called_once()

    def test_reservation_delete_requires_admin(self):
        request=self.request({});request.user.is_superuser=False
        with self.assertRaises(PermissionDenied):
            documents.supprimer_reservation(request,6,'reservation-test')
