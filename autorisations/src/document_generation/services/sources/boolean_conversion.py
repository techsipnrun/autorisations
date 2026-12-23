"""Conversion explicite des réponses de formulaire en booléens."""
import unicodedata


def normalize(value):
    text = unicodedata.normalize('NFKD', str(value)).casefold()
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(''.join(c if c.isalnum() else ' ' for c in text).split())


def validate(rule):
    if not isinstance(rule, dict) or set(rule) - {'condition', 'texte'}:
        raise ValueError('Règle de conversion Oui/Non invalide.')
    if rule.get('condition') not in ('contains', 'not_contains', 'equals', 'not_equals', 'nonempty'):
        raise ValueError('Choisissez une condition de conversion Oui/Non.')
    if rule['condition'] != 'nonempty' and (not isinstance(rule.get('texte'), str)
            or len(rule['texte']) > 500 or not normalize(rule['texte'])):
        raise ValueError('Précisez le texte recherché (500 caractères maximum).')


def convert(value, rule):
    validate(rule)
    if value is None or not str(value).strip():
        return None
    if rule['condition'] == 'nonempty':
        return True
    actual, expected = normalize(value), normalize(rule['texte'])
    if rule['condition'] == 'not_equals':
        return actual != expected
    if rule['condition'] == 'not_contains':
        return not any(word in actual for word in expected.split())
    return all(word in actual for word in expected.split()) if rule['condition'] == 'contains' else actual == expected
