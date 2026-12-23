"""Choix prédéfinis avec une réponse libre explicite, sans élargir les choix autorisés."""
from django import forms
from django.utils.html import format_html

OTHER = '__agida_other__'


class OtherChoiceWidget(forms.Widget):
    def __init__(self, choices, multiple=False):
        super().__init__()
        self.multiple = multiple
        self.choices = list(choices)

    def use_required_attribute(self, initial):
        return not self.multiple

    def value_from_datadict(self, data, files, name):
        selected = data.getlist(name) if self.multiple and hasattr(data, 'getlist') else data.get(name, [] if self.multiple else '')
        return {'selected': selected, 'other': data.get(name + '_other', '')}

    def render(self, name, value, attrs=None, renderer=None):
        attrs = attrs or {}
        selected, other = (value.get('selected'), value.get('other', '')) if isinstance(value, dict) else (value, '')
        known = {key for key, _ in self.choices}
        if self.multiple:
            selected = list(selected or [])
            extra = [item for item in selected if item not in known and item != OTHER]
            if extra:
                other = ', '.join(extra)
                selected = [item for item in selected if item in known] + [OTHER]
        elif selected and selected not in known and selected != OTHER:
            selected, other = OTHER, selected
        choices = self.choices + [(OTHER, 'Autre…')]
        if self.multiple:
            from .forms import MultiChoiceWidget
            widget = MultiChoiceWidget(choices=choices)
        else:
            widget = forms.Select(choices=choices)
        control = widget.render(name, selected, attrs, renderer)
        visible = OTHER in selected if self.multiple else selected == OTHER
        return format_html('<div data-other-choice>{}<label data-other-choice-editor {}>Précisez votre choix<input type="text" name="{}" value="{}" maxlength="200" data-other-choice-text placeholder="Votre autre choix" {}></label></div>',
            control, '' if visible else 'hidden', name + '_other', other, '' if visible else 'disabled')


class OtherChoiceField(forms.Field):
    def __init__(self, *, choices, multiple=False, **kwargs):
        self.multiple = multiple
        self.choice_field = (forms.MultipleChoiceField if multiple else forms.ChoiceField)(
            choices=list(choices) + [(OTHER, 'Autre…')], required=False)
        super().__init__(widget=OtherChoiceWidget(choices, multiple), **kwargs)

    def clean(self, value):
        raw = value if isinstance(value, dict) else {'selected': value, 'other': ''}
        selected = self.choice_field.clean(raw.get('selected'))
        chosen = OTHER in selected if self.multiple else selected == OTHER
        if chosen:
            other = forms.CharField(required=True, max_length=200).clean(raw.get('other'))
            selected = [other if item == OTHER else item for item in selected] if self.multiple else other
        self.validate(selected)
        self.run_validators(selected)
        return selected
