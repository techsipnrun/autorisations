from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings
from document_generation.services import tracking_global as service


class TrackingGlobalTests(SimpleTestCase):
    def test_feature_flag_is_independent_of_environment(self):
        from document_generation.services.tracking.queue import enabled
        for environment in ('dev', 'prod'):
            for flag in (True, False):
                with self.subTest(environment=environment, flag=flag), override_settings(ENVIRONMENT=environment, FICHE_SUIVI_ENABLED=flag):
                    self.assertIs(enabled(), flag)

    def test_disabled_never_queries_database(self):
        with patch.object(service, 'enabled', return_value=False), \
             patch.object(service.FicheSuiviSynchronisation, 'objects') as manager:
            service.refresh_global_on_visit()
            manager.assert_not_called()
            self.assertEqual(manager.mock_calls, [])

    def test_recent_or_reserved_pass_does_not_launch(self):
        with patch.object(service, 'enabled', return_value=True), \
             patch.object(service.FicheSuiviSynchronisation, 'objects') as manager, \
             patch.object(service, 'Thread') as thread:
            manager.filter.return_value.filter.return_value.filter.return_value.update.return_value = 0
            service.refresh_global_on_visit()
            thread.assert_not_called()

    def test_claim_launches_background_thread(self):
        with patch.object(service, 'enabled', return_value=True), \
             patch.object(service.FicheSuiviSynchronisation, 'objects') as manager, \
             patch.object(service, 'Thread') as thread:
            manager.filter.return_value.filter.return_value.filter.return_value.update.return_value = 1
            service.refresh_global_on_visit()
            thread.return_value.start.assert_called_once()

    def run_pass(self, reservations, owned=1):
        with patch.object(service, 'enabled', return_value=True), \
             patch.object(service, 'close_old_connections'), \
             patch.object(service.FicheSuiviSynchronisation, 'objects') as manager, \
             patch.object(service, 'reserve_next', side_effect=reservations) as reserve, \
             patch.object(service, 'release') as release, \
             patch('document_generation.services.tracking_worker.TrackingWorker') as worker:
            manager.filter.return_value.update.return_value = owned
            service.run_global('token')
            return reserve, release, worker

    def test_locked_fiche_does_not_stop_remaining_queue(self):
        reserve, release, worker = self.run_pass([(1, 'a'), (2, 'b'), None])
        self.assertEqual(worker.return_value.process.call_count, 2)
        self.assertEqual(reserve.call_args.kwargs['excluded'], [1, 2])
        release.assert_called_once_with('token')

    def test_lost_global_reservation_stops_processing(self):
        reserve, release, worker = self.run_pass([], owned=0)
        reserve.assert_not_called()
        worker.return_value.process.assert_not_called()
        release.assert_not_called()

    def test_interruption_records_error_without_marking_pass_complete(self):
        with patch.object(service, 'enabled', return_value=True), \
             patch.object(service, 'close_old_connections'), \
             patch.object(service.FicheSuiviSynchronisation, 'objects') as manager, \
             patch.object(service, 'reserve_next', side_effect=RuntimeError('BDD indisponible')), \
             patch.object(service, 'release') as release, \
             patch.object(service.logger, 'exception'):
            manager.filter.return_value.update.return_value = 1
            service.run_global('token')
            release.assert_called_once_with('token', error='BDD indisponible')

    def test_failed_pass_preserves_previous_completion_date(self):
        with patch.object(service.FicheSuiviSynchronisation, 'objects') as manager:
            service.release('token', error='Interruption')
            values = manager.filter.return_value.update.call_args.kwargs
            self.assertNotIn('derniere_execution', values)
            self.assertIsNone(values['reservation_token'])

    def test_global_check_on_any_authenticated_html_page(self):
        from document_generation.middleware import TrackingVisitMiddleware
        request = Mock(method='GET', resolver_match=None, user=Mock(is_authenticated=True), headers={})
        response = Mock(status_code=200)
        response.get.return_value = 'text/html; charset=utf-8'
        with patch('document_generation.middleware.refresh_global_on_visit') as refresh, \
             patch('document_generation.middleware.refresh_on_visit') as dossier:
            TrackingVisitMiddleware(lambda request: response)(request)
            refresh.assert_called_once()
            dossier.assert_not_called()

    def test_preinstruction_numero_triggers_individual_refresh(self):
        from document_generation.middleware import TrackingVisitMiddleware
        request = Mock(method='GET', resolver_match=Mock(kwargs={'numero':35688345}), user=Mock(is_authenticated=True), headers={})
        response = Mock(status_code=200)
        response.get.return_value = 'text/html; charset=utf-8'
        with patch('document_generation.middleware.refresh_global_on_visit'), patch('document_generation.middleware.refresh_on_visit') as refresh:
            TrackingVisitMiddleware(lambda request: response)(request)
            refresh.assert_called_once_with(35688345)
