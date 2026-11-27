from document_generation.services.tracking.visit import refresh_on_visit
from document_generation.services.tracking.global_sync import refresh_global_on_visit


class TrackingVisitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, 'resolver_match', None)
        numero = (match.kwargs.get('num_dossier') or match.kwargs.get('numero')) if match else None
        if (request.method == 'GET' and response.status_code == 200
                and getattr(getattr(request, 'user', None), 'is_authenticated', False)
                and response.get('Content-Type', '').startswith('text/html')
                and request.headers.get('X-Requested-With') != 'XMLHttpRequest'):
            if numero:
                refresh_on_visit(numero)
            refresh_global_on_visit()
        return response
