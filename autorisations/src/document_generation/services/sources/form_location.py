"""Localisation textuelle du formulaire, sans transformation de la reponse."""
from django.core.exceptions import ValidationError
from autorisations.models.models_instruction import DossierChamp
from .form_dates import field_ids, validate_mapping as validate_dates

FIELD_TYPES = ('address', 'communes', 'departements', 'regions', 'pays')
DESCRIPTION = ('Reprend telle quelle la dernière réponse au champ de localisation du formulaire '
    '(Adresse, Commune, Département, Région ou Pays). Un seul champ par démarche. '
    'Les cartes sont exclues. Sans correspondance ou sans réponse, la valeur reste vide.')


def validate_mapping(config):
    if not isinstance(config, dict) or config.get('traitement') != 'localisation':
        raise ValidationError('Configuration de localisation invalide.')
    validate_dates({**config, 'traitement': 'date_periode'})
    for row in config['correspondances']:
        if len(field_ids(row['debut_id'])) != 1 or field_ids(row['fin_id']):
            raise ValidationError('Sélectionnez un seul champ de localisation par démarche.')


def resolve_location(dossier, config):
    validate_mapping(config)
    mapping = next((m for m in config['correspondances'] if m['demarche_id'] == dossier.id_demarche_id), None)
    if mapping is None:
        return None
    row = DossierChamp.objects.filter(id_dossier=dossier,
        id_champ_id=field_ids(mapping['debut_id'])[0]).order_by('-date_saisie', '-pk').values_list('valeur', flat=True).first()
    return None if row is None or not row.strip() else row
