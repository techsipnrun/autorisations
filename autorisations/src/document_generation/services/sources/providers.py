"""Providers Python contrôlés ; aucune expression issue du back-office."""

from functools import cached_property
from datetime import date, datetime, timedelta
import os
import ntpath
import re
import unicodedata
from django.db.models import Q
from django.utils import timezone
from autorisations.models.models_instruction import DossierAction, DossierChamp

from autorisations.models.models_utilisateurs import ContactExterne
from autorisations.models.models_utilisateurs import DossierInstructeur, DossierValideur
from autorisations.models.models_avis import Avis


class BeneficiaireAmbiguError(ValueError):
    """Une balise singulière ne peut pas représenter plusieurs bénéficiaires."""


def texte_normalise(value):
    """Retire les espaces périphériques sans modifier la casse des données."""
    return (value.strip() or None) if value is not None else None


class ResolutionSource:
    """Données partagées pour un rendu, sans cache global entre dossiers."""

    def __init__(self, dossier):
        if dossier.pk is None:
            raise ValueError("Le dossier doit être enregistré avant la résolution.")
        self.dossier = dossier

    @cached_property
    def beneficiaire(self):
        # DISTINCT évite qu'un même contact lié plusieurs fois soit ambigu.
        contacts = list(ContactExterne.objects.filter(
            dossierbeneficiaire__id_dossier_interlocuteur__id_dossier=self.dossier,
        ).order_by("pk").distinct()[:2])
        if len(contacts) > 1:
            raise BeneficiaireAmbiguError(
                f"Le dossier {self.dossier.numero} possède plusieurs bénéficiaires distincts."
            )
        return contacts[0] if contacts else None

    def identite_beneficiaire(self, champ):
        if self.beneficiaire is None:
            return None
        return texte_normalise(getattr(self.beneficiaire, champ))

    @cached_property
    def demandeur_intermediaire(self):
        contacts = list(ContactExterne.objects.filter(
            dossierinterlocuteur__id_dossier=self.dossier,
        ).order_by('pk').distinct()[:2])
        if len(contacts) > 1:
            raise BeneficiaireAmbiguError('Plusieurs demandeurs intermédiaires distincts sont associés à ce dossier.')
        return contacts[0] if contacts else None

    @cached_property
    def historique_dates(self):
        return list(DossierAction.objects.filter(id_dossier=self.dossier,
            id_action__action__in=['Passage en pré-instruction', 'Passage en instruction', 'Repassage en instruction', 'Demande de compléments']
        ).order_by('date', 'pk').values_list('id_action__action', 'date'))

    @cached_property
    def annee_courante(self):
        return timezone.localdate().year

    @cached_property
    def avis_cs_envoyes(self):
        from instruction.utils.avis_utils import avis_est_conseil_scientifique
        avis = Avis.objects.filter(
            Q(id_dossier=self.dossier) | Q(dossieravis__id_dossier=self.dossier),
            statut='Envoyé',
        ).select_related('id_expert__id_contact_externe').distinct()
        return [item for item in avis if avis_est_conseil_scientifique(item)]

    @cached_property
    def avis_cesc_envoyes(self):
        avis = Avis.objects.filter(
            Q(id_dossier=self.dossier) | Q(dossieravis__id_dossier=self.dossier),
            statut='Envoyé',
        ).select_related('id_expert__id_contact_externe').distinct()
        return [item for item in avis if avis_est_cesc(item)]


def avis_est_cesc(avis):
    expert = getattr(avis, 'id_expert', None)
    if not expert or expert.est_interne:
        return False
    contact = getattr(expert, 'id_contact_externe', None)
    if not contact:
        return False
    for field in ('raison_sociale', 'organisation'):
        text = unicodedata.normalize('NFKD', getattr(contact, field, None) or '')
        text = ''.join(char for char in text if not unicodedata.combining(char))
        text = ' '.join(re.findall(r'[a-z0-9]+', text.casefold()))
        if text in ('cesc', 'conseil economique social et culturel', 'conseil economique social culturel'):
            return True
    return False


def dossier_emplacement(source):
    relative = texte_normalise(source.dossier.emplacement)
    root = texte_normalise(os.environ.get('NAS_ROOT'))
    if not relative or not root:
        return None
    root = '\\\\' + '\\'.join(part for part in root.replace('/', '\\').split('\\') if part)
    return ntpath.join(root, relative.replace('/', '\\').strip('\\')) + '\\'


def noms_instructeurs(source, valideur=False):
    if valideur and dossier_valide_avant_signature(source):
        history = DossierAction.objects.filter(id_dossier=source.dossier,
            id_action__action__in=['Validé avant signature', 'Prêt à la signature',
                'Passage en instruction', 'Repassage en instruction', 'Envoyé pour validation']
        ).select_related('id_instructeur__id_agent_autorisations', 'id_action').order_by('-date', '-pk')
        signature = None
        for action in history:
            if action.id_action.action == 'Prêt à la signature':
                if signature is None:
                    signature = action
            elif action.id_action.action == 'Validé avant signature':
                signature = None
                break
            else:
                break
        if signature is not None:
            agent = signature.id_instructeur.id_agent_autorisations
            if agent:
                prenom, nom = texte_normalise(agent.prenom), texte_normalise(agent.nom)
                return ' '.join(part for part in (prenom, nom.upper() if nom else None) if part) or None
    model = DossierValideur if valideur else DossierInstructeur
    relations = model.objects.filter(id_dossier=source.dossier).select_related(
        'id_instructeur__id_agent_autorisations').order_by('id_instructeur_id', 'pk')
    names = {}
    for relation in relations:
        agent = relation.id_instructeur.id_agent_autorisations
        if agent:
            prenom, nom = texte_normalise(agent.prenom), texte_normalise(agent.nom)
            name = ' '.join(part for part in (prenom, nom.upper() if nom else None) if part)
            if name:
                names[relation.id_instructeur_id] = name
    return ', '.join(names.values()) or None


def derniere_validation(source):
    return DossierAction.objects.filter(id_dossier=source.dossier,
        id_action__action__in=["Validé avant demande d'avis", 'Validé avant signature']
    ).exclude(date__isnull=True).order_by('-date', '-pk').values_list('date', flat=True).first()


def dossier_valide_avant_signature(source):
    """Oui au-dela de l'instruction, vide dans les etapes precedentes."""
    etape = source.dossier.id_etape_dossier
    apres_instruction = {
        "À valider avant demande d'avis", "En attente réponse d'avis", "Avis à envoyer",
        "À valider avant signature", "En relecture qualité", "En attente de signature",
        "Acte à envoyer", "À publier au RAA",
    }
    return True if etape and (etape.etape in apres_instruction or etape.est_archivage) else None


def dernier_envoi_cs(source):
    dates = [item.date_transmission_cs or item.date_demande_avis for item in source.avis_cs_envoyes]
    return max((date for date in dates if date is not None), default=None)


def dernier_envoi_cesc(source):
    # date_transmission_cs est specifique au CS ; l'envoi CESC utilise la date
    # de demande d'avis, deja employee comme date d'envoi generique dans AGIDA.
    return max((item.date_demande_avis for item in source.avis_cesc_envoyes
                if item.date_demande_avis is not None), default=None)


def reponse_cesc(source):
    avis = [item for item in source.avis_cesc_envoyes if item.reponse in Avis.Reponse.values]
    def order(item):
        date = item.date_reponse_avis or item.date_demande_avis
        return (date.timestamp() if date else float('-inf'), item.pk)
    latest = max(avis, key=order, default=None)
    return latest.get_reponse_display() if latest else None


def dernier_avis_cs_repondu(source):
    # Ignore les avis en attente ou les anciennes réponses non reconnues.
    avis = [item for item in source.avis_cs_envoyes if item.reponse in Avis.Reponse.values]
    def order(item):
        date = item.date_reponse_avis or item.date_transmission_cs or item.date_demande_avis
        return (date.timestamp() if date else float('-inf'), item.pk)
    return max(avis, key=order, default=None)


def reponse_cs(source):
    latest = dernier_avis_cs_repondu(source)
    return latest.get_reponse_display() if latest else None


def date_reponse_cs(source):
    latest = dernier_avis_cs_repondu(source)
    return latest.date_reponse_avis if latest else None


def annee_provider(decalage):
    return lambda source: source.annee_courante + decalage


def mois_provider(decalage):
    def resolve(source):
        from django.utils import timezone
        months = ('janvier', 'février', 'mars', 'avril', 'mai', 'juin',
                  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre')
        return months[(timezone.localdate().month - 1 + decalage) % 12]
    return resolve


def date_preinstruction(source):
    return min((date for action, date in source.historique_dates
                if action == 'Passage en pré-instruction' and date is not None), default=None)


def date_reception_derniers_complements(source):
    depot = source.dossier.date_depot
    demandes = [date for action, date in source.historique_dates
                if action == 'Demande de compléments' and date is not None]
    if depot is None or not demandes:
        return None
    # Garder la dernière réception connue même si une nouvelle demande est
    # encore sans réponse. Les saisies antérieures à toute demande sont exclues.
    return DossierChamp.objects.filter(id_dossier=source.dossier,
        date_saisie__gt=max(depot, min(demandes))) \
        .exclude(id_champ__id_champ_type__type__in=['header_section', 'explication']) \
        .order_by('-date_saisie', '-pk') \
        .values_list('date_saisie', flat=True).first()


def date_instruction(source, dernier=False, apres_complements=False):
    history = source.historique_dates
    demandes = [date for action, date in history if action == 'Demande de compléments' and date]
    if apres_complements and not demandes:
        return None
    passages = [date for action, date in history if action in ('Passage en instruction', 'Repassage en instruction')
                and date and (not apres_complements or date > demandes[-1])]
    return (passages[-1] if dernier else passages[0]) if passages else (None if apres_complements else source.dossier.date_debut_instruction)


def derniere_demande_complements(source):
    dates = [date for action, date in source.historique_dates if action == 'Demande de compléments' and date]
    return dates[-1] if dates else None


def dossier_demande_complements(source):
    return any(action == 'Demande de compléments' for action, _ in source.historique_dates)


def date_affichee(value):
    if value is None:
        return None
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime('%d/%m/%Y')


def intermediaire_prenom_nom(source):
    contact = source.demandeur_intermediaire
    if contact is None:
        return None
    prenom, nom = texte_normalise(contact.prenom), texte_normalise(contact.nom)
    return ' '.join(part for part in (prenom, nom.upper() if nom else None) if part) or None


def intermediaire_raison_sociale(source):
    contact = source.demandeur_intermediaire
    return (texte_normalise(contact.raison_sociale) or texte_normalise(contact.organisation)) if contact else None


def dossier_numero(source):
    return source.dossier.numero


def dossier_nom(source):
    return texte_normalise(source.dossier.nom_dossier)


def dossier_equipe(source):
    equipe = source.dossier.id_groupeinstructeur.id_equipe
    return texte_normalise(equipe.nom) if equipe else None


def dossier_service_raccourci(source):
    groupe = source.dossier.id_groupeinstructeur
    equipe = groupe.id_equipe if groupe else None
    return texte_normalise(equipe.raccourci_nom) if equipe else None


def dossier_service_email(source):
    groupe = source.dossier.id_groupeinstructeur
    equipe = groupe.id_equipe if groupe else None
    return texte_normalise(equipe.email) if equipe else None




def beneficiaire_prenom_nom(source):
    prenom = source.identite_beneficiaire('prenom')
    nom = source.identite_beneficiaire('nom')
    return ' '.join(part for part in (prenom, nom.upper() if nom else None) if part) or None


def beneficiaire_raison_sociale(source):
    return source.identite_beneficiaire('raison_sociale') or source.identite_beneficiaire('organisation')


def beneficiaire_identite(source):
    """Raison sociale, organisation, puis NOM Prenom ; aucun libelle fictif."""
    organisation = beneficiaire_raison_sociale(source)
    if organisation:
        return organisation
    nom = source.identite_beneficiaire('nom')
    prenom = source.identite_beneficiaire('prenom')
    return ' '.join(part for part in (nom.upper() if nom else None, prenom) if part) or None


def dossier_nom_parlant(source):
    return texte_normalise(source.dossier.nom_dossier_plus_parlant)


def dossier_date_limite_instruction(source):
    """Jours calendaires ; les pauses de complements ne se chevauchent pas."""
    demarche = source.dossier.id_demarche
    delay = demarche.delais_jours_instruction if demarche else None
    if delay is None:
        return None
    if delay < 0:
        raise ValueError("Le delai d'instruction ne peut pas etre negatif.")
    history = DossierAction.objects.filter(id_dossier=source.dossier,
        id_action__action__in=['Passage en pré-instruction', 'Demande de compléments',
                              'Passage en instruction', 'Repassage en instruction']
    ).order_by('date', 'pk').values_list('id_action__action', 'date')
    today = timezone.localdate()
    start = pause = None
    paused_days = 0
    for action, timestamp in history:
        if timestamp is None:
            continue
        day = (timezone.localtime(timestamp).date() if timezone.is_aware(timestamp) else timestamp.date()) if isinstance(timestamp, datetime) else timestamp
        if not isinstance(day, date) or day > today:
            continue
        if action == 'Passage en pré-instruction' and start is None:
            start = day
        elif start is not None and action == 'Demande de compléments' and pause is None:
            pause = day
        elif pause is not None and action in ('Passage en instruction', 'Repassage en instruction'):
            paused_days += (day - pause).days
            pause = None
    if start is None:
        return None
    if pause is not None:
        paused_days += (today - pause).days
    return start + timedelta(days=delay + paused_days)


def dossier_format_decision(source):
    demarche = source.dossier.id_demarche
    return texte_normalise(demarche.format_decision) if demarche else None


def demarche_nom_raccourci(source):
    demarche = source.dossier.id_demarche
    return texte_normalise(demarche.type) if demarche else None


def demarche_delai_instruction(source):
    demarche = source.dossier.id_demarche
    return demarche.delais_jours_instruction if demarche else None


KNOWN_PROVIDERS = {
    "dossier.numero": dossier_numero,
    "dossier.nom": dossier_nom,
}
