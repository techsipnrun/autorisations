"""Comparaisons explicites de deux réponses de formulaire, sans expressions libres."""
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .boolean_conversion import normalize
from .same_day import calendar_day, form_datetime

OPERATORS = {'eq','ne','lt','le','gt','ge'}


def family(kind):
    kind=''.join(c for c in (kind or '').casefold() if c.isalnum()).removesuffix('champ')
    if kind in ('date','datetime','datetimefield','datetimepicker','dateheure'):return 'date'
    if kind in ('integernumber','integer','entier','number','nombre','decimalnumber','decimal'):return 'number'
    if kind in ('text','texte','textarea','dropdown','dropdownlist','select','email','phone','telephone','siret'):return 'text'
    return None


def validate(rule, first_type, second_type):
    if not isinstance(rule,dict) or set(rule)-{'condition','operateur','precision'} or rule.get('condition')!='compare':
        raise ValueError('Règle de comparaison invalide.')
    kind=family(first_type)
    if not kind or kind!=family(second_type):raise ValueError('Choisissez deux champs de types compatibles : dates, textes ou nombres.')
    if rule.get('operateur') not in OPERATORS or (kind=='text' and rule['operateur'] not in ('eq','ne')):
        raise ValueError('Cette condition ne convient pas aux champs sélectionnés.')
    if kind=='date' and rule.get('precision','day') not in ('day','instant'):
        raise ValueError('Choisissez une comparaison du jour ou de la date et de l’heure.')
    return kind


def instant(value):
    if isinstance(value,datetime):result=value
    else:result=form_datetime(value)
    if result is None:result=datetime.combine(calendar_day(value),time.min)
    return timezone.make_aware(result,timezone.get_default_timezone()) if timezone.is_naive(result) else result


def compare(first, second, rule, first_type, second_type):
    kind=validate(rule,first_type,second_type)
    if any(value is None or not str(value).strip() for value in (first,second)):return None
    if kind=='text':first,second=normalize(first),normalize(second)
    elif kind=='number':
        try:first,second=(Decimal(str(value).strip().replace(',','.')) for value in (first,second))
        except InvalidOperation as exc:raise ValueError('Nombre de formulaire invalide.') from exc
        if not first.is_finite() or not second.is_finite():raise ValueError('Nombre de formulaire invalide.')
    else:
        converter=instant if rule.get('precision','day')=='instant' else calendar_day
        first,second=converter(first),converter(second)
    return {'eq':lambda:first==second,'ne':lambda:first!=second,'lt':lambda:first<second,
            'le':lambda:first<=second,'gt':lambda:first>second,'ge':lambda:first>=second}[rule['operateur']]()
