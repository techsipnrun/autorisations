"""Actualisation opportuniste lors d'une consultation, sans ordonnanceur externe."""
from datetime import timedelta
import logging
from threading import Thread

from django.db import close_old_connections, transaction
from django.utils import timezone

from autorisations.models.models_generation import FicheSuivi
from autorisations.models.models_instruction import Dossier
from document_generation.services.tracking.queue import enabled, request_sync, reserve_next

logger = logging.getLogger('document_generation.services.tracking_visit')


def active_docx(row):
    return bool(row.etat_cycle == 'actif' and not row.id_document_signe_id and row.id_generation_id
                and row.id_generation.id_document.titre.lower().endswith('.docx'))


def refresh_on_visit(numero):
    if not enabled():
        return
    try:
        with transaction.atomic():
            dossier = Dossier.objects.filter(numero=numero, id_etape_dossier__est_archivage=False).first()
            if dossier is None:
                return
            row = FicheSuivi.objects.select_for_update().filter(id_dossier=dossier).first()
            if row:
                if row.etat_cycle != 'actif':
                    return
                if row.id_generation_id and not active_docx(row):
                    return
                if row.statut == FicheSuivi.Statut.A_VERIFIER:
                    return
                if row.reserve_jusqua and row.reserve_jusqua > timezone.now():
                    return
                if row.derniere_reussite and row.derniere_reussite > timezone.now() - timedelta(minutes=1):
                    return
                if row.prochaine_tentative > timezone.now():
                    return
                if row.statut == FicheSuivi.Statut.SYNCHRONISE:
                    request_sync(dossier.pk, existing_only=True)
            else:
                # La consultation ne doit pas créer rétroactivement une fiche
                # sur un dossier dont l'instruction a déjà commencé.
                if dossier.id_etape_dossier.etape not in ('À affecter', 'En pré-instruction'):
                    return
                request_sync(dossier.pk)
            transaction.on_commit(lambda: launch(numero), robust=True)
    except Exception:
        logger.exception('Actualisation sur consultation impossible dossier=%s', numero)


def launch(numero):
    # Réserver avant de démarrer le thread : protection entre processus web.
    reservation = reserve_next(numero=numero)
    if reservation is None:
        return
    def run():
        close_old_connections()
        try:
            from document_generation.services.tracking.worker import TrackingWorker
            TrackingWorker().process(*reservation)
        except Exception:
            logger.exception('Traitement sur consultation interrompu dossier=%s', numero)
        finally:
            close_old_connections()
    Thread(target=run, name=f'fiche-suivi-{numero}', daemon=True).start()
