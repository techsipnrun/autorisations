"""Accélérateurs métier. Le rattrapage couvre aussi bulk_update, SQL et imports."""
import logging
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import pre_save, post_save, pre_delete, post_delete

from autorisations.models.models_instruction import Demarche, Dossier, DossierAction, DossierChamp
from autorisations.models.models_avis import Avis, DossierAvis
from autorisations.models.models_utilisateurs import (
    DossierInstructeur, DossierValideur, DossierInterlocuteur, DossierBeneficiaire,
    ContactExterne, Groupeinstructeur, Equipe, Instructeur, AgentAutorisations,
)
from document_generation.services.tracking.queue import enabled, notify_after_commit

MODELS = (Dossier, DossierAction, DossierChamp, Avis, DossierAvis, DossierInstructeur,
          DossierValideur, DossierInterlocuteur, DossierBeneficiaire, ContactExterne,
          Groupeinstructeur, Equipe, Instructeur, AgentAutorisations, Demarche)
logger = logging.getLogger(__name__)


def affected(instance):
    if instance is None:
        return set()
    if isinstance(instance, Dossier):
        return {instance.pk}
    if isinstance(instance, Demarche):
        return set(Dossier.objects.filter(id_demarche=instance).values_list('pk', flat=True))
    result = {instance.id_dossier_id} if getattr(instance, 'id_dossier_id', None) else set()
    if isinstance(instance, Avis):
        result.update(DossierAvis.objects.filter(id_avis=instance).values_list('id_dossier_id', flat=True))
    elif isinstance(instance, DossierBeneficiaire):
        result.update(DossierInterlocuteur.objects.filter(pk=instance.id_dossier_interlocuteur_id)
                      .values_list('id_dossier_id', flat=True))
    elif isinstance(instance, ContactExterne):
        result.update(Dossier.objects.filter(
            Q(dossierinterlocuteur__id_demandeur_intermediaire=instance)
            | Q(dossierinterlocuteur__dossierbeneficiaire__id_beneficiaire=instance))
            .values_list('pk', flat=True).distinct())
    elif isinstance(instance, Groupeinstructeur):
        result.update(Dossier.objects.filter(id_groupeinstructeur=instance).values_list('pk', flat=True))
    elif isinstance(instance, Equipe):
        result.update(Dossier.objects.filter(id_groupeinstructeur__id_equipe=instance).values_list('pk', flat=True))
    elif isinstance(instance, (Instructeur, AgentAutorisations)):
        suffix = 'id_instructeur' if isinstance(instance, Instructeur) else 'id_instructeur__id_agent_autorisations'
        result.update(DossierInstructeur.objects.filter(**{suffix: instance}).values_list('id_dossier_id', flat=True))
        result.update(DossierValideur.objects.filter(**{suffix: instance}).values_list('id_dossier_id', flat=True))
    return result


def remember(sender, instance, using='default', raw=False, **kwargs):
    if not enabled() or using != 'default' or raw:
        return
    instance._tracking_old_dossiers = set()
    try:
        with transaction.atomic(using=using):
            old = sender.objects.filter(pk=instance.pk).first() if instance.pk else None
            instance._tracking_old_dossiers = affected(old)
    except Exception:
        logger.exception('Capture des anciens liens de fiche impossible modèle=%s', sender.__name__)


def changed(sender, instance, using='default', raw=False, created=False, **kwargs):
    if not enabled() or using != 'default' or raw:
        return
    # Les données de réception ne sont pas encore toutes présentes au premier save.
    # sync_dossiers programme explicitement la création à la fin de la réception.
    if isinstance(instance, Dossier) and created:
        return
    try:
        with transaction.atomic(using=using):
            ids = getattr(instance, '_tracking_old_dossiers', set()) | affected(instance)
    except Exception:
        logger.exception('Détection des fiches concernées impossible modèle=%s', sender.__name__)
        return
    for dossier_id in ids:
        notify_after_commit(dossier_id, existing_only=True, using=using)


for model in MODELS:
    for signal in (pre_save, pre_delete):
        signal.connect(remember, sender=model, weak=False,
                       dispatch_uid=f'tracking_remember_{signal is pre_save}_{model._meta.label_lower}')
    for signal in (post_save, post_delete):
        signal.connect(changed, sender=model, weak=False,
                       dispatch_uid=f'tracking_changed_{signal is post_save}_{model._meta.label_lower}')
