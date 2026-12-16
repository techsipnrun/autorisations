from django import template
from django.contrib.auth.models import User

from autorisations.models.models_avis import DossierAvis

from autorisations.models.models_instruction import Dossier, DossierManifSportive
from autorisations.models.models_utilisateurs import ContactExterne, DossierEnvoiActe, DossierInstructeur, DossierIntermediaireSignature, DossierPublicationRAA, DossierRelecteur, DossierRelecteurQualite, DossierSignataire, DossierValideur, Groupeinstructeur, GroupeinstructeurDemarche, GroupeinstructeurInstructeur, Instructeur
from django.db.models import Q


register = template.Library()


def est_chef_de_service(user):
    return bool(user and user.is_authenticated and 'Chef de service' in _group_names_for_user(user))


def chef_concerne(user, dossier):
    return est_chef_de_service(user) and est_concerne_par_le_dossier(user, dossier)


def _group_names_for_user(user):
    """Charge les groupes une seule fois pour l'instance User de la requete."""
    cache_attr = "_instruction_group_names_cache"
    if not hasattr(user, cache_attr):
        group_names = set()
        if user and user.is_authenticated:
            group_names = set(user.groups.values_list("name", flat=True))
        setattr(user, cache_attr, group_names)
    return getattr(user, cache_attr)


def _instructeur_for_user(user):
    """Charge le profil instructeur une seule fois pour la requete courante."""
    cache_attr = "_instruction_instructeur_cache"
    if not hasattr(user, cache_attr):
        instructeur = None
        if user and user.is_authenticated and user.email:
            instructeur = Instructeur.objects.filter(
                email__iexact=user.email.strip()
            ).first()
        setattr(user, cache_attr, instructeur)
    return getattr(user, cache_attr)

@register.filter(name='has_group')
def has_group(user, group_name):
    """ Vérifie si un utilisateur appartient à un groupe spécifique """
    return group_name in _group_names_for_user(user)


@register.filter(name='has_any_group')
def has_any_group(user, group_names):
    """Vérifie si l'utilisateur appartient à l'un des groupes fournis (séparés par des virgules)."""
    group_list = [name.strip() for name in group_names.split(',')]
    return bool(_group_names_for_user(user).intersection(group_list))


@register.filter(name="a_profil_instructeur")
def a_profil_instructeur(user):
    """Indique si l'utilisateur authentifié possède un profil Instructeur."""
    return _instructeur_for_user(user) is not None



@register.filter(name="est_concerné_par_le_dossier")
def est_concerne_par_le_dossier(user, dossier):
    """
    Retourne True si l'utilisateur est concerné par le dossier :
    - superuser
    - instructeur du dossier
    - membre du groupe instructeur du dossier
    - valideur
    - intermédiaire signature
    - publieur RAA
    - envoyeur acte
    - relecteur
    - relecteur qualité
    - signataire
    """

    # 1 utilisateur non connecté → non concerné
    cache = getattr(user, "_instruction_est_concerne_cache", None)
    if cache is None:
        cache = {}
        setattr(user, "_instruction_est_concerne_cache", cache)
    cache_key = getattr(dossier, "pk", None)
    if cache_key in cache:
        return cache[cache_key]

    if not user.is_authenticated:
        cache[cache_key] = False
        return False

    # 2 superuser → toujours concerné
    if user.is_superuser:
        cache[cache_key] = True
        return True

    # Si on est sur un dossier DM
    if not isinstance(dossier, Dossier):
        cache[cache_key] = False
        return False

    # 3 recherche d’un Instructeur par email exact (champ email du modèle Instructeur)
    instructeur = _instructeur_for_user(user)
    if not instructeur:
        cache[cache_key] = False
        return False  # aucun instructeur lié à cet utilisateur

    # 4 Vérifie tous les liens directs avec le dossier
    if (
        DossierInstructeur.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierValideur.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierRelecteur.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierRelecteurQualite.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierSignataire.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierPublicationRAA.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierEnvoiActe.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
        or DossierIntermediaireSignature.objects.filter(id_dossier=dossier, id_instructeur=instructeur).exists()
    ):
        cache[cache_key] = True
        return True
    

    # 5 Vérifie si l’instructeur appartient au groupe instructeur du dossier
    if ( dossier.id_groupeinstructeur_id and GroupeinstructeurInstructeur.objects
        .filter(id_instructeur=instructeur,id_groupeinstructeur=dossier.id_groupeinstructeur).exists()):
         cache[cache_key] = True
         return True
    
    # 6 Ajoute les receptionneurs selon le service SAADD ou SPPN
    if "Mission scientifique" in dossier.id_demarche.type :
        if "Réception SPPN" in _group_names_for_user(user):
            cache[cache_key] = True
            return True
    else :
        if "Réception SAADD" in _group_names_for_user(user):
            cache[cache_key] = True
            return True


    # 7 sinon → non concerné

    # Les chefs proposés comme valideurs du service sont également concernés.
    if est_chef_de_service(user):
        groupe = 'Validant-e SPPN' if dossier.id_demarche.service == 'SPPN' else 'Validant-e SAADD'
        if groupe in _group_names_for_user(user):
            cache[cache_key] = True
            return True

    cache[cache_key] = False
    return False




@register.filter(name="est_concerne_par_avis")
def est_concerne_par_demande_avis(user, avis):
    """
    Retourne True si l'utilisateur est concerné par un avis :
    - superuser
    - instructeur de l'avis (avis.id_instructeur)
    - instructeur, valideur ou relecteur qualité sur les dossiers liés à l'avis
    """

    # 1️⃣ utilisateur non connecté → non concerné
    if not user.is_authenticated:
        return False

    # 2️⃣ superuser → toujours concerné
    if user.is_superuser:
        return True
    
    # 2️⃣bis membre du groupe Publication RAA Avis CS → concerné
    if user.groups.filter(name="Publication RAA Avis CS").exists():
        return True

    # 3️⃣ recherche d’un Instructeur correspondant à l’utilisateur
    instructeur = Instructeur.objects.filter(email__iexact=user.email).first()
    if not instructeur:
        return False

    # 4️⃣ instructeur de l'avis → concerné
    if avis.id_instructeur_id == instructeur.id:
        return True

    # 5️⃣ récupère tous les dossiers liés à cet avis via DossierAvis
    dossier_ids = (
        DossierAvis.objects
        .filter(id_avis=avis)
        .values_list("id_dossier_id", flat=True)
    )

    if not dossier_ids:
        return False

    # 6️⃣ instructeur, valideur d’un dossier lié → concerné
    if (
        DossierInstructeur.objects.filter(id_dossier_id__in=dossier_ids, id_instructeur=instructeur).exists()
        or DossierValideur.objects.filter(id_dossier_id__in=dossier_ids, id_instructeur=instructeur).exists()
        # or DossierRelecteurQualite.objects.filter(id_dossier_id__in=dossier_ids, id_instructeur=instructeur).exists()
    ):
        return True

    # 7️⃣ sinon → non concerné
    return False


@register.filter(name="afficher_user")
def user_display(user):
    """
    Retourne la représentation textuelle la plus pertinente pour un user :
    - Instructeur associé → str(Instructeur)
    - ContactExterne associé → str(ContactExterne)
    - Sinon → user.email
    """

    if not user or not user.email:
        return ""

    email = user.email.strip().lower()

    # 1. Essayer de trouver un instructeur
    instructeur = Instructeur.objects.filter(email__iexact=email).first()
    if instructeur:
        return str(instructeur)

    # 2. Essayer de trouver un contact externe
    contact = ContactExterne.objects.filter(email__iexact=email).first()
    if contact:
        return str(contact)

    # 3. Default → user.email
    return user.email


@register.filter(name="est_autorise_a_agir_reception_manif_sportive")
def est_autorise_a_agir_reception_manif_sportive(user, dossier_dm=None):
    from instruction.utils.dm import user_est_autorise_a_agir_reception_manif_sportive

    return user_est_autorise_a_agir_reception_manif_sportive(user, dossier_dm)


@register.filter(name="est_receptionniste_manif_sportive")
def est_receptionniste_manif_sportive(user):
    from instruction.utils.dm import user_est_receptionniste_manif_sportive

    return user_est_receptionniste_manif_sportive(user)






@register.filter(name="est_autorise_a_changer_etape")
def est_autorise_a_changer_etape(user, dossier):
    """
    Retourne True si le user appartient à la liste des Instructeurs autorisés à changer l'étape du dossier :

    Les membres des groupes de réception SAADD et SPPN peuvent notamment
    repasser en instruction un dossier archivé.

    """
    if chef_concerne(user, dossier):
        return True
    # Identification de l'instructeur connecté
    if not user or not user.email:
        return False

    email = user.email.strip().lower()
    instructeur_connecte = Instructeur.objects.filter(email__iexact=email).first()
    if not instructeur_connecte:
        return False


    # On vérifie si l'instructeur connecté à le droit de changer l'étape du dossier
    etape_du_doss = dossier.id_etape_dossier.etape

    if etape_du_doss in ["Non soumis à autorisation", "Refusé", "Accepté"] :
        if user.groups.filter(name__in=["Réception SAADD", "Réception SPPN"]).exists():
            return True

        valideurs = set(DossierValideur.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True))
        instructeurs_du_doss = set(DossierInstructeur.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True))
        instructeurs = valideurs | instructeurs_du_doss

    elif etape_du_doss in ["En instruction", "En pré-instruction", "En attente réponse d'avis", "En attente de compléments", "Avis à envoyer"] :
        instructeurs = DossierInstructeur.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    elif etape_du_doss in ["À valider avant signature", "À valider avant demande d'avis"] :
        instructeurs = DossierValideur.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    elif etape_du_doss == "En relecture qualité" :
        instructeurs = DossierRelecteurQualite.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    elif etape_du_doss == "En attente de signature" :
        instructeurs = DossierIntermediaireSignature.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    elif etape_du_doss == "À publier au RAA" :
        instructeurs = DossierPublicationRAA.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    elif etape_du_doss == "Acte à envoyer" :
        instructeurs = DossierEnvoiActe.objects.filter(id_dossier=dossier).values_list("id_instructeur", flat=True)

    elif etape_du_doss == "À affecter" :

        group_name = ("Réception SPPN" if dossier.id_demarche.service == 'SPPN' else "Réception SAADD")
        emails_reception = User.objects.filter(groups__name=group_name).values_list("email", flat=True)
        instructeurs = Instructeur.objects.filter(email__in=emails_reception).values_list("id", flat=True)

    else :
        return False

    return instructeur_connecte.id in instructeurs


def peut_annuler_en_instruction_comme_receptionniste(user, dossier):
    """Exception limitée à l'annulation pour la réception du service du dossier."""
    if not user or not user.is_authenticated or not user.email:
        return False
    if dossier.id_etape_dossier.etape != "En instruction":
        return False
    if not Instructeur.objects.filter(email__iexact=user.email.strip()).exists():
        return False
    groupe = "Réception SPPN" if dossier.id_demarche.service == "SPPN" else "Réception SAADD"
    return user.groups.filter(name=groupe).exists()



