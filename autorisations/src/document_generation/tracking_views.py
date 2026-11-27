import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST, require_GET

from autorisations.models.models_generation import FicheSuivi
from document_generation.services.tracking.queue import enabled
from document_generation.services.tracking.cycle import can_replace_signed, replace_signed
from autorisations.models.models_instruction import Dossier

logger = logging.getLogger(__name__)


@login_required
@require_GET
def check_refresh(request, num_dossier):
    if not enabled():
        return JsonResponse({'active_docx': False})
    from .views import _dossier_context
    from document_generation.services.tracking.visit import active_docx, refresh_on_visit
    dossier = _dossier_context(request, num_dossier)
    fiche = FicheSuivi.objects.select_related('id_generation__id_document').filter(id_dossier=dossier).first()
    active = bool(fiche and not dossier.id_etape_dossier.est_archivage and active_docx(fiche))
    from document_generation.services.tracking.availability import file_state
    availability=file_state(fiche) if fiche else 'pending'
    if active and availability=='available':
        refresh_on_visit(num_dossier)
    pending = bool(fiche and not fiche.id_generation_id and fiche.etat_cycle == 'actif'
                   and not dossier.id_etape_dossier.est_archivage)
    if pending:
        refresh_on_visit(num_dossier)
    payload = {'active_docx': active, 'pending': pending, 'availability': availability, 'version': fiche.empreinte_fichier if fiche else ''}
    if request.GET.get('block') == '1':
        from document_generation.services.tracking.display import tracking_context
        from django.template.loader import render_to_string
        payload['html'] = render_to_string('instruction/refacto/tracking_block.html',
            {'dossier': dossier, **tracking_context(dossier, request.user), 'fiche_suivi_availability': availability, 'fiche_suivi_can_recreate': active and availability=='missing'}, request=request)
    response = JsonResponse(payload)
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
@require_POST
def replace_pdf(request, num_dossier):
    if not enabled():
        raise Http404
    dossier = get_object_or_404(Dossier, numero=num_dossier)
    fiche = get_object_or_404(FicheSuivi, id_dossier=dossier)
    if not can_replace_signed(fiche, request.user):
        raise PermissionDenied
    try:
        replace_signed(fiche.pk, request.FILES.get('fiche_suivi_signee'), request.user)
    except PermissionDenied:
        raise
    except Exception:
        logger.exception('Remplacement fiche signée impossible dossier=%s', dossier.numero)
        messages.error(request, 'Le remplacement n’a pas pu être confirmé. Fermez le PDF s’il est ouvert, '
                       'puis réessayez avec le même fichier. Les fichiers existants sont conservés.')
    else:
        messages.success(request, 'Fiche de suivi remplacée. Le précédent PDF est conservé dans Work.')
    return redirect('instruction_dossier', num_dossier=num_dossier)


@login_required
@require_POST
def recreate_docx(request, num_dossier):
    if not enabled():
        raise Http404
    from .views import _dossier_context
    from document_generation.services.tracking.availability import recreate_missing
    from document_generation.services.tracking.storage import TrackingReviewError
    from document_generation.services.tracking.visit import launch
    dossier=_dossier_context(request,num_dossier)
    fiche=get_object_or_404(FicheSuivi,id_dossier=dossier)
    try:
        recreate_missing(fiche.pk)
    except TrackingReviewError as exc:
        return JsonResponse({'erreur':str(exc)},status=409)
    except Exception:
        logger.exception('Recreation de fiche impossible dossier=%s',num_dossier)
        return JsonResponse({'erreur':'Recreation impossible. Aucune ecriture forcee sur le NAS.'},status=503)
    launch(num_dossier)
    return JsonResponse({'ok':True})
