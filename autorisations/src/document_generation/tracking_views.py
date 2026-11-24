import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST, require_GET

from autorisations.models.models_generation import FicheSuivi
from .services.tracking_queue import enabled
from .services.tracking_cycle import can_replace_signed, replace_signed
from autorisations.models.models_instruction import Dossier

logger = logging.getLogger(__name__)


@login_required
@require_GET
def check_refresh(request, num_dossier):
    if not enabled():
        return JsonResponse({'active_docx': False})
    from .views import _dossier_context
    from .services.tracking_visit import active_docx, refresh_on_visit
    dossier = _dossier_context(request, num_dossier)
    fiche = FicheSuivi.objects.select_related('id_generation__id_document').filter(id_dossier=dossier).first()
    active = bool(fiche and not dossier.id_etape_dossier.est_archivage and active_docx(fiche))
    if active:
        refresh_on_visit(num_dossier)
    pending = bool(fiche and not fiche.id_generation_id and fiche.etat_cycle == 'actif'
                   and not dossier.id_etape_dossier.est_archivage)
    if pending:
        refresh_on_visit(num_dossier)
    payload = {'active_docx': active, 'pending': pending}
    if request.GET.get('block') == '1':
        from .services.tracking_display import tracking_context
        from django.template.loader import render_to_string
        payload['html'] = render_to_string('instruction/refacto/tracking_block.html',
            {'dossier': dossier, **tracking_context(dossier, request.user)}, request=request)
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
