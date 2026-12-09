from django.shortcuts import render
from django.shortcuts import redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse, Http404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_GET

from autorisations.models.models_utilisateurs import Instructeur
from .signatures import signature_png


def _instructeur(user):
    email = (user.email or '').strip()
    return Instructeur.objects.filter(email__iexact=email).first() if email else None


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def profil(request):
    instructeur = _instructeur(request.user)
    if request.method == 'POST':
        if instructeur is None:
            return HttpResponse('Aucun profil instructeur associé à votre compte.', status=403)
        action = request.POST.get('action')
        if action == 'supprimer':
            instructeur.signature_png = None
            instructeur.signature_modifiee_le = None
        elif action == 'enregistrer':
            try:
                instructeur.signature_png = signature_png(request.FILES.get('signature'))
            except ValidationError as exc:
                return render(request, 'authent/profil.html', {
                    'instructeur': instructeur, 'signature_presente': bool(instructeur.signature_modifiee_le),
                    'erreur': ' '.join(exc.messages)}, status=400)
            instructeur.signature_modifiee_le = timezone.now()
        else:
            return HttpResponse('Action inconnue.', status=400)
        instructeur.save(update_fields=['signature_png', 'signature_modifiee_le'])
        messages.success(request, 'Signature supprimée.' if action == 'supprimer' else 'Signature enregistrée.')
        return redirect('profil')
    return render(request, 'authent/profil.html', {'instructeur': instructeur,
        'signature_presente': bool(instructeur and instructeur.signature_modifiee_le)})


@login_required
@never_cache
@require_GET
def signature_image(request):
    instructeur = _instructeur(request.user)
    if instructeur is None or not instructeur.signature_png:
        raise Http404
    response = HttpResponse(bytes(instructeur.signature_png), content_type='image/png')
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Disposition'] = 'inline; filename="signature.png"'
    return response

