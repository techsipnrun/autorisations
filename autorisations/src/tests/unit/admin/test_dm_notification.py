from types import SimpleNamespace
from unittest.mock import patch, Mock
from django.test import SimpleTestCase, RequestFactory
from django.contrib.messages.storage.fallback import FallbackStorage
from instruction.views import views


class DmNotificationTests(SimpleTestCase):
    def request(self):
        request = RequestFactory().post('/notification/', {
            'dossier_path':'/preinstruction/declaration_manifestations/42/',
            'agents[]':['12'], 'sujet':'Test', 'body':'Message'})
        request.user = Mock(is_authenticated=True, email='agent@example.test')
        request.user.get_full_name.return_value = 'Agent Test'
        request.session = {}
        request._messages = FallbackStorage(request)
        return request

    def test_denied_dm_notification_does_not_send(self):
        with patch.object(views, 'get_object_or_404', return_value=SimpleNamespace(numero_dossier_declaration_manifestations=42)), \
             patch('instruction.utils.dm.user_est_autorise_a_agir_reception_manif_sportive', return_value=False), \
             patch.object(views, 'envoi_mail') as send:
            self.assertEqual(views.notifier_agents_dossier(self.request(), 1, dm=True).status_code, 403)
            send.assert_not_called()

    def test_dm_notification_is_recorded_on_dm(self):
        dossier = SimpleNamespace(numero_dossier_declaration_manifestations=42)
        with patch.object(views, 'get_object_or_404', return_value=dossier), \
             patch('instruction.utils.dm.user_est_autorise_a_agir_reception_manif_sportive', return_value=True), \
             patch.object(views, 'resoudre_destinataires_notification', side_effect=[['recipient@example.test'], []]), \
             patch.object(views.Instructeur, 'objects') as people, \
             patch.object(views.AgentAutorisations, 'objects'), \
             patch.object(views, 'compute_dedupe_key', return_value='key'), \
             patch('notifications.service.create_EmailOutbox_DM', return_value=SimpleNamespace(id=7)) as create, \
             patch.object(views, 'create_EmailOutbox') as create_dn, \
             patch.object(views, 'envoi_mail', return_value=(True, None)):
            people.select_related.return_value.filter.return_value.first.return_value = None
            response = views.notifier_agents_dossier(self.request(), 1, dm=True)
            self.assertEqual(response.status_code, 200)
            self.assertIs(create.call_args.args[5], dossier)
            self.assertEqual(create.call_args.args[4]['numero_dossier'], 42)
            create_dn.assert_not_called()
