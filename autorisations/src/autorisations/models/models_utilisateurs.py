from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.contrib.postgres.fields import ArrayField


class AgentAutorisations(models.Model):
    id = models.AutoField(primary_key=True)
    acronyme = models.CharField(blank=True, null=True)
    nom = models.CharField(blank=True, null=True)
    prenom = models.CharField(blank=True, null=True)
    mail_1 = models.CharField(blank=True, null=True)
    mail_2 = models.CharField(blank=True, null=True)
    actif = models.BooleanField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."agent_autorisations"'
        verbose_name_plural = "Agents Autorisations"

    def __str__(self):
        return f"{self.nom} {self.prenom}" if self.nom and self.prenom else f"Agent {self.id}"


class AgentAutorisationsUpdateLog(models.Model):
    last_update = models.DateTimeField(blank=True, null=True, default=models.functions.Now)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."agent_autorisations_update_log"'

    def __str__(self):
        return f"Last update: {self.last_update}"


class TypeContactExterne(models.Model):
    id = models.AutoField(primary_key=True)
    type = models.CharField(unique=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."type_contact_externe"'

    def __str__(self):
        return self.type


def _valeur_contact_affichee(contact, champ):
    """Le raccourci est réservé à l'affichage, sans altérer l'identité d'origine."""
    lire = contact.get if isinstance(contact, dict) else lambda cle: getattr(contact, cle, None)
    return (lire("raison_sociale_raccourci") or "").strip() or lire(champ) or ""


def raison_sociale_affichee(contact):
    return _valeur_contact_affichee(contact, "raison_sociale")


def organisation_affichee(contact):
    return _valeur_contact_affichee(contact, "organisation")


class ContactExterne(models.Model):
    id = models.AutoField(primary_key=True)
    email = models.CharField(blank=True, null=True)
    id_type = models.ForeignKey(TypeContactExterne, models.RESTRICT, db_column='id_type')
    nom = models.CharField(blank=True, null=True)
    prenom = models.CharField(blank=True, null=True)
    adresse = models.CharField(blank=True, null=True)
    telephone = models.CharField(blank=True, null=True)
    siret = models.CharField(blank=True, null=True)
    organisation = models.CharField(blank=True, null=True)
    raison_sociale = models.CharField(blank=True, null=True)
    raison_sociale_raccourci = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        managed = False
        db_table = '"utilisateurs"."contact_externe"'
        constraints = [
            models.UniqueConstraint(fields=['email', 'id_type', 'siret'], name='contact_externe_email_type_siret_unique'),
            models.UniqueConstraint(fields=["email", "id_type"], condition=Q(siret__isnull=True) & ~Q(email="") & Q(email__isnull=False), name="contact_externe_unique_email_type_when_siret_null",),
            models.CheckConstraint(
                condition=(
                    (Q(nom__isnull=False) & Q(prenom__isnull=False))
                    | Q(raison_sociale__isnull=False)
                ),
                name="contact_externe_identite_check",
            ),
        ]
    
    @property
    def raison_sociale_affichee(self):
        return raison_sociale_affichee(self)

    @property
    def organisation_affichee(self):
        return organisation_affichee(self)

    def get_display_name(self):
        """
        Retourne un affichage lisible selon les infos disponibles.
        """
        if self.nom and self.prenom:
            if self.raison_sociale_affichee:
                return f"{self.nom} {self.prenom} ({self.raison_sociale_affichee})"
            return f"{self.nom} {self.prenom}"
        if self.raison_sociale_affichee:
            return self.raison_sociale_affichee
        if self.organisation_affichee:
            return self.organisation_affichee
        return self.email or f"Contact {self.id}"
    

    def __str__(self):
        if self.id_type.type != 'Autre' :
            if self.nom and self.prenom :
                return f"{self.nom} {self.prenom}"
            elif self.raison_sociale_affichee:
                return self.raison_sociale_affichee
            elif self.organisation_affichee:
                return self.organisation_affichee
            elif self.email :
                return f"{self.email}"
            else :
                return f"Non renseigné"

        else :
            if self.nom and self.prenom :
                return f"{self.nom} {self.prenom}"
            elif self.raison_sociale_affichee:
                return self.raison_sociale_affichee
            elif self.organisation_affichee:
                return self.organisation_affichee
            elif self.email :
                return f"{self.email}"
            else :
                return f"Non renseigné"


class DossierInterlocuteur(models.Model):
    id = models.AutoField(primary_key=True)
    id_interlocuteur_ds = models.CharField(unique=True, blank=True, null=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier')
    id_demandeur_intermediaire = models.ForeignKey(ContactExterne, models.SET_NULL, db_column='id_demandeur_intermediaire', blank=True, null=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_interlocuteur"'

    def __str__(self):
        if self.id_demandeur_intermediaire :
            return f"{self.id_dossier} - Demandeur intermédiaire : {self.id_demandeur_intermediaire.prenom} {self.id_demandeur_intermediaire.nom}"
        return f"{self.id_dossier} - Pas de demandeur intermédiaire"


class DossierBeneficiaire(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier_interlocuteur = models.ForeignKey(DossierInterlocuteur, models.CASCADE, db_column='id_dossier_interlocuteur')
    id_beneficiaire = models.ForeignKey(ContactExterne, models.RESTRICT, db_column='id_beneficiaire')

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_beneficiaire"'

    def __str__(self):

        if (self.id_dossier_interlocuteur.id_demandeur_intermediaire != None) :
            return (
                f"Bénéficiaire {self.id_beneficiaire.prenom} {self.id_beneficiaire.nom} - "
                f"Demandeur Intermédiaire {self.id_dossier_interlocuteur.id_demandeur_intermediaire.prenom} {self.id_dossier_interlocuteur.id_demandeur_intermediaire.nom} : "
                f"{self.id_dossier_interlocuteur.id_dossier}"
            )
        return (
                f"Bénéficiaire {self.id_beneficiaire.prenom} {self.id_beneficiaire.nom} : "
                f"{self.id_dossier_interlocuteur.id_dossier}"
            )


class Instructeur(models.Model):
    id = models.AutoField(primary_key=True)
    id_ds = models.CharField(unique=True, blank=True, null=True)
    email = models.CharField(unique=True)
    signature_png = models.BinaryField(null=True, blank=True, editable=False)
    signature_modifiee_le = models.DateTimeField(null=True, blank=True, editable=False)
    id_agent_autorisations = models.ForeignKey(AgentAutorisations, models.RESTRICT, db_column='id_agent_autorisations', null=True, blank=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."instructeur"'

    def __str__(self):
        if self.id_agent_autorisations :
            return f"{self.id_agent_autorisations.nom} {self.id_agent_autorisations.prenom}"
        else :
            return self.email


class DestinataireNotification(models.Model):
    """Adresse générique proposée uniquement dans les notifications manuelles."""

    id = models.AutoField(primary_key=True)
    libelle = models.CharField(max_length=150)
    email = models.EmailField(max_length=254, unique=True)
    actif = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."destinataire_notification"'
        ordering = ("libelle", "email")
        verbose_name = "Destinataire de notification"
        verbose_name_plural = "Destinataires de notification"

    def __str__(self):
        return self.libelle


class Equipe(models.Model):
    id = models.AutoField(primary_key=True)
    nom = models.CharField(max_length=100, unique=True)
    raccourci_nom = models.CharField(max_length=100, null=True, blank=True)
    email = models.EmailField(max_length=254, null=True, blank=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."equipe"'
        ordering = ['nom']
        verbose_name = 'équipe'
        verbose_name_plural = 'équipes'

    def __str__(self):
        return self.nom


class Groupeinstructeur(models.Model):
    id = models.AutoField(primary_key=True)
    nom = models.CharField(unique=True)
    id_equipe = models.ForeignKey(Equipe, models.SET_NULL, db_column='id_equipe', blank=True, null=True)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."groupeinstructeur"'

    def __str__(self):
        return self.nom


class GroupeinstructeurDemarche(models.Model):
    id = models.AutoField(primary_key=True)
    id_groupeinstructeur_ds = models.CharField(unique=True, blank=True, null=True)
    id_groupeinstructeur = models.ForeignKey(Groupeinstructeur, models.CASCADE, db_column='id_groupeinstructeur')
    id_demarche = models.ForeignKey('autorisations.Demarche', models.CASCADE, db_column='id_demarche')
    est_groupe_par_defaut = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."groupeinstructeur_demarche"'
        indexes = [
            models.Index(fields=['id_demarche', 'id_groupeinstructeur'], name='idx_Grpinstru_DemarcheUnique')
        ]

    def __str__(self):
        suffixe = " (par défaut)" if self.est_groupe_par_defaut else ""
        return f"Groupe {self.id_groupeinstructeur.nom} - Démarche {self.id_demarche.id}{suffixe}"


class GroupeinstructeurInstructeur(models.Model):
    id = models.AutoField(primary_key=True)
    id_groupeinstructeur = models.ForeignKey(Groupeinstructeur, models.CASCADE, db_column='id_groupeinstructeur')
    id_instructeur = models.ForeignKey(Instructeur, models.CASCADE, db_column='id_instructeur')

    class Meta:
        managed = False
        db_table = '"utilisateurs"."groupeinstructeur_instructeur"'
        indexes = [
            models.Index(fields=['id_groupeinstructeur', 'id_instructeur'], name='idx_GrpInstru_instru_unique')
        ]

    def __str__(self):
        if self.id_instructeur.id_agent_autorisations :
            return f"{self.id_instructeur.id_agent_autorisations.nom} {self.id_instructeur.id_agent_autorisations.prenom} dans {self.id_groupeinstructeur.nom}"
        else:
            return f"{self.id_instructeur.email} dans {self.id_groupeinstructeur.nom}"


class DossierInstructeur(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(Instructeur, models.CASCADE, db_column='id_instructeur')

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_instructeur"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_instructeur'], name='idx_dossier_instructeur_unique')
        ]

    def __str__(self):
        return f"{self.id_instructeur} : Dossier {self.id_dossier.numero} ({self.id_dossier.nom_dossier})"


class DossierManifSportiveInstructeur(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier_manif_sportive = models.ForeignKey('autorisations.DossierManifSportive', models.CASCADE, db_column='id_dossier_manif_sportive',)
    id_instructeur = models.ForeignKey(Instructeur, models.CASCADE, db_column='id_instructeur',)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_manif_sportive_instructeur"'
        constraints = [
            models.UniqueConstraint(
                fields=['id_dossier_manif_sportive', 'id_instructeur'],
                name='uq_dossier_manif_sportive_instructeur',
            )
        ]

    def __str__(self):
        return (
            f"{self.id_instructeur} : dossier DM "
            f"{self.id_dossier_manif_sportive.numero_dossier_declaration_manifestations}"
        )
    

class DossierValideur(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(Instructeur, models.CASCADE, db_column='id_instructeur')

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_valideur"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_instructeur'], name='dossier_valideur_unique_idx'),
        ]

    def __str__(self):
        return f"{self.id_instructeur} validant·e du dossier {self.id_dossier.numero}"


class DossierRelecteur(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(
        Instructeur,
        models.CASCADE,
        db_column='id_instructeur',
        related_name='relectures_assignees',
    )
    id_demandeur_relecture = models.ForeignKey(
        Instructeur,
        models.SET_NULL,
        db_column='id_demandeur_relecture',
        blank=True,
        null=True,
        related_name='relectures_demandees',
    )
    demande_relecture = models.TextField()
    reponse_relecture = models.TextField()
    relu = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_relecteur"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_instructeur'], name='dossier_relecteur_juri_idx'),
        ]

    def __str__(self):
        return f"{self.id_instructeur} relecteur·rice du dossier {self.id_dossier.numero}"
    

class DossierRelecteurQualite(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(Instructeur, models.CASCADE, db_column='id_instructeur')

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_relecteur_qualite"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_instructeur'], name='dossier_relecteur_qualite_idx'),
        ]

    def __str__(self):
        return f"{self.id_instructeur} relecteur·rice qualité du dossier {self.id_dossier.numero}"


class DossierEnvoiActe(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', on_delete=models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(Instructeur, on_delete=models.CASCADE, db_column='id_instructeur')

    class Meta:
        db_table = '"utilisateurs"."dossier_envoi_acte"'
        unique_together = ('id_dossier', 'id_instructeur')
        managed = False

    def __str__(self):
        return f"{self.id_instructeur} : Chargé.e d'envoyer l’acte (Dossier {self.id_dossier.numero})"


class DossierPublicationRAA(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', on_delete=models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(Instructeur, on_delete=models.CASCADE, db_column='id_instructeur')

    class Meta:
        db_table = '"utilisateurs"."dossier_publication_raa"'
        unique_together = ('id_dossier', 'id_instructeur')
        managed = False

    def __str__(self):
        return f"{self.id_instructeur} : Chargé.e de publier l'acte au RAA (Dossier {self.id_dossier.numero})"


# class DossierReception(models.Model):
#     id = models.AutoField(primary_key=True)
#     id_dossier = models.ForeignKey('autorisations.Dossier', on_delete=models.CASCADE, db_column='id_dossier')
#     id_instructeur = models.ForeignKey(Instructeur, on_delete=models.CASCADE, db_column='id_instructeur')

#     class Meta:
#         db_table = '"utilisateurs"."dossier_reception"'
#         unique_together = ('id_dossier', 'id_instructeur')
#         managed = False

#     def __str__(self):
#         return f"{self.id_instructeur} : Réceptionnaire du dossier {self.id_dossier.numero}"



class DossierSignataire(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey(Instructeur, models.CASCADE, db_column='id_instructeur')

    class Meta:
        managed = False
        db_table = '"utilisateurs"."dossier_signataire"'
        indexes = [
            models.Index(fields=['id_dossier', 'id_instructeur'], name='dossier_signataire_unique_idx'),
        ]

    def __str__(self):
        return f"{self.id_instructeur} : signataire du dossier {self.id_dossier.numero}"
    

class DossierIntermediaireSignature(models.Model):
    id = models.AutoField(primary_key=True)
    id_dossier = models.ForeignKey('autorisations.Dossier', on_delete=models.CASCADE, db_column='id_dossier')
    id_instructeur = models.ForeignKey('Instructeur', on_delete=models.PROTECT,db_column='id_instructeur')

    class Meta:
        db_table = '"utilisateurs"."dossier_intermediaire_signature"'
        unique_together = ('id_dossier', 'id_instructeur')
        managed = False

    def __str__(self):
        return f"{self.id_instructeur} : intermédiraire pour la signature (Dossier {self.id_dossier.numero})"


class EmailOutbox(models.Model):

    STATUT_CHOICES = [("À envoyer", "À envoyer"), ("Envoyé", "Envoyé"), ("Échec", "Échec"),]
    TYPE_CHOICES = [("Notification", "Notification"), ("Envoi de l'acte", "Envoi de l'acte"), ("Relance", "Relance"),]

    to = ArrayField(models.TextField())
    email_from = models.EmailField()
    sujet = models.CharField(max_length=255)
    template = models.CharField(max_length=100)
    context = models.JSONField(default=dict)
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default="À envoyer")  # À envoyer/Envoyé/Échec
    type_mail = models.CharField(max_length=100, choices=TYPE_CHOICES, default="Notification")
    try_count = models.IntegerField(default=0)
    derniere_tentative_envoi = models.DateTimeField(blank=True, default=timezone.now)
    dedupe_key = models.CharField(max_length=64, blank=True, db_index=True)  # optionnel
    derniere_erreur = models.TextField(blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)  # pas utilisé pour le moment
    id_dossier = models.ForeignKey('autorisations.Dossier', models.CASCADE, db_column='id_dossier', blank=True, null=True)
    id_dossier_dm = models.ForeignKey('autorisations.DossierManifSportive', models.CASCADE, db_column='id_dossier_dm', blank=True, null=True)
    id_document = models.ForeignKey('autorisations.Document', models.SET_NULL, db_column='id_document', blank=True, null=True)

    class Meta:
        db_table = '"utilisateurs"."email_outbox"'
        managed = False
        indexes = [
            models.Index(fields=["statut", "derniere_tentative_envoi"], name="ix_outbox_status_next"),
            models.Index(fields=["date_creation"], name="ix_outbox_created"),
            models.Index(fields=["dedupe_key"], name="ix_outbox_dedupe"),
        ]
        # Déduplication au niveau DB : une seule ligne PENDING par dedupe_key non vide
        constraints = [
            models.UniqueConstraint(
                fields=["dedupe_key"],
                condition=Q(dedupe_key__isnull=False) & ~Q(dedupe_key="") & Q(statut__in=["À envoyer", "Échec"]),
                name="ux_outbox_dedupe_pending",
            ),
        ]

    def __str__(self):
        subj = (self.sujet[:60] + "…") if self.sujet and len(self.sujet) > 60 else (self.sujet or "")
        return f"[{self.statut}] #{self.pk} -> {self.to} | {subj}"

