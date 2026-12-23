"""Édition des métadonnées du template ; aucune saisie des balises détectées."""

from django import forms

from autorisations.models.models_generation import Balise, DocumentTemplate
from document_generation.services.generation.context_utils import set_nested_value
from document_generation.services.generation.validation import valeur_vide
from .repeated_fields import RepeatedTextField, RepeatedTextWidget


class DocumentTemplateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        # Les anciens clients omettant ces nouveaux champs conservent leur configuration.
        submitted = args[0] if args else kwargs.get('data')
        if submitted is not None:
            data = submitted.copy()
            instance = kwargs.get('instance')
            if 'usage' not in data:
                data['usage'] = getattr(instance, 'usage', DocumentTemplate.Usage.CLASSIQUE)
            if 'sources_suivi' not in data:
                import json
                data['sources_suivi'] = json.dumps(getattr(instance, 'sources_suivi', {}))
            if args:
                args = (data, *args[1:])
            else:
                kwargs['data'] = data
        super().__init__(*args, **kwargs)
        self.fields["destination_relative"].required = True
        self.fields["nom_fichier"].required = True

    def clean(self):
        cleaned = super().clean()
        for name in ("destination_relative", "nom_fichier"):
            if name in cleaned:
                cleaned[name] = cleaned[name].replace("{num_doss}", "{dossier.numero}")
        return cleaned

    class Meta:
        model = DocumentTemplate
        fields = ("nom", "id_nature", "chemin_relatif", "actif", "demarches", "destination_relative", "nom_fichier", "usage", "sources_suivi")


class MultiChoiceWidget(forms.CheckboxSelectMultiple):
    template_name = 'document_generation/widgets/multiselect.html'


class BaliseConfigurationForm(forms.ModelForm):
    choix = forms.CharField(required=False, widget=forms.Textarea, label='Choix proposés')
    separateur = forms.CharField(required=False, strip=False, max_length=50, label='Séparateur')

    def clean_choix(self):
        if self.cleaned_data.get('type') not in (Balise.Type.SELECT, Balise.Type.MULTISELECT):
            return []
        return [line.strip() for line in (self.cleaned_data.get('choix') or '').splitlines() if line.strip()]

    class Meta:
        model = Balise
        fields = ("code", "libelle", "source", "id_template", "source_propriete", "type", "choix", "separateur", "autoriser_autre", "libelle_element", "valeur_defaut", "help_text", "actif")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from document_generation.services.sources.catalogue_sources import grouped_property_choices
        self.fields['source'].required = True
        self.fields['source_propriete'] = forms.ChoiceField(required=False, choices=[('', 'Choisir une information')]
            + grouped_property_choices())
        self.fields['type'].choices = list(Balise.Type.choices)
        if self.instance.pk:
            self.fields['code'].disabled = True
            self.initial['choix']='\n'.join(self.instance.choix or [])

    def clean(self):
        data = super().clean()
        source = data.get('source')
        if self.is_bound and 'separateur' not in self.data:
            data['separateur'] = self.instance.separateur
        self.instance.mode = Balise.Mode.A_RENSEIGNER if source == Balise.Source.MANUELLE else Balise.Mode.CONNUE
        if source == Balise.Source.AGIDA:
            data['id_template'] = None
        if source == Balise.Source.AGIDA and not data.get('source_propriete'):
            self.add_error('source_propriete', 'Choisissez une information AGIDA.')
        if source != Balise.Source.AGIDA:
            data['source_propriete'] = ''
        if data.get('type') == Balise.Type.LIST:
            if source != Balise.Source.MANUELLE:
                self.add_error('source', 'Une liste répétable doit être renseignée par l’instructeur.')
            if not data.get('libelle_element', '').strip():
                self.add_error('libelle_element', 'Indiquez le libellé de chaque ligne de la liste, par exemple Nom.')
        return data


class DynamicDocumentForm(forms.Form):
    def __init__(self, *args, balises=None, condition_context=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.condition_context = condition_context or {}
        self.inactive_fields = set()
        self.balise_map = {}
        for balise in balises or []:
            if balise.pk is None:
                raise ValueError("Une balise du formulaire doit avoir un identifiant catalogue.")
            name = f"balise_{balise.pk}"
            if name in self.balise_map:
                raise ValueError("Balise dupliquée dans le formulaire.")
            self.balise_map[name] = balise
            self.fields[name] = self.build_field(balise)
            if not self.is_bound and balise.mode == Balise.Mode.A_RENSEIGNER and name not in self.initial and getattr(balise, 'valeur_defaut', None) is not None:
                from copy import deepcopy
                default = deepcopy(balise.valeur_defaut)
                self.initial[name] = ('true' if default else 'false') if balise.type == Balise.Type.BOOLEAN else default
            self.fields[name].balise_code = balise.code
            self.fields[name].widget.attrs.update({'data-balise-code': balise.code, 'data-balise-type': balise.type})
            if balise.mode == Balise.Mode.CONNUE:
                default = self.initial.get(name)
                if balise.type == Balise.Type.BOOLEAN and isinstance(default, bool):
                    default = 'true' if default else 'false'
                formatted = self.fields[name].widget.format_value(self.fields[name].prepare_value(default))
                if isinstance(formatted, (list, tuple)):
                    formatted = formatted[0] if formatted else ''
                self.fields[name].widget.attrs['data-default-value'] = formatted or ''
                self.fields[name].widget.attrs['data-known-id'] = str(balise.pk)
                self.fields[name].widget.attrs['data-known-origin'] = self.data.get(f'known_origin_{balise.pk}', 'auto')

    @staticmethod
    def build_field(balise):
        options = dict(label=balise.libelle or balise.code,
                       required=balise.required,
                       help_text='' if (balise.source_propriete or balise.code) == 'dossier.numero' else balise.help_text)
        if balise.type in (Balise.Type.SELECT, Balise.Type.MULTISELECT) and getattr(balise, 'autoriser_autre', False):
            from .other_choice import OtherChoiceField
            choices = [(c,c) for c in balise.choix]
            if balise.type == Balise.Type.SELECT:
                choices.insert(0, ('', 'Choisir une valeur'))
            return OtherChoiceField(choices=choices, multiple=balise.type == Balise.Type.MULTISELECT, **options)
        if balise.type == Balise.Type.TEXT:
            return forms.CharField(**options)
        if balise.type == Balise.Type.SELECT:
            return forms.ChoiceField(choices=[('', 'Choisir une valeur')] + [(c,c) for c in balise.choix], **options)
        if balise.type == Balise.Type.MULTISELECT:
            return forms.MultipleChoiceField(choices=[(c,c) for c in balise.choix],
                widget=MultiChoiceWidget, **options)
        if balise.type == Balise.Type.LIST:
            return RepeatedTextField(widget=RepeatedTextWidget(balise.libelle_element), **options)
        if balise.type == Balise.Type.TEXTAREA:
            return forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), **options)
        if balise.type == Balise.Type.INTEGER:
            return forms.IntegerField(**options)
        if balise.type == Balise.Type.DECIMAL:
            return forms.DecimalField(**options)
        if balise.type == Balise.Type.DATE:
            return forms.DateField(input_formats=["%Y-%m-%d"],
                                   widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}), **options)
        if balise.type == Balise.Type.BOOLEAN:
            return forms.TypedChoiceField(
                choices=(("", "Choisir…"), ("true", "Oui"), ("false", "Non")),
                coerce=lambda value: value == "true", empty_value=None, **options,
            )
        raise ValueError(f"Type de saisie non pris en charge : {balise.type} ({balise.code}).")

    def clean(self):
        cleaned = super().clean()
        from document_generation.services.templates.conditions import active
        values = dict(self.condition_context)
        values.update({b.code: cleaned.get(name) for name, b in self.balise_map.items()})
        for name, balise in self.balise_map.items():
            if not active(balise, values):
                self.inactive_fields.add(name)
                self._errors.pop(name, None)
                cleaned[name] = None
        for name, balise in self.balise_map.items():
            if name in self.inactive_fields:
                continue
            if name not in cleaned:
                continue
            if balise.required and self.add_prefix(name) not in self.data:
                self.add_error(name, "Ce champ doit être renseigné.")
                continue
            raw = self.data.get(self.add_prefix(name))
            # Un contrôle facultatif laissé vide est une absence de saisie.
            # Une valeur vide n'est interdite que pour un champ obligatoire.
            if balise.required and valeur_vide(cleaned[name]) and raw:
                self.add_error(name, "La valeur saisie ne peut pas être vide.")
        return cleaned

    def to_manual_values(self):
        if not self.is_valid():
            raise ValueError("Le formulaire doit être valide avant de construire son contexte.")
        values = {}
        for name, balise in self.balise_map.items():
            if name in self.inactive_fields:
                continue
            value = self.cleaned_data[name]
            if balise.type == Balise.Type.LIST:
                values[balise.code] = value
                continue
            if not balise.required and valeur_vide(value) and not self.data.get(self.add_prefix(name)):
                continue
            values[balise.code] = value
        return values

    def to_context(self):
        context = {}
        for code, value in self.to_manual_values().items():
            set_nested_value(context, code, value)
        return context
