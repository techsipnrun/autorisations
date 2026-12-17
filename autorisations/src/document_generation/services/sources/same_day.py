"""Comparaison de deux dates de formulaire dans le fuseau applicatif."""
from datetime import date, datetime
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
import re


def form_datetime(value):
    if isinstance(value, datetime):
        return value
    text=str(value).strip()
    result=parse_datetime(text)
    if result is not None:
        return result
    from .boolean_conversion import normalize
    months=('janvier','fevrier','mars','avril','mai','juin','juillet','aout','septembre','octobre','novembre','decembre')
    match=re.fullmatch(r'(\d{1,2})\s+([^\W\d_]+)\s+(\d{4})(?:\s+(\d{1,2})[:h](\d{2})(?::(\d{2}))?)?', text, re.IGNORECASE)
    if match and normalize(match[2]) in months:
        return datetime(int(match[3]),months.index(normalize(match[2]))+1,int(match[1]),int(match[4] or 0),int(match[5] or 0),int(match[6] or 0))
    for fmt in ('%d/%m/%Y %H:%M','%d/%m/%Y'):
        try:return datetime.strptime(text,fmt)
        except ValueError:pass
    return None


def calendar_day(value):
    if value is None or not str(value).strip():
        return None
    if isinstance(value, datetime):
        result=value
    elif isinstance(value, date):
        return value
    else:
        text=str(value).strip()
        result=form_datetime(text)
        if result is None:
            parsed=parse_date(text)
            if parsed:return parsed
            for fmt in ('%d/%m/%Y %H:%M','%d/%m/%Y'):
                try:return datetime.strptime(text,fmt).date()
                except ValueError:pass
            raise ValueError('Date de formulaire invalide pour la comparaison de jours.')
    return timezone.localtime(result).date() if timezone.is_aware(result) else result.date()


def same_day(first, second):
    first,second=calendar_day(first),calendar_day(second)
    return None if first is None or second is None else first==second
