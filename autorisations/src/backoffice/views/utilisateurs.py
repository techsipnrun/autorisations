"""Gestion administrative des signatures personnelles."""
import logging
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse, HttpResponse, Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from autorisations.models.models_utilisateurs import Instructeur
from authent.signatures import signature_png

logger = logging.getLogger(__name__)


def verifier_acces(request):
    if not request.user.is_superuser:
        raise PermissionDenied('Cette interface est réservée aux administrateurs.')


@login_required
@never_cache
@require_GET
def catalogue(request):
    verifier_acces(request)
    users = []
    for row in Instructeur.objects.defer('signature_png').select_related('id_agent_autorisations').order_by('email', 'pk'):
        agent = row.id_agent_autorisations
        name = ' '.join(filter(None, [agent.prenom, agent.nom])) if agent else ''
        users.append({'id': row.pk, 'nom': name or row.email, 'email': row.email,
            'signature': bool(row.signature_modifiee_le),
            'date': row.signature_modifiee_le.isoformat() if row.signature_modifiee_le else None,
            'image_url': reverse('back_office_utilisateur_signature_image', args=[row.pk]),
            'edition_url': reverse('back_office_utilisateur_signature', args=[row.pk])})
    return JsonResponse({'utilisateurs': users})


@login_required
@never_cache
@require_GET
def image(request, utilisateur_id):
    verifier_acces(request)
    row = get_object_or_404(Instructeur, pk=utilisateur_id)
    if not row.signature_png:
        raise Http404
    response = HttpResponse(bytes(row.signature_png), content_type='image/png')
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Disposition'] = 'inline; filename="signature.png"'
    return response


@login_required
@never_cache
@require_POST
def enregistrer(request, utilisateur_id):
    verifier_acces(request)
    row = get_object_or_404(Instructeur, pk=utilisateur_id)
    action = request.POST.get('action')
    if action == 'supprimer':
        row.signature_png = None
        row.signature_modifiee_le = None
    elif action == 'enregistrer':
        try:
            data = signature_png(request.FILES.get('signature'))
        except ValidationError as exc:
            logger.warning('Signature refusée pour instructeur=%s : %s', row.pk, ' '.join(exc.messages))
            return JsonResponse({'erreur': ' '.join(exc.messages)}, status=400)
        row.signature_png = data
        row.signature_modifiee_le = timezone.now()
    else:
        return JsonResponse({'erreur': 'Action inconnue.'}, status=400)
    row.save(update_fields=['signature_png', 'signature_modifiee_le'])
    return JsonResponse({'ok': True})
