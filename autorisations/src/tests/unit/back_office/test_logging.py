import logging
from types import SimpleNamespace
from unittest.mock import patch

from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, SimpleTestCase

from backoffice.logging import BackOfficeContextFilter, current_request
from backoffice.middleware import BackOfficeLoggingMiddleware


class BackOfficeLoggingTests(SimpleTestCase):
    def request(self, path='/back-office/documents/templates/15/enregistrer/'):
        request=RequestFactory().post(path, {'secret':'never log this'})
        request.user=SimpleNamespace(is_authenticated=True, pk=12, get_username=lambda:'lcalu')
        return request

    def record(self, level=logging.WARNING, name='document_generation.services.output'):
        return logging.LogRecord(name, level, '', 1, 'Erreur test', (), None)

    def test_context_enriches_service_errors_without_form_values(self):
        request=self.request()
        token=current_request.set(request)
        try:
            record=self.record()
            self.assertTrue(BackOfficeContextFilter().filter(record))
            self.assertEqual(record.bo_section,'Documents > Templates')
            self.assertEqual((record.bo_user,record.bo_user_id),('lcalu',12))
            self.assertNotIn('secret',record.__dict__)
            self.assertTrue(request._backoffice_error_logged)
        finally:
            current_request.reset(token)

    def test_info_and_unrelated_services_are_excluded(self):
        self.assertFalse(BackOfficeContextFilter().filter(self.record()))
        token=current_request.set(self.request())
        try:
            self.assertFalse(BackOfficeContextFilter().filter(self.record(logging.INFO,'backoffice.views.tags')))
        finally:
            current_request.reset(token)

    def test_anonymous_and_no_request_are_supported(self):
        request=self.request('/back-office/cartographie/source/')
        request.user=SimpleNamespace(is_authenticated=False)
        token=current_request.set(request)
        try:
            record=self.record()
            BackOfficeContextFilter().filter(record)
            self.assertEqual(record.bo_section,'Carto > Catalogue')
            self.assertEqual(record.bo_user,'anonyme')
        finally:
            current_request.reset(token)
        self.assertTrue(BackOfficeContextFilter().filter(self.record(name='backoffice.views.tags')))

    def test_success_does_not_log(self):
        with patch('backoffice.middleware.logger') as logger:
            BackOfficeLoggingMiddleware(lambda request:HttpResponse('OK'))(self.request())
            logger.log.assert_not_called()
        self.assertIsNone(current_request.get())

    def test_validation_failure_logs_warning_and_only_response_error(self):
        with patch('backoffice.middleware.logger') as logger:
            BackOfficeLoggingMiddleware(lambda request:JsonResponse({'erreur':'Source déjà utilisée.'},status=400))(self.request())
            self.assertEqual(logger.log.call_args.args[0],logging.WARNING)
            self.assertIn('Source déjà utilisée',logger.log.call_args.args[-1])
        self.assertIsNone(current_request.get())

    def test_previously_logged_exception_does_not_duplicate_response(self):
        def fail(request):
            BackOfficeContextFilter().filter(self.record(logging.ERROR))
            return HttpResponse(status=500)
        with patch('backoffice.middleware.logger') as logger:
            BackOfficeLoggingMiddleware(fail)(self.request())
            logger.log.assert_not_called()

    def test_uncaught_error_keeps_traceback_and_context_is_reset(self):
        def fail(request):
            raise RuntimeError('Test')
        with self.assertRaises(RuntimeError):
            BackOfficeLoggingMiddleware(fail)(self.request())
        self.assertIsNone(current_request.get())
        with patch('backoffice.middleware.logger') as logger:
            exception=RuntimeError('Test')
            BackOfficeLoggingMiddleware(fail).process_exception(self.request(),exception)
            self.assertEqual(logger.error.call_args.kwargs['exc_info'][1],exception)

    def test_log_view_lists_backoffice(self):
        from instruction.views.views import LOG_FILES
        self.assertEqual(LOG_FILES['BACKOFFICE'],'logs/backoffice.log')
