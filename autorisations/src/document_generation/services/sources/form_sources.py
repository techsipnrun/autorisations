"""Traitements autorises pour les informations connues du formulaire."""
from django.core.exceptions import ValidationError
from . import form_dates, form_location, form_sectors


def validate_mapping(config):
    processing = config.get('traitement') if isinstance(config, dict) else None
    if processing == 'date_periode':
        form_dates.validate_mapping(config)
    elif processing == 'localisation':
        form_location.validate_mapping(config)
    elif processing == 'secteurs_intersectes':
        form_sectors.validate_mapping(config)
    else:
        raise ValidationError('Information du formulaire inconnue.')


def resolve_value(dossier, config):
    validate_mapping(config)
    if config['traitement'] == 'secteurs_intersectes':
        return form_sectors.resolve_sectors(dossier, config)
    if config['traitement'] == 'localisation':
        return form_location.resolve_location(dossier, config)
    return form_dates.resolve_period(dossier, config)


def accepted_types(traitement):
    if traitement == 'secteurs_intersectes':
        return ('carte',)
    if traitement == 'localisation':
        return form_location.FIELD_TYPES
    return ('date', 'datetime')
