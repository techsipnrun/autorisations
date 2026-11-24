"""Catalogue partage des controles de contenu Word, sources AGIDA uniquement."""
import logging

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, ProgrammingError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from autorisations.models.models_generation import DocumentTag, DocumentTemplate
from document_generation.services.catalogue_sources import AGIDA_PROPERTIES
from .documents import verifier_acces

logger = logging.getLogger('document_generation.catalogue_tags')


def templates_utilisateurs(code):
    return [t for t in DocumentTemplate.objects.filter(usage='fiche_suivi').order_by('pk')
            if code in (t.sources_suivi or {}) or any(
                entry.get('code') == code for entry in (t.rapport_validation or {}).get('balises', []))]


@login_required
@require_GET
def catalogue(request):
    verifier_acces(request)
    try:
        rows = []
        for tag in DocumentTag.objects.all():
            info = AGIDA_PROPERTIES.get(tag.source_propriete)
            rows.append({'id': tag.pk, 'code': tag.code, 'libelle': tag.libelle,
                'source_propriete': tag.source_propriete,
                'source_libelle': info.label if info else 'Information AGIDA inconnue',
                'templates': [{'id': t.pk, 'nom': t.nom} for t in templates_utilisateurs(tag.code)]})
        return JsonResponse({'tags': rows, 'informations_agida': [
            {'code': code, 'nom': info.label, 'categorie': info.category, 'description': info.description}
            for code, info in AGIDA_PROPERTIES.items()]})
    except (OperationalError, ProgrammingError):
        return JsonResponse({'erreur': 'Catalogue inaccessible : executer 0037_catalogue_tags.sql puis 0099_droits_role_django.sql.'}, status=503)


@login_required
@require_POST
def enregistrer(request, tag_id=None):
    verifier_acces(request)
    try:
        with transaction.atomic():
            tag = get_object_or_404(DocumentTag.objects.select_for_update(), pk=tag_id) if tag_id else DocumentTag()
            # Le nom identifie un controle Word ; il ne se renomme pas implicitement.
            if not tag_id:
                tag.code = request.POST.get('code', '').strip()
            tag.libelle = request.POST.get('libelle', '').strip()
            tag.source_propriete = request.POST.get('source_propriete', '').strip()
            tag.full_clean()
            tag.save()
            from document_generation.services.verification import TemplateVerificationService
            affected = templates_utilisateurs(tag.code)
            for template in affected:
                TemplateVerificationService().verify(template.pk)
            logger.info('Tag enregistre id=%s code=%s templates=%s', tag.pk, tag.code, len(affected))
        return JsonResponse({'id': tag.pk}, status=200 if tag_id else 201)
    except ValidationError as exc:
        return JsonResponse({'erreur': ' '.join(exc.messages)}, status=400)
    except IntegrityError:
        return JsonResponse({'erreur': 'Ce nom de tag ou cette information AGIDA est deja utilise par un autre tag.'}, status=400)
    except (OperationalError, ProgrammingError):
        return JsonResponse({'erreur': 'Catalogue inaccessible : verifier le script 0037 et les droits.'}, status=503)


@login_required
@require_POST
def supprimer(request, tag_id):
    verifier_acces(request)
    try:
        with transaction.atomic():
            tag = get_object_or_404(DocumentTag.objects.select_for_update(), pk=tag_id)
            affected = templates_utilisateurs(tag.code)
            code = tag.code
            tag.delete()
            from document_generation.services.verification import TemplateVerificationService
            for template in affected:
                TemplateVerificationService().verify(template.pk)
            logger.info('Tag supprime code=%s templates=%s', code, len(affected))
        return JsonResponse({'ok': True})
    except (OperationalError, ProgrammingError):
        logger.exception('Suppression de tag impossible id=%s', tag_id)
        return JsonResponse({'erreur': 'Catalogue inaccessible : verifier le script 0037 et les droits.'}, status=503)
