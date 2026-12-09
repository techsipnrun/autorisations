"""Serialisation figeable des sources du catalogue de tags."""
from autorisations.models.models_generation import DocumentTag


def tag_source(tag):
    if tag.source == 'MANUELLE':
        return {'origine': 'MANUELLE'}
    if tag.source == 'AGIDA':
        return tag.source_propriete
    return {'origine': 'FORMULAIRE', 'traitement': tag.traitement, 'correspondances': tag_mappings(tag)}


def tag_mappings(tag):
    grouped = {}
    for row in tag.sources_champs.all():
        mapping = grouped.setdefault(row.id_demarche_id, {'demarche_id': row.id_demarche_id, 'debut_id': [], 'fin_id': []})
        mapping[row.role + '_id'].append(row.id_champ_id)
    for mapping in grouped.values():
        for key in ('debut_id', 'fin_id'):
            ids = sorted(set(mapping[key]))
            mapping[key] = ids[0] if len(ids) == 1 else ids or None
    return list(grouped.values())


def catalogue_sources():
    return {tag.code: tag_source(tag) for tag in DocumentTag.objects.prefetch_related('sources_champs').all()}
