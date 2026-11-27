"""Passage horaire sur la file existante, declenche par une visite AGIDA."""
from datetime import timedelta
import logging
from threading import Thread
from uuid import uuid4

from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

from autorisations.models.models_generation import FicheSuiviSynchronisation
from document_generation.services.tracking.queue import enabled, reserve_next

logger = logging.getLogger('document_generation.services.tracking_global')
INTERVAL = timedelta(hours=1)
LEASE = timedelta(minutes=30)


def refresh_global_on_visit():
    if not enabled():
        return
    try:
        now, token = timezone.now(), uuid4()
        # UPDATE conditionnel : un seul gagnant, meme entre processus web.
        claimed = FicheSuiviSynchronisation.objects.filter(pk=1).filter(
            Q(derniere_execution__isnull=True) | Q(derniere_execution__lte=now - INTERVAL)
        ).filter(Q(reserve_jusqua__isnull=True) | Q(reserve_jusqua__lte=now)).update(
            reservation_token=token, reserve_jusqua=now + LEASE)
        if not claimed:
            return
        try:
            Thread(target=run_global, args=(token,), name='fiches-suivi-global', daemon=True).start()
        except Exception:
            release(token, error='Impossible de lancer le traitement en arriere-plan.')
            raise
    except Exception:
        logger.exception('Lancement du passage global des fiches de suivi impossible')


def release(token, *, error=''):
    values = dict(reservation_token=None, reserve_jusqua=None, derniere_erreur=error)
    if not error:
        values['derniere_execution'] = timezone.now()
    FicheSuiviSynchronisation.objects.filter(pk=1, reservation_token=token).update(**values)


def run_global(token):
    close_old_connections()
    seen = []
    try:
        from document_generation.services.tracking.worker import TrackingWorker
        while enabled():
            owned = FicheSuiviSynchronisation.objects.filter(pk=1, reservation_token=token).update(
                reserve_jusqua=timezone.now() + LEASE)
            if not owned:
                return
            reservation = reserve_next(excluded=seen)
            if reservation is None:
                release(token)
                logger.info('Passage global des fiches de suivi termine : %s fiche(s)', len(seen))
                return
            pk, row_token = reservation
            seen.append(pk)
            TrackingWorker().process(pk, row_token)
        release(token, error='Fonctionnalite desactivee pendant le traitement.')
    except Exception as exc:
        logger.exception('Passage global des fiches de suivi interrompu')
        release(token, error=str(exc)[:2000])
    finally:
        close_old_connections()
