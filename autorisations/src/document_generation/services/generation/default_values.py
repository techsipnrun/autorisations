"""Validation des valeurs initiales administrateur, sans accès BDD."""
from datetime import date
from decimal import Decimal
from django.core.exceptions import ValidationError


def validate_default(balise):
    from document_generation.forms import DynamicDocumentForm
    if balise.source != 'MANUELLE':
        raise ValidationError('Les valeurs par défaut sont réservées à la saisie instructeur.')
    value = balise.valeur_defaut
    if balise.type == 'BOOLEAN':
        if not isinstance(value, bool):
            raise ValidationError('Choisissez Oui ou Non.')
        value = 'true' if value else 'false'
    elif balise.type in ('LIST', 'MULTISELECT'):
        if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValidationError('Ajoutez au moins un élément non vide.')
    elif isinstance(value, (bool, dict, list)):
        raise ValidationError('La valeur par défaut ne correspond pas au type de saisie.')
    field = DynamicDocumentForm.build_field(balise)
    field.required = True
    result = field.clean(value)
    if isinstance(result, (date, Decimal)):
        return result.isoformat() if isinstance(result, date) else str(result)
    return result
