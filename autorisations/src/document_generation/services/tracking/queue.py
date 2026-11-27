"""File PostgreSQL légère, selon le principe des réservations d'EmailOutbox."""
from datetime import timedelta
import logging
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from autorisations.models.models_generation import DocumentGeneration, FicheSuivi
from autorisations.models.models_instruction import Dossier
from document_generation.services.tracking.configuration import choose_template

logger = logging.getLogger('document_generation.services.tracking_queue')
LEASE = timedelta(minutes=15)


def enabled():
    return settings.ENVIRONMENT == 'dev' and getattr(settings, 'FICHE_SUIVI_ENABLED', False)


def request_sync(dossier_id, *, existing_only=False):
    if not enabled():
        return False
    with transaction.atomic():
        row = FicheSuivi.objects.select_for_update().filter(id_dossier_id=dossier_id).first()
        if row is None:
            if existing_only:
                return False
            dossier = Dossier.objects.filter(pk=dossier_id, id_etape_dossier__est_archivage=False).first()
            if dossier is None:
                return False
            template = choose_template(dossier)
            if template is None:
                return False
            row, created = FicheSuivi.objects.get_or_create(id_dossier=dossier, defaults={'id_template': template})
            if created:
                return True
            row = FicheSuivi.objects.select_for_update().get(pk=row.pk)
        if row.etat_cycle != 'actif':
            return False
        row.revision_demandee = F('revision_demandee') + 1
        if row.statut not in (FicheSuivi.Statut.EN_COURS, FicheSuivi.Statut.A_VERIFIER):
            row.statut = FicheSuivi.Statut.EN_ATTENTE
            row.prochaine_tentative = timezone.now()
        row.save(update_fields=['revision_demandee', 'statut', 'prochaine_tentative', 'date_modification'])
        return True


def notify_after_commit(dossier_id, *, existing_only=True, using='default'):
    if not enabled() or not dossier_id or using != 'default':
        return
    def enqueue():
        try:
            request_sync(dossier_id, existing_only=existing_only)
        except Exception:
            # Ne pas invalider une réception/affectation déjà enregistrée. Le rattrapage réessaiera.
            logger.exception('Mise en attente fiche impossible dossier=%s', dossier_id)
    transaction.on_commit(enqueue, using=using, robust=True)


def reserve_next(*, excluded=(), numero=None):
    if not enabled():
        return None
    now = timezone.now()
    with transaction.atomic():
        query = FicheSuivi.objects.select_for_update(skip_locked=True).filter(
            etat_cycle='actif',
            id_dossier__id_etape_dossier__est_archivage=False,
            statut__in=[FicheSuivi.Statut.EN_ATTENTE, FicheSuivi.Statut.ERREUR, FicheSuivi.Statut.EN_COURS],
            prochaine_tentative__lte=now,
        ).filter(
            Q(id_generation__isnull=True) | Q(id_generation__in=DocumentGeneration.objects.filter(
                id_document__titre__iendswith='.docx').values('pk'))
        ).filter(Q(reserve_jusqua__isnull=True) | Q(reserve_jusqua__lte=now)).exclude(pk__in=excluded)
        if numero is not None:
            query = query.filter(id_dossier__numero=numero)
        row = query.order_by('prochaine_tentative', 'pk').first()
        if row is None:
            return None
        row.statut = FicheSuivi.Statut.EN_COURS
        row.reservation_token = uuid4()
        row.reserve_jusqua = now + LEASE
        row.tentatives += 1
        row.save(update_fields=['statut', 'reservation_token', 'reserve_jusqua', 'tentatives', 'date_modification'])
        return row.pk, row.reservation_token
