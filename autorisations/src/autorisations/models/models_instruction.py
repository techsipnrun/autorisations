from django.db import models

from django.apps import apps
from django.utils import timezone
from django.contrib.postgres.fields import ArrayField

from .models_avis import Avis

from .models_utilisateurs import Groupeinstructeur, Instructeur


class ChampType(models.Model):
    id = models.AutoField(primary_key=True)
    type = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."champ_type"'

    def __str__(self):
        return self.type


class EtatDemande(models.Model):
    id = models.AutoField(primary_key=True)
    nom = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."etat_demande"'

    def __str__(self):
        return self.nom.capitalize()


class EtatDemarche(models.Model):
    id = models.AutoField(primary_key=True)
    nom = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."etat_demarche"'

    def __str__(self):
        return self.nom.capitalize()


class EtatDossier(models.Model):
    id = models.AutoField(primary_key=True)
    nom = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."etat_dossier"'

    def __str__(self):
        return self.nom.capitalize()
    

class EtapeDossier(models.Model):
    id = models.AutoField(primary_key=True)
    etape = models.CharField(unique=True)
    est_archivage = models.BooleanField(default=False, verbose_name="Étape d’archivage")

    class Meta:
        managed = False
        db_table = '"instruction"."etape_dossier"'

    def __str__(self):
        return self.etape


class Priorite(models.Model):
    id = models.AutoField(primary_key=True)
    niveau = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."priorite"'

    def __str__(self):
        return self.niveau.capitalize()


class DemandeType(models.Model):
    id = models.AutoField(primary_key=True)
    type = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."demande_type"'

    def __str__(self):
        return self.type


class Groupe(models.Model):
    id = models.AutoField(primary_key=True)
    nom = models.CharField()

    class Meta:
        managed = False
        db_table = '"instruction"."groupe"'

    def __str__(self):
        return self.nom


class Demarche(models.Model):
    class FormatDecision(models.TextChoices):
        AUTORISATION = "Autorisation", "Autorisation"
        AVIS_SIMPLE = "Avis simple", "Avis simple"
        AVIS_CONFORME = "Avis conforme", "Avis conforme"

    SERVICE_CHOICES = [
        ("SAADD", "SAADD"),
        ("SPPN", "SPPN"),
    ]

    id = models.AutoField(primary_key=True)
    id_ds = models.CharField(blank=True, null=True)
    numero = models.IntegerField(unique=True)
    titre = models.CharField()
    id_etat = models.ForeignKey(EtatDemarche, models.RESTRICT, db_column='id_etat')
    date_creation = models.DateTimeField()
    date_derniere_modif = models.DateTimeField()
    description = models.CharField(blank=True, null=True)
    delais_jours_instruction = models.IntegerField(blank=True, null=True)
    format_decision = models.CharField(
        "Format de décision", max_length=20, choices=FormatDecision.choices, blank=True, null=True,
    )
    type = models.CharField(blank=True, null=True)
    service = models.CharField(max_length=10, choices=SERVICE_CHOICES, default="SAADD")
    
    actualisation_statut = models.CharField(max_length=20, blank=True, null=True)
    actualisation_date = models.DateTimeField(blank=True, null=True)
    actualisation_message = models.CharField(blank=True, null=True)


    class Meta:
        managed = False
        db_table = '"instruction"."demarche"'

    def __str__(self):
        return f"Demarche {self.numero} - {self.titre}"


class DossierType(models.Model):
    id = models.AutoField(primary_key=True)
    type = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"instruction"."dossier_type"'

    def __str__(self):
        return self.type


class EnsembleDossiers(models.Model):
    id = models.AutoField(primary_key=True)
    date_creation = models.DateTimeField(default=timezone.now)
    cree_par = models.ForeignKey(
        Instructeur, models.SET_NULL, db_column="cree_par", null=True, blank=True,
        related_name="ensembles_dossiers_crees",
    )

    class Meta:
        managed = False
        db_table = '"instruction"."ensemble_dossiers"'
        verbose_name = "Ensemble de dossiers"
        verbose_name_plural = "Ensembles de dossiers"

    def __str__(self):
        return f"Ensemble de dossiers {self.pk}"


class DemarcheDateActiviteChamp(models.Model):
    """Sources, ordonnées par priorité, de la date d'activité d'une démarche."""
    id = models.AutoField(primary_key=True)
    id_demarche = models.ForeignKey(
        Demarche, models.CASCADE, db_column="id_demarche", related_name="date_activite_champs",
    )
    id_champ = models.ForeignKey(
        "Champ", models.RESTRICT, db_column="id_champ", related_name="configurations_date_activite",
        null=True, blank=True,
    )
    source = models.CharField(max_length=10, default="dn")
    champ_dm = models.CharField(max_length=100, null=True, blank=True)
    ordre = models.PositiveSmallIntegerField(default=1)

    class Meta:
        managed = False
        db_table = '"instruction"."demarche_date_activite_champ"'
        ordering = ("ordre", "id")
        constraints = [
            models.UniqueConstraint(fields=["id_demarche", "id_champ"], name="demarche_date_activite_champ_unique"),
            models.UniqueConstraint(fields=["id_demarche", "ordre"], name="demarche_date_activite_ordre_unique"),
        ]


class DemarcheNomDossierRegle(models.Model):
    id = models.AutoField(primary_key=True)
    id_demarche = models.ForeignKey(
        Demarche, models.CASCADE, db_column="id_demarche", related_name="regles_nom_dossier",
    )
    libelle = models.CharField(max_length=150, blank=True)
    ordre = models.PositiveSmallIntegerField()
    actif = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = '"instruction"."demarche_nom_dossier_regle"'
        ordering = ("ordre", "id")
        constraints = [models.UniqueConstraint(
            fields=["id_demarche", "ordre"], name="demarche_nom_dossier_regle_ordre_unique",
        )]

    def __str__(self):
        return self.libelle or f"Règle {self.ordre} — {self.id_demarche.type}"


class DemarcheNomDossierElement(models.Model):
    id = models.AutoField(primary_key=True)
    id_regle = models.ForeignKey(
        DemarcheNomDossierRegle, models.CASCADE, db_column="id_regle", related_name="elements",
    )
    ordre = models.PositiveSmallIntegerField()
    type_element = models.CharField(max_length=20, choices=[
        ("texte", "Texte fixe"), ("champ_dn", "Champ DN"), ("champ_dm", "Champ DM"), ("attribut", "Donnée AGIDA"),
    ])
    texte = models.TextField(blank=True, null=True)
    id_champ = models.ForeignKey("Champ", models.RESTRICT, db_column="id_champ", null=True, blank=True)
    champ_dm = models.CharField(max_length=100, blank=True, null=True)
    attribut = models.CharField(max_length=80, blank=True, null=True)
    transformation = models.CharField(max_length=30, default="aucune", choices=[
        ("aucune", "Aucune"), ("majuscules", "MAJUSCULES"),
        ("minuscules", "minuscules"), ("date", "Date · JJ/MM/AAAA"),
        ("date_heure", "Date et heure · JJ/MM/AAAA HHhMM"),
        ("personnalisee", "Personnalisée"),
    ])
    configuration_transformation = models.JSONField(
        default=dict, blank=True,
        help_text='Correspondances valeur/texte et comportement sans correspondance pour la transformation personnalisée.',
    )

    class Meta:
        managed = False
        db_table = '"instruction"."demarche_nom_dossier_element"'
        ordering = ("ordre", "id")
        constraints = [models.UniqueConstraint(
            fields=["id_regle", "ordre"], name="demarche_nom_dossier_element_ordre_unique",
        )]

    def __str__(self):
        return self.texte or (self.id_champ.nom if self.id_champ_id else self.champ_dm or self.attribut) or "Élément"


class DemarcheDateActiviteConfiguration(models.Model):
    """Règles d'alerte visuelle de la date d'activité, par démarche."""
    id = models.AutoField(primary_key=True)
    id_demarche = models.OneToOneField(
        Demarche, models.CASCADE, db_column="id_demarche", related_name="configuration_date_activite",
    )
    delai_alerte_jours = models.PositiveSmallIntegerField(default=30)
    couleur_alerte = models.CharField(max_length=7, default="#d97706")
    couleur_passee = models.CharField(max_length=7, default="#b91c1c")

    class Meta:
        managed = False
        db_table = '"instruction"."demarche_date_activite_configuration"'


class DemarcheConfigurationTableau(models.Model):
    """Options d'affichage de la vue d'ensemble propres à une démarche."""
    id = models.AutoField(primary_key=True)
    id_demarche = models.OneToOneField(
        Demarche, models.CASCADE, db_column="id_demarche", related_name="configuration_tableau",
    )
    afficher_date_activite_dans_vue_ensemble = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = '"instruction"."demarche_configuration_tableau"'


class DemarcheColonneVueEnsemble(models.Model):
    """Affichage et libellé d'une colonne de vue, par démarche."""
    id = models.AutoField(primary_key=True)
    id_demarche = models.ForeignKey(
        Demarche, models.CASCADE, db_column="id_demarche", related_name="configurations_colonnes_vue_ensemble",
    )
    tableau = models.CharField(max_length=30)
    colonne = models.CharField(max_length=50)
    affiche = models.BooleanField(default=True)
    libelle_personnalise = models.CharField(max_length=150, null=True, blank=True)
    ordre = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = '"instruction"."demarche_colonne_vue_ensemble"'
        constraints = [
            models.UniqueConstraint(
                fields=["id_demarche", "tableau", "colonne"],
                name="demarche_colonne_vue_ensemble_unique",
            ),
        ]


class Dossier(models.Model):
    id = models.AutoField(primary_key=True)
    id_ds = models.CharField(unique=True, blank=True, null=True)
    id_etat_dossier = models.ForeignKey(EtatDossier, models.RESTRICT, db_column='id_etat_dossier')
    id_etape_dossier = models.ForeignKey(EtapeDossier, models.RESTRICT, db_column='id_etape_dossier', default=10)
    numero = models.IntegerField(unique=True)
    date_depot = models.DateTimeField()
    date_debut_activite = models.DateTimeField(blank=True, null=True)
    date_debut_instruction = models.DateTimeField(blank=True, null=True)
    date_fin_instruction = models.DateTimeField(blank=True, null=True)
    id_dossier_type = models.ForeignKey(DossierType, models.DO_NOTHING, db_column='id_dossier_type',blank=True)
    # id_ds_dossier_parent = models.CharField(blank=True, null=True)
    id_dossier_parent = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, db_column='id_dossier_parent', related_name='dossiers_enfants')
    id_ensemble_dossiers = models.ForeignKey(
        EnsembleDossiers, models.SET_NULL, db_column="id_ensemble_dossiers",
        null=True, blank=True, related_name="dossiers",
    )
    note = models.CharField(blank=True, null=True)
    nom_dossier = models.CharField()
    nom_dossier_genere = models.CharField(blank=True, null=True)
    nom_dossier_plus_parlant = models.CharField(blank=True, null=True)
    emplacement = models.CharField(unique=True)
    date_limite_traitement = models.DateTimeField()
    id_groupeinstructeur = models.ForeignKey(Groupeinstructeur, models.RESTRICT, db_column='id_groupeinstructeur')
    id_demarche = models.ForeignKey(Demarche, models.RESTRICT, db_column='id_demarche')
    geometrie = models.JSONField(blank=True, null=True)
    geometrie_modif = models.JSONField(blank=True, null=True)
    present_sur_ds = models.BooleanField(default=False)
    # relecture_juridique = models.BooleanField(default=False)

    actualisation_statut = models.CharField(max_length=20, blank=True, null=True)
    actualisation_date = models.DateTimeField(blank=True, null=True)
    actualisation_message = models.CharField(blank=True, null=True)


    class Meta:
        managed = False
        db_table = '"instruction"."dossier"'
        indexes = [
            models.Index(fields=['id_etat_dossier'], name='idx_dossier_id_etat'),
        ]

    @staticmethod
    def normaliser_emplacement(emplacement: str | None) -> str:
        if not emplacement:
            return "/"

        emplacement = emplacement.strip().replace("\\", "/")

        while "//" in emplacement:
            emplacement = emplacement.replace("//", "/")

        if not emplacement.endswith("/"):
            emplacement += "/"

        return emplacement

    def save(self, *args, **kwargs):
        self.emplacement = self.normaliser_emplacement(self.emplacement)
        super().save(*args, **kwargs)


    def __str__(self):
        return f"Dossier {self.nom_dossier}"

    @property
    def nom_affiche(self):
        return self.nom_dossier_plus_parlant or self.nom_dossier_genere or self.nom_dossier


class Demande(models.Model):
    id = models.AutoField(primary_key=True)
    id_etat_demande = models.ForeignKey(EtatDemande, models.RESTRICT, db_column='id_etat_demande')
    id_priorite = models.ForeignKey(Priorite, models.RESTRICT, db_column='id_priorite')
    id_demande_type = models.ForeignKey(DemandeType, models.RESTRICT, db_column='id_demande_type')
    date_depot = models.DateTimeField()
    date_fin_instruction = models.DateTimeField(blank=True, null=True)
    soumis_controle = models.BooleanField(default=False)
    id_dossier = models.ForeignKey(Dossier, models.CASCADE, db_column='id_dossier')
    suite_controle_conforme = models.BooleanField()
    numero_oscean = models.CharField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = '"instruction"."demande"'
        indexes = [
            models.Index(fields=['id_etat_demande'], name='idx_demande_id_etat'),
            models.Index(fields=['id_priorite'], name='idx_demande_id_priorite'),
        ]

    def __str__(self):
        return f"Demande {self.id} - {self.id_demande_type.type} (Dossier {self.id_dossier.numero})"


class Champ(models.Model):
    id = models.AutoField(primary_key=True)
    id_ds = models.CharField(unique=True, blank=True, null=True)
    nom = models.CharField()
    id_champ_type = models.ForeignKey(ChampType, models.RESTRICT, db_column='id_champ_type')
    description = models.CharField()
    id_demarche = models.ForeignKey(Demarche, models.SET_NULL, db_column='id_demarche', blank=True, null=True)
    requis = models.BooleanField()

    class Meta:
        managed = False
        db_table = '"instruction"."champ"'

    def __str__(self):
        return f"{self.nom} ({self.id_champ_type.type})"
    

class DemandeChamp(models.Model):
    id = models.AutoField(primary_key=True)
    valeur = models.CharField(blank=True, null=True)
    date_saisie = models.DateTimeField()
    geometrie = models.JSONField(blank=True, null=True)
    id_demande = models.ForeignKey(Demande, models.CASCADE, db_column='id_demande')
    id_champ = models.ForeignKey(Champ, models.CASCADE, db_column='id_champ')
    id_document = models.ForeignKey('autorisations.Document', models.SET_NULL, db_column='id_document', blank=True, null=True)

    class Meta:
        managed = False
        db_table = '"instruction"."demande_champ"'
        indexes = [
            models.Index(fields=['id_demande', 'id_champ'], name='idx_demande_champ_unique')
        ]

    def __str__(self):
        return f"Valeur '{self.valeur}' pour Demande {self.id_demande.id}"



class DossierChamp(models.Model):
    id = models.AutoField(primary_key=True)
    valeur = models.CharField(blank=True, null=True)
    date_saisie = models.DateTimeField()
    geometrie = models.JSONField(blank=True, null=True)
    geometrie_modif = models.JSONField(blank=True, null=True)
    id_dossier = models.ForeignKey(Dossier, models.CASCADE, db_column='id_dossier')
    id_champ = models.ForeignKey(Champ, models.CASCADE, db_column='id_champ')
    id_document = models.ForeignKey('autorisations.Document', models.CASCADE, db_column='id_document', blank=True, null=True)
    geometrie_a_saisir = models.BooleanField(default=False)
    ordre = models.IntegerField(default=0)

    class Meta:
        managed = False
        db_table = '"instruction"."dossier_champ"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_champ'], name='idx_dossier_champ_unique')
        ]

    def __str__(self):
        return f"'{self.id_champ.nom}' : Dossier {self.id_dossier.numero}"



class Message(models.Model):
    id = models.AutoField(primary_key=True)
    id_ds = models.CharField(blank=True, null=True)
    body = models.CharField()
    date_envoi = models.DateTimeField()
    piece_jointe = models.BooleanField()
    email_emetteur = models.CharField()
    id_dossier = models.ForeignKey(Dossier, models.CASCADE, db_column='id_dossier', blank=True, null=True)
    id_avis = models.ForeignKey(Avis, models.CASCADE, db_column='id_avis', blank=True, null=True)
    lu = models.BooleanField()

    class Meta:
        managed = False
        db_table = '"instruction"."message"'

    def __str__(self):
        return f"Message {self.id} de {self.email_emetteur}"


class DossierGroupe(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey(Dossier, models.CASCADE, db_column='id_dossier')
    id_groupe = models.ForeignKey(Groupe, models.CASCADE, db_column='id_groupe')

    class Meta:
        managed = False
        db_table = '"instruction"."dossier_groupe"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_groupe'], name='idx_dossier_groupe_unique')
        ]

    def __str__(self):
        return f"{self.id_dossier} : Groupe '{self.id_groupe.nom}'"


class Action(models.Model):
    id = models.AutoField(primary_key=True)
    action = models.CharField(max_length=255)

    class Meta:
        managed = False
        db_table = '"instruction"."action"'

    def __str__(self):
        return self.action


class DossierAction(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey(Dossier, models.CASCADE, db_column='id_dossier')
    date = models.DateTimeField(default=timezone.now)
    id_instructeur = models.ForeignKey(Instructeur, models.RESTRICT, db_column='id_instructeur')
    id_action = models.ForeignKey(Action, models.RESTRICT, db_column='id_action')
    description = models.TextField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = '"instruction"."dossier_actions"'

    def __str__(self):
        return (f"{self.id_action.action} - Dossier {self.id_dossier.numero} par {self.id_instructeur}")



def get_default_etape_en_reception():
    return EtapeDossier.objects.get(etape="En réception").id


class DossierManifSportive(models.Model):
    id = models.AutoField(primary_key=True)
    id_etape = models.ForeignKey(EtapeDossier, models.RESTRICT, db_column="id_etape", default=get_default_etape_en_reception)
    geometrie = models.JSONField(blank=True, null=True)
    emplacement = models.CharField()
    archive = models.BooleanField(default=False)
    coeur_de_parc = models.BooleanField(null=True, blank=True)
    id_groupeinstructeur = models.ForeignKey(Groupeinstructeur, models.RESTRICT, db_column="id_groupeinstructeur", blank=True, null=True,)

    nom_organisateur = models.TextField(blank=True, null=True)
    prenom_organisateur = models.TextField(blank=True, null=True)
    qualite_declarant = models.TextField(blank=True, null=True)
    structure = models.TextField(blank=True, null=True)
    adresse = models.TextField(blank=True, null=True)
    numero_telephone = models.TextField(blank=True, null=True)
    email_structure = models.TextField(blank=True, null=True)

    technique_nom = models.TextField(blank=True, null=True)
    technique_prenom = models.TextField(blank=True, null=True)
    technique_tel = models.TextField(blank=True, null=True)
    technique_email = models.TextField(blank=True, null=True)

    nom_dossier = models.TextField(blank=True, null=True)
    numero_dossier_declaration_manifestations = models.IntegerField(unique=True)
    etat_dossier = models.TextField(blank=True, null=True)
    date_depot = models.DateTimeField(blank=True, null=True)
    date_debut_evenement = models.DateTimeField(blank=True, null=True)
    date_fin_evenement = models.DateTimeField(blank=True, null=True)
    emprise_voie_publique = models.TextField(blank=True, null=True)
    evenement_competition = models.BooleanField(blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    observation = models.TextField(blank=True, null=True)
    activite = models.TextField(blank=True, null=True)
    affilie_federation_delegataire = models.BooleanField(blank=True, null=True)
    nombre_participants = models.IntegerField(blank=True, null=True)
    nombre_max_spectateurs = models.IntegerField(blank=True, null=True)
    nombre_organisateurs = models.IntegerField(blank=True, null=True)
    nombre_vehicules_accompagnement = models.IntegerField(blank=True, null=True)
    depart_groupe_participants = models.BooleanField(blank=True, null=True)
    circulation_groupee_participants = models.BooleanField(blank=True, null=True)
    respect_code_route = models.BooleanField(blank=True, null=True)
    priorite_passage = models.BooleanField(blank=True, null=True)
    usage_exclusif_temporaire_chaussee = models.BooleanField(blank=True, null=True)
    usage_privatif_chaussee = models.BooleanField(blank=True, null=True)
    precisions_voies_et_horaires = models.TextField(blank=True, null=True)
    vehicule_ouverture = models.BooleanField(blank=True, null=True)
    vehicule_tete_course = models.BooleanField(blank=True, null=True)
    vehicule_fin_course = models.BooleanField(blank=True, null=True)
    autres_vehicules_organisation = models.BooleanField(blank=True, null=True)
    nombre_signaleurs = models.IntegerField(blank=True, null=True)
    signaleurs_postes_fixes = models.IntegerField(blank=True, null=True)
    signaleurs_mobiles_voitures = models.IntegerField(blank=True, null=True)
    signaleurs_mobiles_motos = models.IntegerField(blank=True, null=True)
    encadrement_police_municipale = models.BooleanField(blank=True, null=True)
    details_encadrement_police_municipale = models.TextField(blank=True, null=True)
    convention_police_nationale = models.BooleanField(blank=True, null=True)
    details_convention_police_nationale = models.TextField(blank=True, null=True)
    nom_coordinateur_securite = models.TextField(blank=True, null=True)
    prenom_coordinateur_securite = models.TextField(blank=True, null=True)
    telephone_coordinateur_securite = models.TextField(blank=True, null=True)
    email_coordinateur_securite = models.TextField(blank=True, null=True)
    nom_contact = models.TextField(blank=True, null=True)
    prenom_contact = models.TextField(blank=True, null=True)
    telephone_contact = models.TextField(blank=True, null=True)
    autres_contacts_utiles = models.TextField(blank=True, null=True)
    budget_depasse_100k = models.BooleanField(blank=True, null=True)
    manifestation_lucrative_plus_1500 = models.BooleanField(blank=True, null=True)
    manifestation_titre_national_international = models.BooleanField(blank=True, null=True)
    manifestation_vehicules_hors_voies_ouvertes = models.BooleanField(blank=True, null=True)
    charte_dispense_natura_2000 = models.BooleanField(blank=True, null=True)
    lieux_pdesi = ArrayField(models.TextField(blank=True, null=True), blank=True, null=True)
    signataire_charte_balisage = models.BooleanField(blank=True, null=True)
    description_balisage = models.TextField(blank=True, null=True)

    class Meta:
        db_table = '"instruction"."dossier_manif_sportive"'
        managed = False


    @staticmethod
    def normaliser_emplacement(emplacement: str | None) -> str:
        if not emplacement:
            return "/"

        emplacement = emplacement.strip().replace("\\", "/")

        while "//" in emplacement:
            emplacement = emplacement.replace("//", "/")

        if not emplacement.endswith("/"):
            emplacement += "/"

        return emplacement

    def save(self, *args, **kwargs):
        self.emplacement = self.normaliser_emplacement(self.emplacement)
        super().save(*args, **kwargs)


    def __str__(self):
        return f"{self.nom_dossier}"


class DossierNote(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey(
        Dossier, models.CASCADE, db_column='id_dossier', null=True, blank=True
    )
    id_dossier_manif_sportive = models.ForeignKey(
        DossierManifSportive,
        models.CASCADE,
        db_column='id_dossier_manif_sportive',
        null=True,
        blank=True,
    )
    id_instructeur = models.ForeignKey(Instructeur, models.RESTRICT, db_column='id_instructeur')
    note = models.TextField()
    date = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = '"instruction"."dossier_notes"'
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(id_dossier__isnull=False, id_dossier_manif_sportive__isnull=True)
                    | models.Q(id_dossier__isnull=True, id_dossier_manif_sportive__isnull=False)
                ),
                name="dossier_notes_exactement_un_dossier_chk",
            )
        ]

    def __str__(self):
        dossier = (
            f"DN {self.id_dossier.numero}"
            if self.id_dossier_id
            else f"DM {self.id_dossier_manif_sportive.numero_dossier_declaration_manifestations}"
        )
        return f"Note - Dossier {dossier} par {self.id_instructeur}"


class DossierManifestationLiaison(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.OneToOneField(Dossier, on_delete=models.CASCADE, db_column='id_dossier', unique=True)
    id_dossier_manif = models.OneToOneField(DossierManifSportive, on_delete=models.CASCADE, db_column='id_dossier_manif', unique=True)

    class Meta:
        db_table = '"instruction"."dossier_manifestation_liaison"'
        managed = False

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        Dossier.objects.filter(pk=self.id_dossier_id).update(
            nom_dossier_plus_parlant=self.id_dossier_manif.nom_dossier
        )

        # Une fois les dossiers liés, le dossier DN devient la source de vérité
        # pour le groupe instructeur du dossier complet.
        groupe_instructeur_dn_id = Dossier.objects.filter(
            pk=self.id_dossier_id
        ).values_list("id_groupeinstructeur_id", flat=True).get()
        DossierManifSportive.objects.filter(pk=self.id_dossier_manif_id).update(
            id_groupeinstructeur_id=groupe_instructeur_dn_id
        )

        # La liaison peut être créée depuis plusieurs synchronisations et vues.
        # Centraliser ici le transfert garantit l'union des affectations DM/DN
        # quel que soit le chemin ayant créé la liaison.
        dossier_dm_instructeur = apps.get_model(
            "autorisations", "DossierManifSportiveInstructeur"
        )
        dossier_instructeur = apps.get_model("autorisations", "DossierInstructeur")
        instructeur_ids = set(dossier_dm_instructeur.objects.filter(
            id_dossier_manif_sportive_id=self.id_dossier_manif_id
        ).values_list("id_instructeur_id", flat=True))
        instructeur_ids_deja_presents = set(dossier_instructeur.objects.filter(
            id_dossier_id=self.id_dossier_id,
            id_instructeur_id__in=instructeur_ids,
        ).values_list("id_instructeur_id", flat=True))
        dossier_instructeur.objects.bulk_create(
            [
                dossier_instructeur(id_dossier_id=self.id_dossier_id, id_instructeur_id=instructeur_id,)
                for instructeur_id in instructeur_ids - instructeur_ids_deja_presents
            ]
        )

    def __str__(self):
        return f"Lien {self.id_dossier} ↔ {self.id_dossier_manif}"



class SynchronisationEtat(models.Model):
    id = models.IntegerField(primary_key=True)
    en_cours = models.BooleanField(default=False)
    date_maj = models.DateTimeField(null=True, blank=True)  # Dernier succès
    date_derniere_tentative = models.DateTimeField(null=True, blank=True)  # Dernier lancement
    dernier_statut = models.CharField(
        max_length=20,
        choices=[("ok", "Succès"), ("erreur", "Erreur"), ("inconnu", "Inconnu")],
        default="inconnu",
    )

    class Meta:
        db_table = '"instruction"."synchronisation_etat"'
        managed = False

    def __str__(self):
        return "En cours" if self.en_cours else "Libre"
    

class AvisManifSportive(models.Model):
    id = models.AutoField(primary_key=True)
    id_avis_manif_sportive = models.IntegerField()
    # Un dossier DM peut avoir plusieurs demandes d'avis successives.
    # La base autorise déjà cette cardinalité (certains dossiers possèdent
    # effectivement plusieurs lignes) : elle ne doit donc pas être modélisée
    # comme une relation OneToOne côté Django.
    id_dossier_manif_sportive = models.ForeignKey(
        DossierManifSportive,
        on_delete=models.CASCADE,
        db_column='id_dossier_manif_sportive',
        to_field='id',
        related_name='avis',
        null=True,
        blank=True,
    )
    etat = models.TextField(null=True, blank=True)
    service = models.TextField(null=True, blank=True)
    date_demande = models.DateTimeField(null=True, blank=True)
    date_reponse = models.DateTimeField(null=True, blank=True)
    reponse_avis = models.TextField(null=True, blank=True)  #favorable, défavorable, non concerné, null
    prescriptions = models.TextField(null=True, blank=True)
    objet_demande = models.TextField(null=True, blank=True)

    class Meta:
        managed = False  # la table existe déjà dans la base
        db_table = 'instruction"."avis_manif_sportive'

    def __str__(self):
        return f"Avis {self.id_avis_manif_sportive} (Manifestation sportive) pour {self.id_dossier_manif_sportive.nom_dossier}"


class ChangementEtape(models.Model):
    id = models.AutoField(primary_key=True)
    action = models.TextField(unique=True)
    code = models.TextField(unique=True, null=True, blank=True)

    def get_url_name(self):
        return f"{self.code}_url" if self.code else None

    class Meta:
        managed = False
        db_table = '"instruction"."changement_etape"'

    def __str__(self):
        return self.action
    

class ActionsPriorites(models.Model):
    code = models.CharField(max_length=12, primary_key=True)
    niveaux = models.JSONField(default=list)

    class Meta:
        managed = False
        db_table = '"instruction"."actions_priorites"'
        verbose_name = "Priorités des actions possibles"


class ActionsPossibles(models.Model):
    TYPE_MANIF_SPORTIVE_CHOICES = [
        ("Dossier DN", "Dossier DN"),
        ("Dossier DM", "Dossier DM"),
        ("Dossier complet", "Dossier complet"),
    ]

    id = models.AutoField(primary_key=True)
    id_etape = models.ForeignKey(EtapeDossier, models.CASCADE, db_column="id_etape", related_name="actions_possibles",)
    id_demarche = models.ForeignKey(Demarche, models.CASCADE, db_column="id_demarche", null=True, blank=True, related_name="actions_possibles",)
    id_changement_etape = models.ForeignKey(ChangementEtape, models.CASCADE, db_column="id_changement_etape", related_name="actions_possibles",)
    id_groupe_instructeur = models.ForeignKey(Groupeinstructeur, models.CASCADE, db_column="id_groupe_instructeur", null=True, blank=True, related_name="actions_possibles",)
    present_sur_dn = models.BooleanField()
    coeur_de_parc = models.BooleanField(null=True, blank=True)
    type_manif_sportive = models.CharField(max_length=20, choices=TYPE_MANIF_SPORTIVE_CHOICES, null=True, blank=True,)

    class Meta:
        managed = False
        db_table = '"instruction"."actions_possibles"'
        verbose_name = "Action possible"
        verbose_name_plural = "Actions possibles"

        constraints = [
            models.UniqueConstraint(
                fields=["id_etape", "id_demarche", "id_changement_etape", "id_groupe_instructeur", "present_sur_dn",],
                name="actions_possibles_unique_present_sur_dn",
            ),
            models.UniqueConstraint(
                fields=["id_etape", "id_demarche", "id_changement_etape", "id_groupe_instructeur", "coeur_de_parc", "type_manif_sportive",],
                name="actions_possibles_unique_coeur_type_manif",
            ),
        ]
        indexes = [
            models.Index(fields=["id_etape"], name="idx_actions_possibles_etape"),
            models.Index(fields=["id_demarche"], name="idx_actions_possibles_demarche"),
            models.Index(fields=["id_changement_etape"], name="idx_actions_changement_etape"),
            models.Index(fields=["id_groupe_instructeur"], name="idx_actions_groupe_instru"),
        ]

    def __str__(self):
        return f"{self.id_demarche} ( Étape '{self.id_etape}' - Groupe Instructeur '{self.id_groupe_instructeur}') -> {self.id_changement_etape}"
