"""Catalogue de génération : tables créées manuellement par script SQL."""

from pathlib import PurePosixPath
import re
import uuid

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone


def valider_chemin_template(value):
    """Valide un chemin relatif à Templates/, sans accéder au NAS."""
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or "\\" in value
        or ":" in value
        or any(ord(char) < 32 for char in value)
        or any(part in ("", ".", "..") for part in value.split("/"))
        or path.parts[0].casefold() == "templates"
        or path.suffix.lower() != ".docx"
    ):
        raise ValidationError(
            "Saisissez un chemin relatif à Templates/, avec des / et une extension .docx "
            "(ex. Actes/modele.docx), sans chemin absolu ni remontée de dossier."
        )


def _valider_patron_sortie(value, variables):
    """Syntaxe déclarative uniquement : aucun rendu ni accès disque."""
    def remplacer(match):
        if match.group(1) not in variables:
            raise ValidationError("Variable non autorisée : %(variable)s.", params={"variable": match.group(1)})
        return "valeur"
    codes = re.findall(r"\{([^{}]+)\}", value)
    canonical = ["dossier.numero" if code == "num_doss" else code for code in codes]
    if len(canonical) != len(set(canonical)):
        raise ValidationError("Une variable ne peut apparaître qu’une seule fois par champ.")
    literal = re.sub(r"\{([^{}]+)\}", remplacer, value)
    if any(char in literal for char in '{}<>:"\\|?*') or any(ord(char) < 32 for char in literal):
        raise ValidationError("Utilisez un chemin relatif avec des / et les variables proposées, sans caractères spéciaux de fichier.")
    return literal


def valider_destination_relative(value):
    literal = _valider_patron_sortie(value, {"dossier.emplacement", "dossier.numero", "num_doss"})
    if "{dossier.emplacement}" in value:
        if not value.startswith("{dossier.emplacement}"):
            raise ValidationError("Placez {dossier.emplacement} au début de la destination.")
        # L'emplacement stocké inclut déjà son séparateur final ; tolérer les
        # patrons précédents qui ajoutaient un / après cette variable.
        tail = value[len("{dossier.emplacement}"):].removeprefix("/")
        literal = "dossier/" + _valider_patron_sortie(tail, {"dossier.numero", "num_doss"})
    if literal.startswith("/") or any(part in ("", ".", "..") for part in literal.removesuffix("/").split("/")):
        raise ValidationError("La destination doit être relative au NAS, sans remontée de dossier.")


def valider_nom_fichier(value):
    literal = _valider_patron_sortie(value, {"dossier.numero", "num_doss", "date.annee", "date.jour", "beneficiaire.identite", "document.numero"})
    if "/" in literal or not literal.lower().endswith(".docx") or literal[:-5] in ("", ".", ".."):
        raise ValidationError("Saisissez un nom de fichier .docx sans dossier, par exemple DIR-I-{num_doss}.docx.")
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", literal, re.IGNORECASE):
        raise ValidationError("Ce nom de fichier est réservé par Windows.")


class Balise(models.Model):
    class Source(models.TextChoices):
        AGIDA = "AGIDA", "Information AGIDA"
        FORMULAIRE = "FORMULAIRE", "Champ de formulaire"
        CALCULEE = "CALCULEE", "Valeur calculée"
        MANUELLE = "MANUELLE", "Saisie instructeur"
    class Mode(models.TextChoices):
        CONNUE = "CONNUE", "Connue"
        A_RENSEIGNER = "A_RENSEIGNER", "À renseigner"

    class Type(models.TextChoices):
        TEXT = "TEXT", "Texte"
        TEXTAREA = "TEXTAREA", "Texte multiligne"
        INTEGER = "INTEGER", "Entier"
        DECIMAL = "DECIMAL", "Décimal"
        DATE = "DATE", "Date"
        BOOLEAN = "BOOLEAN", "Oui / Non"
        LIST = "LIST", "Liste répétable (texte)"
        SELECT = "SELECT", "Liste à choix simple"
        MULTISELECT = "MULTISELECT", "Liste à choix multiples"

    id = models.AutoField(primary_key=True)
    code = models.CharField(max_length=150, validators=[RegexValidator(
        regex=r"\A[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*\Z",
        message="Utilisez un code comme dossier.numero, sans accolades ni espaces.",
    )])
    libelle = models.CharField(max_length=200, verbose_name="Libellé")
    mode = models.CharField(max_length=12, choices=Mode.choices, default=Mode.CONNUE)
    type = models.CharField(max_length=12, choices=Type.choices, default=Type.TEXT)
    required = models.BooleanField(default=False, editable=False, verbose_name="Ancienne règle obligatoire")
    allow_blank = models.BooleanField(default=True, editable=False, verbose_name="Valeur vide autorisée (compatibilité)")
    help_text = models.TextField(blank=True, default="", verbose_name="Texte d'aide")
    actif = models.BooleanField(default=True)
    source = models.CharField(max_length=12, choices=Source.choices, blank=True, default="")
    source_propriete = models.CharField(max_length=150, blank=True, default="")
    choix = models.JSONField(default=list, blank=True, verbose_name="Choix proposés")
    separateur = models.CharField(max_length=50, default=", ", blank=True, verbose_name="Séparateur")
    autoriser_autre = models.BooleanField(default=False, verbose_name="Autoriser un choix Autre")
    valeur_defaut = models.JSONField(null=True, blank=True, default=None, verbose_name="Valeur par défaut")
    libelle_element = models.CharField(max_length=100, blank=True, default="Élément", verbose_name="Libellé d'un élément")
    id_template = models.ForeignKey('DocumentTemplate', models.CASCADE, null=True, blank=True,
        db_column='id_template', related_name='balises_locales', verbose_name='Template de rattachement')

    @staticmethod
    def perimetre(template=None):
        scope = Q(source__in=['AGIDA','MANUELLE'], id_template__isnull=True)
        if template is not None and template.pk:
            scope |= Q(id_template_id=template.pk, source__in=['FORMULAIRE', 'MANUELLE', 'CALCULEE'])
        return scope

    def conflits_code(self):
        others = Balise.objects.filter(code=self.code).exclude(pk=self.pk)
        if self.id_template_id is None:
            return others
        return others.filter(Q(id_template__isnull=True) | Q(id_template_id=self.id_template_id))

    def clean(self):
        super().clean()
        if self.source == self.Source.AGIDA:
            if self.id_template_id:
                raise ValidationError({'id_template': 'Une balise AGIDA est globale et ne doit pas être rattachée à un template.'})
        elif self.source in (self.Source.FORMULAIRE, self.Source.CALCULEE) and not self.id_template_id:
            raise ValidationError({'id_template': 'Choisissez le template auquel appartient cette balise.'})
        if self.code and self.source:
            conflict = self.conflits_code().exists()
            if conflict:
                raise ValidationError({'code': ValidationError('Ce code est déjà utilisé par une balise dans un périmètre incompatible.', code='scope_conflict')})
        if self.pk and self.id_template_id and TemplateBalise.objects.filter(id_balise_id=self.pk).exclude(id_template_id=self.id_template_id).exists():
            raise ValidationError({'id_template': 'Cette définition est encore utilisée par un autre template. Son périmètre ne peut pas être modifié ainsi.'})
        if self.code == 'document.numero' and not (
            self.mode == self.Mode.CONNUE and self.source == self.Source.AGIDA
            and self.source_propriete == 'document.numero' and self.type == self.Type.TEXT
        ):
            raise ValidationError('document.numero est une balise système obligatoire de type Texte, source AGIDA document.numero.')
        if self.source != self.Source.MANUELLE or self.type not in (self.Type.SELECT, self.Type.MULTISELECT):
            self.autoriser_autre = False
        if self.type in (self.Type.SELECT, self.Type.MULTISELECT):
            if self.source != self.Source.MANUELLE:
                raise ValidationError({'type': 'Les choix multiples sont réservés à la saisie instructeur.'})
            if (not isinstance(self.choix, list) or not 1 <= len(self.choix) <= 100
                    or any(not isinstance(c, str) or not c.strip() or len(c) > 200 for c in self.choix)
                    or len({c.strip().casefold() for c in self.choix}) != len(self.choix)):
                raise ValidationError({'choix': 'Indiquez de 1 à 100 choix distincts, non vides (200 caractères maximum chacun).'})
            if '__agida_other__' in self.choix:
                raise ValidationError({'choix': 'Ce code de choix est réservé au choix Autre.'})
        if self.type == self.Type.LIST and self.mode != self.Mode.A_RENSEIGNER:
            raise ValidationError({"type": "La liste répétable est réservée à la saisie instructeur pour le moment."})
        if self.valeur_defaut is not None:
            from document_generation.services.generation.default_values import validate_default
            try:
                self.valeur_defaut = validate_default(self)
            except ValidationError as exc:
                raise ValidationError({'valeur_defaut': exc.messages}) from exc
        if not self.source:
            return  # Compatibilité des anciennes définitions.
        expected = self.Mode.A_RENSEIGNER if self.source == self.Source.MANUELLE else self.Mode.CONNUE
        if self.mode != expected:
            raise ValidationError({"source": "Le mode de la balise ne correspond pas à son origine."})
        if self.source == self.Source.AGIDA:
            from document_generation.services.sources.catalogue_sources import AVAILABLE_PROPERTIES
            if self.source_propriete not in AVAILABLE_PROPERTIES:
                raise ValidationError({"source_propriete": "Choisissez une information AGIDA disponible."})
            if Balise.objects.filter(
                Q(source=self.Source.AGIDA, source_propriete=self.source_propriete)
                | Q(source='', mode=self.Mode.CONNUE, code=self.source_propriete)
            ).exclude(pk=self.pk).exists():
                raise ValidationError({'source_propriete': 'Cette information AGIDA est déjà utilisée par une autre balise. Réutilisez cette balise dans vos templates.'})
        elif self.source_propriete:
            raise ValidationError({"source_propriete": "Cette origine n'utilise pas de propriété AGIDA."})

    class Meta:
        managed = False
        db_table = '"generation"."balise"'
        ordering = ("code", "id_template_id", "pk")
        verbose_name = "Balise"
        verbose_name_plural = "Balises"

    def __str__(self):
        return f"{self.code} — {self.libelle}"


class BaliseSourceChamp(models.Model):
    priorite = models.PositiveIntegerField(default=0)
    id_champ_secondaire = models.ForeignKey('autorisations.Champ', models.RESTRICT, null=True, blank=True,
        db_column='id_champ_secondaire', related_name='+')
    conversion_booleenne = models.JSONField(default=dict, blank=True)
    id = models.AutoField(primary_key=True)
    id_balise = models.ForeignKey(Balise, models.CASCADE, db_column="id_balise", related_name="sources_champs")
    id_demarche = models.ForeignKey("autorisations.Demarche", models.RESTRICT, db_column="id_demarche")
    id_champ = models.ForeignKey("autorisations.Champ", models.RESTRICT, db_column="id_champ")

    def clean(self):
        super().clean()
        if self.id_champ_id and self.id_demarche_id and self.id_champ.id_demarche_id != self.id_demarche_id:
            raise ValidationError({"id_champ": "Ce champ n'appartient pas à la démarche sélectionnée."})

    class Meta:
        managed = False
        db_table = '"generation"."balise_source_champ"'
        verbose_name = 'Source formulaire d’une balise'
        verbose_name_plural = 'Sources formulaire des balises'
        ordering = ['priorite', 'pk']
        constraints = [models.UniqueConstraint(fields=("id_balise", "id_demarche", "id_champ"), name="generation_balise_source_champ_unique")]


class DocumentTemplate(models.Model):
    class Usage(models.TextChoices):
        CLASSIQUE = 'classique', 'Balises {{ }} — docxtpl'
        FICHE_SUIVI = 'fiche_suivi', 'Contrôles de contenu Word'

    id = models.AutoField(primary_key=True)
    nom = models.CharField(max_length=200)
    usage = models.CharField(max_length=20, choices=Usage.choices, default=Usage.CLASSIQUE)
    sources_suivi = models.JSONField(default=dict, blank=True,
        help_text='Associations des tags SDT aux informations du catalogue AGIDA.')
    id_nature = models.ForeignKey(
        "autorisations.DocumentNature", models.RESTRICT, db_column="id_nature",
        related_name="templates_generation", verbose_name="Nature du document",
        null=True, blank=True,
    )
    chemin_relatif = models.CharField(
        max_length=500, validators=[valider_chemin_template],
        help_text="Relatif à Templates/ sur le NAS dev, ex. Actes/modele.docx. Aucun accès au fichier à ce stade.",
    )
    actif = models.BooleanField(default=True)
    demarches = models.ManyToManyField(
        "autorisations.Demarche", through="DocumentTemplateDemarche", blank=True,
        related_name="templates_generation", verbose_name="Démarches",
        help_text="Sans démarche associée, le template est global.",
    )
    rapport_validation = models.JSONField(null=True, blank=True, editable=False)
    date_verification = models.DateTimeField(null=True, blank=True, editable=False)
    destination_relative = models.CharField(
        max_length=500, blank=True, default="", validators=[valider_destination_relative],
        verbose_name="Destination relative",
        help_text="Relatif à la racine NAS. Exemple : {dossier.emplacement}/Work/. Variables : {dossier.emplacement}, {num_doss}, {dossier.numero}.",
    )
    nom_fichier = models.CharField(
        max_length=200, blank=True, default="", validators=[valider_nom_fichier],
        verbose_name="Nom du fichier",
        help_text="Variables : {dossier.numero}, {document.numero}, {date.annee}, {date.jour}, {beneficiaire.identite}. Doublons : suffixes _2, _3, etc.",
    )

    def clean(self):
        super().clean()
        from document_generation.services.tracking.configuration import validate_sources
        validate_sources(self.sources_suivi)
        if self.usage == self.Usage.FICHE_SUIVI:
            errors = self.erreurs_suivi()
            if errors:
                raise ValidationError(errors)
        if bool(self.destination_relative) != bool(self.nom_fichier):
            field = "nom_fichier" if self.destination_relative else "destination_relative"
            raise ValidationError({field: "Renseignez la destination et le nom du fichier ensemble, ou laissez les deux vides."})
        if '{document.numero}' in self.nom_fichier and not self.id_nature_id:
            raise ValidationError({'id_nature': 'Choisissez une nature de numérotation pour utiliser Numéro du document.'})

    def erreurs_configuration(self):
        """Contrôle local des métadonnées, distinct de l'analyse du Word."""
        errors = {}
        for name in ("nom", "chemin_relatif", "destination_relative", "nom_fichier"):
            value = getattr(self, name)
            if not value or not value.strip():
                errors[name] = ["Ce champ doit être renseigné."]
                continue
            try:
                self._meta.get_field(name).clean(value, self)
            except ValidationError as exc:
                errors[name] = exc.messages
        if '{document.numero}' in (self.nom_fichier or '') and not self.id_nature_id:
            errors['id_nature'] = ['Une nature de numérotation est nécessaire pour Numéro du document.']
        if self.usage == self.Usage.FICHE_SUIVI:
            errors.update(self.erreurs_suivi())
        return errors

    def erreurs_suivi(self):
        errors = {}
        if not self.id_nature_id or self.id_nature.nature != 'Fiche de suivi' or self.id_nature.est_acte:
            errors['id_nature'] = ['Choisissez la nature non acte « Fiche de suivi ».']
        if self.destination_relative.replace('{num_doss}', '{dossier.numero}') not in (
                '{dossier.emplacement}/Work/', '{dossier.emplacement}/Work'):
            errors['destination_relative'] = ['La fiche doit être placée dans {dossier.emplacement}/Work/.']
        if '{document.numero}' in self.nom_fichier:
            errors['nom_fichier'] = ['La fiche de suivi ne réserve pas de numéro de document.']
        return errors

    class Meta:
        managed = False
        db_table = '"generation"."document_template"'
        ordering = ("nom", "pk")
        verbose_name = "Template"
        verbose_name_plural = "Templates"

    def __str__(self):
        return self.nom


class DocumentTemplateDemarche(models.Model):
    id = models.AutoField(primary_key=True)
    id_template = models.ForeignKey(
        DocumentTemplate, models.CASCADE, db_column="id_template", related_name="liens_demarches",
        verbose_name="Template",
    )
    id_demarche = models.ForeignKey(
        "autorisations.Demarche", models.CASCADE, db_column="id_demarche",
        related_name="liens_templates_generation", verbose_name="Démarche",
    )

    class Meta:
        managed = False
        db_table = '"generation"."document_template_demarche"'
        constraints = [models.UniqueConstraint(
            fields=("id_template", "id_demarche"), name="generation_template_demarche_unique",
        )]
        verbose_name = "Template demarche"
        verbose_name_plural = "Templates demarches"

    def __str__(self):
        return f"{self.id_template} — {self.id_demarche}"


class TemplateBalise(models.Model):
    """Photographie des codes détectés, synchronisée exclusivement par analyse."""

    id = models.AutoField(primary_key=True)
    id_template = models.ForeignKey(
        DocumentTemplate, models.CASCADE, db_column="id_template", related_name="balises_detectees",
    )
    code = models.CharField(max_length=150)
    required = models.BooleanField(default=False, verbose_name="Obligatoire dans ce template")
    id_balise = models.ForeignKey(
        Balise, models.SET_NULL, db_column="id_balise", null=True, blank=True,
    )

    valeur_defaut = models.JSONField(null=True, blank=True, default=None)

    def clean(self):
        super().clean()
        if self.code == 'document.numero' and not self.required:
            raise ValidationError({'required': 'Le numéro du document reste obligatoire dans ce template.'})

    class Meta:
        managed = False
        db_table = '"generation"."template_balise"'
        verbose_name = 'Balise détectée dans un template'
        verbose_name_plural = 'Balises détectées dans les templates'
        ordering = ("code",)
        constraints = [models.UniqueConstraint(
            fields=("id_template", "code"), name="generation_template_balise_unique",
        )]

    def __str__(self):
        return self.code


class DocumentGeneration(models.Model):
    id_template = models.ForeignKey(DocumentTemplate, models.SET_NULL, db_column='id_template',
                                   null=True, blank=True, related_name='generations')
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier',
                                  related_name='documents_generes')
    id_document = models.OneToOneField('autorisations.Document', models.RESTRICT, db_column='id_document',
                                      related_name='generation')
    id_document_signe = models.ForeignKey('autorisations.Document', models.RESTRICT,
        db_column='id_document_signe', null=True, blank=True, related_name='sources_generees',
        verbose_name='Acte signé issu du Word')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                             db_column='id_user', related_name='documents_generes')
    date = models.DateTimeField(default=timezone.now)
    context_snapshot = models.JSONField(encoder=DjangoJSONEncoder)
    template_snapshot = models.JSONField()
    file_corrections = models.JSONField(default=list, blank=True)
    circuit_events = models.JSONField(default=list, blank=True, verbose_name='Historique des remplacements de projet')
    id_numero = models.ForeignKey('DocumentNumberReservation', models.RESTRICT, db_column='id_numero',
                                 null=True, blank=True, related_name='generations')

    class Meta:
        managed = False
        db_table = '"generation"."document_generation"'
        verbose_name = 'Génération de document'
        verbose_name_plural = 'Historique des générations'
        ordering = ('-date', '-pk')

    def __str__(self):
        return f'Génération {self.pk} — dossier {self.id_dossier_id}'


class FicheSuivi(models.Model):
    """Une fiche vivante par dossier ; le chemin reste porté par Document."""

    class Statut(models.TextChoices):
        EN_ATTENTE = 'en_attente', 'En attente'
        EN_COURS = 'en_cours', 'En cours'
        SYNCHRONISE = 'synchronise', 'Synchronisée'
        A_VERIFIER = 'a_verifier', 'À vérifier'
        ERREUR = 'erreur', 'Erreur'

    id = models.AutoField(primary_key=True)
    id_dossier = models.OneToOneField('autorisations.Dossier', models.CASCADE,
        db_column='id_dossier', related_name='fiche_suivi')
    id_template = models.ForeignKey(DocumentTemplate, models.RESTRICT, db_column='id_template',
        related_name='fiches_suivi')
    id_generation = models.OneToOneField(DocumentGeneration, models.RESTRICT,
        db_column='id_generation', null=True, blank=True, related_name='fiche_suivi')
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.EN_ATTENTE)
    revision_demandee = models.PositiveBigIntegerField(default=1)
    revision_traitee = models.PositiveBigIntegerField(default=0)
    prochaine_tentative = models.DateTimeField(default=timezone.now)
    reserve_jusqua = models.DateTimeField(null=True, blank=True)
    reservation_token = models.UUIDField(null=True, blank=True)
    tentatives = models.PositiveIntegerField(default=0)
    derniere_reussite = models.DateTimeField(null=True, blank=True)
    derniere_erreur = models.TextField(blank=True, default='')
    controles = models.JSONField(default=dict, blank=True)
    template_snapshot = models.JSONField(default=dict, blank=True)
    operation_en_cours = models.JSONField(default=dict, blank=True)
    empreinte_fichier = models.CharField(max_length=64, blank=True, default='')
    empreinte_sources = models.CharField(max_length=64, blank=True, default='')
    etat_cycle = models.CharField(max_length=20, default='actif', choices=[
        ('actif', 'En instruction'), ('signature', 'Dépôt en cours'),
        ('signe', 'Fiche signée'), ('reouverture', 'Réouverture en cours')])
    id_document_signe = models.ForeignKey('autorisations.Document', models.RESTRICT,
        db_column='id_document_signe', null=True, blank=True, related_name='fiches_suivi_signees')
    operation_cycle = models.JSONField(default=dict, blank=True)
    numero_cycle = models.PositiveIntegerField(default=1)
    id_deposant = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
        db_column='id_deposant', related_name='fiches_suivi_deposees')
    date_creation = models.DateTimeField(default=timezone.now)
    date_modification = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        errors = {}
        if self.id_template_id and self.id_template.usage != DocumentTemplate.Usage.FICHE_SUIVI:
            errors['id_template'] = 'Choisissez un template de fiche de suivi.'
        if self.id_generation_id:
            if (self.id_generation.id_dossier_id != self.id_dossier_id
                    or self.id_generation.id_template_id != self.id_template_id):
                errors['id_generation'] = 'La génération doit appartenir au même dossier et au même template.'
        if bool(self.reserve_jusqua) != bool(self.reservation_token):
            errors['reservation_token'] = 'Le jeton et l’échéance de réservation doivent être renseignés ensemble.'
        if errors:
            raise ValidationError(errors)

    class Meta:
        managed = False
        db_table = '"generation"."fiche_suivi"'
        verbose_name = 'Fiche de suivi'
        verbose_name_plural = 'Fiches de suivi'
        constraints = [models.CheckConstraint(condition=Q(revision_traitee__lte=models.F('revision_demandee')),
            name='fiche_suivi_revisions_check')]

    def __str__(self):
        return f'Fiche de suivi — dossier {self.id_dossier_id}'


class DocumentTag(models.Model):
    code = models.CharField(max_length=200, unique=True)
    libelle = models.CharField(max_length=200)
    obligatoire = models.BooleanField(null=True, blank=True, default=None)
    source = models.CharField(max_length=20, default='AGIDA', choices=[('AGIDA', 'Information AGIDA'), ('FORMULAIRE', 'Information du formulaire'), ('MANUELLE', 'Saisie manuelle')])
    traitement = models.CharField(max_length=30, blank=True, default='')
    source_propriete = models.CharField(max_length=200, unique=True, null=True, blank=True,
        error_messages={'unique': 'Cette information AGIDA est déjà utilisée par un autre tag.'})

    class Meta:
        managed = False
        db_table = '"generation"."document_tag"'
        ordering = ['code']
        verbose_name = 'Tag Word'
        verbose_name_plural = 'Tags Word'

    def clean(self):
        from document_generation.services.tracking.configuration import validate_sources
        if self.source == 'AGIDA':
            validate_sources({self.code: self.source_propriete})
            if self.traitement:
                raise ValidationError('Une source AGIDA ne doit pas avoir de traitement formulaire.')
        elif self.source == 'FORMULAIRE':
            if self.source_propriete or self.traitement not in ('date_periode', 'localisation', 'secteurs_intersectes'):
                raise ValidationError('Choisissez une information du formulaire disponible, sans source AGIDA.')
            if not re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*', self.code or ''):
                raise ValidationError('Nom de tag invalide.')
        elif self.source == 'MANUELLE':
            if self.source_propriete or self.traitement:
                raise ValidationError('Un tag manuel ne doit avoir aucune source automatique ni traitement.')
            validate_sources({self.code: {'origine': 'MANUELLE'}})
        else:
            raise ValidationError('Origine du tag invalide.')


class FicheSuiviExportPdf(models.Model):
    id = models.AutoField(primary_key=True)
    id_fiche = models.ForeignKey(FicheSuivi, models.CASCADE, db_column='id_fiche', related_name='exports_pdf')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, db_column='id_user')
    generation_id = models.IntegerField()
    source = models.TextField()
    statut = models.CharField(max_length=20, default='en_attente')
    cible = models.TextField(blank=True, default='')
    empreinte_source = models.CharField(max_length=64, blank=True, default='')
    empreinte_pdf = models.CharField(max_length=64, blank=True, default='')
    erreur = models.TextField(blank=True, default='')
    date_creation = models.DateTimeField(default=timezone.now)
    date_debut = models.DateTimeField(null=True, blank=True)
    date_fin = models.DateTimeField(null=True, blank=True)
    duree_secondes = models.FloatField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = '"generation"."fiche_suivi_export_pdf"'
        ordering = ['-id']


class DocumentTagSourceChamp(models.Model):
    id_tag = models.ForeignKey(DocumentTag, models.CASCADE, db_column='id_tag', related_name='sources_champs')
    id_demarche = models.ForeignKey('autorisations.Demarche', models.RESTRICT, db_column='id_demarche')
    id_champ = models.ForeignKey('autorisations.Champ', models.RESTRICT, db_column='id_champ', related_name='+')
    role = models.CharField(max_length=5, choices=[('debut', 'Début'), ('fin', 'Fin')])

    class Meta:
        managed = False
        db_table = '"generation"."document_tag_source_champ"'
        constraints = [models.UniqueConstraint(fields=['id_tag', 'id_demarche', 'id_champ', 'role'], name='tag_source_champ_role_unique')]


class FicheSuiviSynchronisation(models.Model):
    """Reservation du passage global, independante de la synchronisation DN."""
    id = models.IntegerField(primary_key=True, default=1)
    derniere_execution = models.DateTimeField(null=True, blank=True)
    reserve_jusqua = models.DateTimeField(null=True, blank=True)
    reservation_token = models.UUIDField(null=True, blank=True)
    derniere_erreur = models.TextField(default='', blank=True)

    class Meta:
        managed = False
        db_table = '"generation"."fiche_suivi_synchronisation"'
        verbose_name = 'Synchronisation globale des fiches de suivi'
        verbose_name_plural = 'Synchronisation globale des fiches de suivi'


class ManualActPreparation(models.Model):
    # Table pilote DEV : laisser PostgreSQL appliquer les FK du script 0026.
    # Le collecteur Django ne doit pas interroger cette table absente en PROD.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.DO_NOTHING, db_column='id_dossier')
    id_nature = models.ForeignKey('autorisations.DocumentNature', models.DO_NOTHING, db_column='id_nature')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.DO_NOTHING, db_column='id_user')
    numero = models.CharField(max_length=150)
    origine = models.CharField(max_length=10)
    source = models.CharField(max_length=80, blank=True, default='')
    etat = models.CharField(max_length=10, default='ACTIVE')
    id_document = models.ForeignKey('autorisations.Document', models.DO_NOTHING, null=True, blank=True, db_column='id_document')
    date = models.DateTimeField(default=timezone.now)
    date_fin = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = '"generation"."preparation_acte_manuel"'
        verbose_name = 'Préparation manuelle d’acte'
        verbose_name_plural = 'Préparations manuelles d’actes'

    def __str__(self):
        return self.numero


class DocumentNumberReservation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id_template = models.ForeignKey(DocumentTemplate, models.RESTRICT, db_column='id_template')
    id_nature = models.ForeignKey('autorisations.DocumentNature', models.RESTRICT, db_column='id_nature')
    id_dossier = models.ForeignKey('autorisations.Dossier', models.RESTRICT, db_column='id_dossier')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.RESTRICT, db_column='id_user')
    numero = models.CharField(max_length=150)
    origine = models.CharField(max_length=10, choices=(('GENERE','Généré'),('RECUPERE','Récupéré'),('SAISI','Saisi manuellement')))
    source = models.CharField(max_length=80, blank=True, default='')
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = '"generation"."numero_reservation"'
        verbose_name = 'Numéro réservé pour génération'
        verbose_name_plural = 'Numéros réservés pour génération'

    def __str__(self):
        return self.numero
