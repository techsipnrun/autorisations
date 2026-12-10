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
@require_POST
def sign_tracking(request, num_dossier):
    if not enabled():
        raise Http404
    from .views import _dossier_context
    from .services.tracking.signing import sign_document, signer_for
    from .services.tracking.storage import TrackingReviewError
    dossier = _dossier_context(request, num_dossier)
    fiche = get_object_or_404(FicheSuivi, id_dossier=dossier)
    signer_for(dossier, request.user, request.POST.get('role'))
    try:
        result = sign_document(fiche.pk, request.user, request.POST.get('role'))
    except PermissionDenied:
        raise
    except TrackingReviewError as exc:
        return JsonResponse({'error': str(exc)}, status=409)
    except Exception as exc:
        locked = getattr(exc, 'ntstatus', None) == 0xC0000043
        if not locked:
            logger.exception('Signature de fiche impossible dossier=%s', num_dossier)
        return JsonResponse({'error': 'Fermez la fiche dans Word, puis réessayez de signer.' if locked else
            'Signature non confirmée. Réessayez après la reprise de la fiche ; aucune écriture forcée sur le NAS.'}, status=423 if locked else 503)
    logger.info('Fiche signée dossier=%s rôle=%s user=%s', num_dossier, request.POST.get('role'), request.user.pk)
    response = JsonResponse(result)
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
@require_POST
def edit_controls(request, num_dossier):
    if not enabled():
        raise Http404
    import json
    from .views import _dossier_context
    from .services.tracking.editing import edit_document
    from .services.tracking.storage import TrackingReviewError, TrackingBusyError
    dossier = _dossier_context(request, num_dossier)
    fiche = get_object_or_404(FicheSuivi, id_dossier=dossier)
    try:
        if len(request.body) > 1024 * 1024:
            raise TrackingReviewError('Saisie trop volumineuse.')
        payload = json.loads(request.body)
        if not isinstance(payload, dict) or payload.get('action') not in ('open', 'check', 'save'):
            raise TrackingReviewError('Requête invalide.')
        if payload['action'] == 'save' and not isinstance(payload.get('changes'), dict):
            raise TrackingReviewError('Saisies invalides.')
        result = edit_document(fiche.pk, **({'read_only':payload['action']=='open'} if payload['action'] in ('open','check') else {
            'version': payload.get('version'), 'generation': payload.get('generation'), 'changes': payload['changes'],
            'original_values': payload.get('original_values')}))
    except TrackingBusyError as exc:
        return JsonResponse({'error': str(exc), 'code': 'tracking_busy'}, status=409)
    except (ValueError, TrackingReviewError) as exc:
        return JsonResponse({'error': str(exc)}, status=409)
    except Exception as exc:
        locked = getattr(exc, 'ntstatus', None) == 0xC0000043
        if not locked:
            logger.exception('Édition fiche impossible dossier=%s', num_dossier)
        return JsonResponse({'error': 'Le document est ouvert dans Word ou verrouillé par un autre accès. Fermez-le pour modifier des champs.' if locked else
            'Le document est momentanément indisponible. Vos saisies restent à l’écran ; réessayez ultérieurement.'}, status=423 if locked else 503)
    if payload['action'] == 'save':
        logger.info('Contrôles modifiés manuellement dossier=%s user=%s champs=%s', num_dossier, request.user.pk, len(payload['changes']))
    response = JsonResponse(result)
    response['Cache-Control'] = 'private, no-store'
    return response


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
    fiche = FicheSuivi.objects.filter(id_dossier=dossier).first()
    if dossier.id_etape_dossier.est_archivage and (fiche is None or not fiche.id_document_signe_id):
        from .views import _dossier_context
        from .services.tracking.cycle import validate_signed_upload, prepare_signature, confirm_signature
        from .services.tracking.configuration import choose_template
        from django.db import transaction
        from .services.tracking.storage import TrackingReviewError
        dossier = _dossier_context(request, num_dossier)
        try:
            pdf = validate_signed_upload(request.FILES.get('fiche_suivi_signee'))
            if fiche is None:
                template = choose_template(dossier)
                if template is None:
                    raise TrackingReviewError('Aucun modèle de fiche de suivi n’est configuré pour ce dossier.')
                fiche, _ = FicheSuivi.objects.get_or_create(id_dossier=dossier, defaults={'id_template':template})
            token = prepare_signature(fiche.pk, pdf, archived=True)
            with transaction.atomic():
                Dossier.objects.select_for_update().get(pk=dossier.pk)
                confirm_signature(fiche.pk, token, user=request.user, archived=True)
        except Exception:
            logger.exception('Dépôt fiche archivée impossible dossier=%s', dossier.numero)
            messages.error(request, 'Le dépôt n’a pas pu être confirmé. Vérifiez le PDF et réessayez avec le même fichier. Aucun fichier existant n’est écrasé.')
        else:
            messages.success(request, 'La fiche de suivi PDF signée a été ajoutée au dossier.')
        return redirect('instruction_dossier', num_dossier=num_dossier)
    if fiche is None:
        raise Http404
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
