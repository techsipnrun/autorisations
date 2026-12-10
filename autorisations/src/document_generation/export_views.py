"""Éligibilité, confirmation et suivi non bloquant des exports de fiches."""
import json
import logging

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from autorisations.models.models_generation import FicheSuivi
from .services.tracking import pdf_export
from .services.tracking.queue import enabled
from .services.tracking.storage import TrackingReviewError
from .views import _dossier_context

logger = logging.getLogger(__name__)


@login_required
@require_http_methods(['GET', 'POST'])
def export_pdf(request, num_dossier):
    if not enabled():
        raise Http404
    dossier = _dossier_context(request, num_dossier)
    fiche = get_object_or_404(FicheSuivi, id_dossier=dossier)
    try:
        if request.method == 'POST':
            if len(request.body) > 4096:
                raise TrackingReviewError('Confirmation invalide.')
            payload = json.loads(request.body)
            if not isinstance(payload, dict) or payload.get('confirmed') is not True:
                raise TrackingReviewError('Confirmez l’export avant de le lancer.')
            job = pdf_export.enqueue(fiche.pk, request.user, generation=payload.get('generation'),
                version=payload.get('version'), count=payload.get('count'))
            response = JsonResponse({'job':pdf_export.job_payload(job)}, status=202)
        else:
            response = JsonResponse(pdf_export.status(fiche.pk))
    except PermissionDenied:
        raise
    except (ValueError, TrackingReviewError) as exc:
        response = JsonResponse({'error':str(exc)}, status=409)
    except DatabaseError:
        logger.exception('Schéma export PDF indisponible dossier=%s', num_dossier)
        response = JsonResponse({'error':'L’export PDF n’est pas encore disponible. Contactez l’administrateur.'}, status=503)
    except Exception as exc:
        locked = getattr(exc, 'ntstatus', None) == 0xC0000043
        if not locked:
            logger.exception('Préparation export PDF impossible dossier=%s', num_dossier)
        response = JsonResponse({'error':'Fermez la fiche dans Word avant de l’exporter.' if locked else
            'La fiche est momentanément inaccessible. Réessayez dans quelques instants.'}, status=423 if locked else 503)
    response['Cache-Control'] = 'private, no-store'
    return response
