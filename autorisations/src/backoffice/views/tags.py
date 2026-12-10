"""Catalogue partage des controles Word : sources AGIDA ou dates formulaire."""
import logging
import json

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, ProgrammingError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from autorisations.models.models_generation import DocumentTag, DocumentTagSourceChamp, DocumentTemplate
from autorisations.models.models_instruction import Champ, Demarche
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES
from document_generation.services.sources.form_dates import DESCRIPTION, field_ids
from document_generation.services.tracking.tag_sources import tag_mappings
from document_generation.services.sources.form_sources import validate_mapping, accepted_types
from document_generation.services.sources.form_location import FIELD_TYPES, DESCRIPTION as LOCATION_DESCRIPTION
from document_generation.services.sources.form_sectors import DESCRIPTION as SECTORS_DESCRIPTION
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
            rows.append({'id': tag.pk, 'code': tag.code, 'libelle': tag.libelle, 'obligatoire':tag.obligatoire,
                'source': tag.source, 'traitement': tag.traitement,
                'correspondances': tag_mappings(tag) if tag.source == 'FORMULAIRE' else [],
                'source_propriete': tag.source_propriete,
                'source_libelle': 'Saisie manuelle' if tag.source == 'MANUELLE' else ('Formulaire · Secteurs intersectés' if tag.traitement == 'secteurs_intersectes' else 'Formulaire · Localisation du projet' if tag.traitement == 'localisation' else 'Formulaire · Date ou période') if tag.source == 'FORMULAIRE' else info.label if info else 'Information AGIDA inconnue',
                'templates': [{'id': t.pk, 'nom': t.nom} for t in templates_utilisateurs(tag.code)]})
        return JsonResponse({'tags': rows,
            'demarches': [{'id': row.pk, 'nom': row.type} for row in Demarche.objects.order_by('type','pk')],
            'description_dates': DESCRIPTION, 'description_localisation': LOCATION_DESCRIPTION, 'description_secteurs': SECTORS_DESCRIPTION,
            'informations_agida': [
            {'code': code, 'nom': info.label, 'categorie': info.category, 'description': info.description}
            for code, info in AGIDA_PROPERTIES.items() if info.tag_compatible]})
    except (OperationalError, ProgrammingError):
        return JsonResponse({'erreur': 'Catalogue inaccessible : exécuter les scripts jusqu’à 0046 puis 0099_droits_role_django.sql.'}, status=503)


def correspondances_valides(raw, traitement='date_periode'):
    try:
        mappings = json.loads(raw)
    except (ValueError, TypeError):
        raise ValidationError('Les correspondances de démarches sont illisibles.') from None
    validate_mapping({'origine': 'FORMULAIRE', 'traitement': traitement, 'correspondances': mappings})
    ids = {field for item in mappings for key in ('debut_id', 'fin_id') for field in field_ids(item[key])}
    champs = Champ.objects.select_related('id_champ_type').in_bulk(ids)
    for item in mappings:
        for key in ('debut_id','fin_id'):
            for field in field_ids(item[key]):
                champ = champs.get(field)
                if not champ or champ.id_demarche_id != item['demarche_id']:
                    raise ValidationError('Chaque champ doit appartenir à la démarche sélectionnée.')
                if champ.id_champ_type.type not in accepted_types(traitement):
                    raise ValidationError('Ce type de champ est incompatible avec l’information du formulaire choisie.')
    return mappings


@login_required
@require_GET
def champs_dates(request, demarche_id):
    verifier_acces(request)
    get_object_or_404(Demarche, pk=demarche_id)
    traitement = request.GET.get('traitement', 'date_periode')
    if traitement not in ('date_periode', 'localisation', 'secteurs_intersectes'):
        return JsonResponse({'erreur': 'Information du formulaire inconnue.'}, status=400)
    rows = Champ.objects.filter(id_demarche_id=demarche_id,
        id_champ_type__type__in=accepted_types(traitement)).select_related('id_champ_type').order_by('nom','pk')
    return JsonResponse({'champs': [{'id': row.pk,'nom': row.nom,'type': row.id_champ_type.type} for row in rows]})


@login_required
@require_POST
def enregistrer(request, tag_id=None):
    verifier_acces(request)
    try:
        with transaction.atomic():
            tag = get_object_or_404(DocumentTag.objects.select_for_update(), pk=tag_id) if tag_id else DocumentTag()
            previous_source = tag.source
            # Le nom identifie un controle Word ; il ne se renomme pas implicitement.
            if not tag_id:
                tag.code = request.POST.get('code', '').strip()
            tag.libelle = request.POST.get('libelle', '').strip()
            tag.obligatoire = True if request.POST.get('obligatoire') == 'on' else None
            tag.source = request.POST.get('source', tag.source)
            tag.traitement = request.POST.get('traitement', 'date_periode') if tag.source == 'FORMULAIRE' else ''
            tag.source_propriete = (request.POST.get('source_propriete', '').strip() or None) if tag.source == 'AGIDA' else None
            mappings = correspondances_valides(request.POST.get('correspondances'), tag.traitement) if tag.source == 'FORMULAIRE' else []
            tag.full_clean()
            tag.save()
            if tag.source == 'FORMULAIRE' or previous_source == 'FORMULAIRE':
                DocumentTagSourceChamp.objects.filter(id_tag=tag).delete()
                for item in mappings:
                    for role in ('debut', 'fin'):
                        for field in field_ids(item[role + '_id']):
                            DocumentTagSourceChamp.objects.create(id_tag=tag, id_demarche_id=item['demarche_id'], id_champ_id=field, role=role)
            from document_generation.services.templates.verification import TemplateVerificationService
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
        return JsonResponse({'erreur': 'Catalogue inaccessible : vérifier les scripts jusqu’à 0046 et les droits 0099.'}, status=503)


@login_required
@require_POST
def obligation(request, tag_id):
    verifier_acces(request)
    value = request.POST.get('obligatoire')
    if value not in ('on', ''):
        return JsonResponse({'erreur':'Valeur obligatoire invalide.'}, status=400)
    try:
        with transaction.atomic():
            tag = get_object_or_404(DocumentTag.objects.select_for_update(), pk=tag_id)
            tag.obligatoire = True if value == 'on' else None
            tag.save(update_fields=['obligatoire'])
    except (OperationalError, ProgrammingError):
        return JsonResponse({'erreur':'Modification impossible : vérifiez le schéma 0046 et les droits 0099.'}, status=503)
    return JsonResponse({'obligatoire':tag.obligatoire})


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
            from document_generation.services.templates.verification import TemplateVerificationService
            for template in affected:
                TemplateVerificationService().verify(template.pk)
            logger.info('Tag supprime code=%s templates=%s', code, len(affected))
        return JsonResponse({'ok': True})
    except (OperationalError, ProgrammingError):
        logger.exception('Suppression de tag impossible id=%s', tag_id)
        return JsonResponse({'erreur': 'Catalogue inaccessible : vérifier les scripts jusqu’à 0046 et les droits 0099.'}, status=503)
