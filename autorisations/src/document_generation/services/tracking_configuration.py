"""Configuration SDT branchée sur le catalogue contrôlé d'informations AGIDA."""
from copy import deepcopy
from hashlib import sha256
import re
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db.models import Q

from .catalogue_sources import AGIDA_PROPERTIES, _convert
from .providers import ResolutionSource

DEFAULT_SOURCES = {
    'dossier.equipe': 'dossier.equipe',
    'dossier.numero': 'dossier.numero',
    'dossier.date_reception': 'date.reception_dossier',
    'dossier.emplacement': 'dossier.emplacement',
    'dossier.instructeurs': 'dossier.instructeurs',
    'dossier.demande_complements': 'dossier.demande_complements',
    'dossier.date_demande_complements': 'date.derniere_demande_complements',
    'dossier.date_passage_instruction': 'date.premier_passage_instruction',
    'dossier.avis_cs': 'avis.cs',
    'dossier.date_reponse_avis_cs': 'date.reponse_cs',
    'dossier.reponse_cs': 'avis.reponse_cs',
    'dossier.valideur': 'dossier.valideur',
}


def validate_sources(sources):
    if not isinstance(sources, dict):
        raise ValidationError({'sources_suivi': 'Les associations doivent être un objet JSON.'})
    for tag, code in sources.items():
        if not isinstance(tag, str) or not re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*', tag):
            raise ValidationError({'sources_suivi': f'Tag Word invalide : {tag}.'})
        if not isinstance(code, str) or code not in AGIDA_PROPERTIES:
            raise ValidationError({'sources_suivi': f'Information AGIDA inconnue pour {tag}.'})


def source_type(code):
    if AGIDA_PROPERTIES[code].category == 'Date':
        return 'DATE'
    if code in ('dossier.demande_complements', 'avis.cs'):
        return 'BOOLEAN'
    return 'TEXT'


def resolve_values(dossier, sources):
    """Une erreur de provider est signalée, jamais convertie en valeur vide."""
    validate_sources(sources)
    source = ResolutionSource(dossier)
    values, errors = {}, {}
    for tag, code in sources.items():
        try:
            value = AGIDA_PROPERTIES[code].resolve(source)
            if source_type(code) == 'DATE' and value is not None:
                value = _convert(value, SimpleNamespace(type='DATE', code=tag))
            values[tag] = value
        except Exception as exc:
            # Le travailleur pourra journaliser l'exception ; ne pas injecter None.
            errors[tag] = f'Résolution impossible ({type(exc).__name__}) pour {code}.'
    return values, errors


def choose_template(dossier):
    from autorisations.models.models_generation import DocumentTemplate
    candidates = list(DocumentTemplate.objects.filter(usage=DocumentTemplate.Usage.FICHE_SUIVI, actif=True)
        .filter(Q(demarches=dossier.id_demarche_id) | Q(demarches__isnull=True))
        .prefetch_related('demarches').distinct())
    specific = [template for template in candidates
                if any(d.pk == dossier.id_demarche_id for d in template.demarches.all())]
    selected = specific or candidates
    if len(selected) > 1:
        raise ValueError('Plusieurs modèles de fiche de suivi sont applicables à ce dossier.')
    if not selected:
        return None
    template = selected[0]
    if template.erreurs_configuration() or not (template.rapport_validation or {}).get('valide'):
        raise ValueError('Le modèle de fiche de suivi applicable est incomplet ou invalide.')
    return template


def template_snapshot(template, data):
    """Version figée à la création de la fiche, indépendante des réanalyses futures."""
    return {'id': template.pk, 'nom': template.nom, 'chemin_relatif': template.chemin_relatif,
            'source_sha256': sha256(data).hexdigest(), 'sources': deepcopy(template.sources_suivi),
            'destination_relative': template.destination_relative, 'nom_fichier': template.nom_fichier,
            'controles': deepcopy((template.rapport_validation or {}).get('controles', []))}
