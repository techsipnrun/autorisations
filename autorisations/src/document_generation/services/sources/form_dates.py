"""Resultat formulaire controle : une date ou une periode, sans evaluation libre."""
from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from autorisations.models.models_instruction import DossierChamp

DESCRIPTION = ('Lit les champs Date / Date et heure du formulaire du dossier. '
    'Le début est la date renseignée la plus ancienne ; la fin est la plus récente parmi les champs de fin. '
    'Un seul jour : JJ/MM/AA. Deux jours différents : JJ/MM/AA - JJ/MM/AA. '
    'Les heures ne sont pas affichées. Les réponses vides sont ignorées ; sans date, la valeur reste vide. '
    'Une date invalide ou une fin antérieure au début est signalée sans écraser le Word.')


def field_ids(value):
    """Accept old frozen single-field snapshots as well as multiple selections."""
    return value if isinstance(value, list) else [] if value is None else [value]


def validate_mapping(config):
    if not isinstance(config, dict) or set(config) != {'origine', 'traitement', 'correspondances'}:
        raise ValidationError('Configuration formulaire invalide.')
    if config['origine'] != 'FORMULAIRE' or config['traitement'] != 'date_periode':
        raise ValidationError('Seul le résultat formulaire Date ou période est disponible.')
    mappings = config['correspondances']
    if not isinstance(mappings, list) or not mappings:
        raise ValidationError('Ajoutez au moins une correspondance de démarche.')
    seen = set()
    for item in mappings:
        if not isinstance(item, dict) or set(item) != {'demarche_id', 'debut_id', 'fin_id'}:
            raise ValidationError('Correspondance de démarche invalide.')
        if type(item['demarche_id']) is not int or item['demarche_id'] <= 0:
            raise ValidationError('Identifiant de démarche invalide.')
        for key in ('debut_id', 'fin_id'):
            ids = field_ids(item[key])
            if (key == 'debut_id' and not ids) or any(type(value) is not int or value <= 0 for value in ids):
                raise ValidationError('Sélection de champs invalide.')
            if len(ids) != len(set(ids)):
                raise ValidationError('Un champ ne peut pas être sélectionné plusieurs fois dans la même liste.')
        if item['demarche_id'] in seen:
            raise ValidationError('Une seule correspondance par démarche est autorisée.')
        seen.add(item['demarche_id'])


def local_date(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, str):
        text = value.strip()
        result = parse_date(text)
        if result is not None:
            return result
        parsed = parse_datetime(text)
        if parsed is None:
            for pattern in ('%d/%m/%Y', '%d/%m/%Y %H:%M', '%d/%m/%Y %H:%M:%S'):
                try:
                    parsed = datetime.strptime(text, pattern)
                    break
                except ValueError:
                    pass
        if parsed is None:
            # Reutilise les mois francais du parseur existant, mais sans son
            # repli dateutil qui interprete les heures naives comme parisiennes.
            from synchronisation.utils.date_activite import DATE_FRANCAISE, parser_date_activite
            if not DATE_FRANCAISE.fullmatch(text):
                raise ValueError('Date de formulaire non reconnue.')
            parsed = parser_date_activite(text)
        value = parsed
    if isinstance(value, datetime):
        return timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    if isinstance(value, date):
        return value
    raise ValueError('Type de date formulaire non pris en charge.')


def format_period(start, end):
    start, end = local_date(start), local_date(end)
    if start and end and end < start:
        raise ValueError('La fin du projet est antérieure au début.')
    if start and end and start != end:
        return f'{start:%d/%m/%y} - {end:%d/%m/%y}'
    value = start or end
    return value.strftime('%d/%m/%y') if value else None


def resolve_period(dossier, config):
    validate_mapping(config)
    mapping = next((item for item in config['correspondances'] if item['demarche_id'] == dossier.id_demarche_id), None)
    if mapping is None:
        return None
    starts, ends = field_ids(mapping['debut_id']), field_ids(mapping['fin_id'])
    ids = list(dict.fromkeys(starts + ends))
    rows = DossierChamp.objects.filter(id_dossier=dossier, id_champ_id__in=ids).order_by(
        'id_champ_id', '-date_saisie', '-pk').values_list('id_champ_id', 'valeur')
    latest = {}
    for field_id, value in rows:
        if field_id not in latest:
            latest[field_id] = value
    start_dates = [d for field in starts if (d := local_date(latest.get(field))) is not None]
    end_dates = [d for field in ends if (d := local_date(latest.get(field))) is not None]
    return format_period(min(start_dates, default=None), max(end_dates, default=None))
