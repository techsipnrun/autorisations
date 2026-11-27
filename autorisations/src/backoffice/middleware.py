import logging
import json

from .logging import current_request

logger = logging.getLogger('backoffice.requests')


class BackOfficeLoggingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith('/back-office/'):
            return self.get_response(request)
        token = current_request.set(request)
        try:
            response = self.get_response(request)
            level = logging.ERROR if response.status_code >= 500 else logging.WARNING
            if response.status_code >= 400 and getattr(request, '_backoffice_logged_level', 0) < level:
                detail = ''
                if not response.streaming and response.get('Content-Type', '').startswith('application/json'):
                    try:
                        data = json.loads(response.content)
                        if isinstance(data, dict):
                            message = data.get('erreur') or data.get('error')
                            if isinstance(message, str):
                                detail = ' — ' + ' '.join(message.split())[:500]
                    except (ValueError, UnicodeError):
                        pass
                logger.log(level, 'Requête en échec : HTTP %s (route=%s)%s',
                           response.status_code, getattr(getattr(request, 'resolver_match', None), 'url_name', '-'), detail)
            return response
        finally:
            current_request.reset(token)

    def process_exception(self, request, exception):
        if request.path.startswith('/back-office/') and getattr(request, '_backoffice_logged_level', 0) < logging.ERROR:
            logger.error('Erreur inattendue du back-office : %s', type(exception).__name__,
                         exc_info=(type(exception), exception, exception.__traceback__))
