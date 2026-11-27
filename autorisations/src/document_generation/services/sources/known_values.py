"""Valeurs connues actuelles et provenance des corrections par champ."""
from datetime import date, datetime
from autorisations.models.models_generation import Balise
from document_generation.services.generation.validation import ABSENT, lire_contexte, valeur_vide


def input_value(value):
    if value is ABSENT or value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m-%d')
    return str(value)


def refresh_known_submission(balises, context, submitted, *, on_arrival=True):
    if submitted is None:
        return None
    data = submitted.copy()
    modern = data.get('known_values_version') == '2'
    for b in balises:
        if b.mode != Balise.Mode.CONNUE or b.code == 'document.numero':
            continue
        current = lire_contexte(context, b.code)
        names = (f'known-balise_{b.pk}', f'balise_{b.pk}')
        raw = next((data[name] for name in names if name in data), '')
        origin = f'known_origin_{b.pk}'
        group = 'formulaire' if b.source == Balise.Source.FORMULAIRE else 'agida'
        # Les anciens brouillons ne distinguaient pas héritage et correction.
        # En cas de doute, conserver une valeur non vide d'un bloc édité.
        manual = (data.get(origin) == 'manual') if modern else (
            (data.get('edit_known') == '1' and data.get(f'edit_known_{group}', '1') == '1') or
            (valeur_vide(current) and bool(raw.strip())))
        manual = manual and (bool(raw.strip()) or not on_arrival)
        value = raw if manual else input_value(current)
        data[origin] = 'manual' if manual else 'auto'
        for name in names:
            data[name] = value
        if manual and not valeur_vide(current):
            data['edit_known'] = '1'
            data[f'edit_known_{group}'] = '1'
    data['known_values_version'] = '2'
    return data
