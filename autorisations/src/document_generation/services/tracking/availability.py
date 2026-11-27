"""Detection de fichier absent et recreation explicite d'un DOCX actif."""
import logging
import smbclient
from django.db import transaction
from django.utils import timezone
from autorisations.models.models_generation import FicheSuivi, DocumentGeneration
from autorisations.models.models_documents import Document, DossierDocument
from .storage import TrackingStorage, TrackingReviewError
from .worker import advisory_lock
from .queue import enabled
from .configuration import choose_template
from .visit import active_docx
from document_generation.services.files.output import _missing

logger = logging.getLogger(__name__)


def file_state(fiche):
    document = fiche.id_document_signe if fiche.id_document_signe_id else fiche.id_generation.id_document if fiche.id_generation_id else None
    if document is None:
        return 'pending'
    try:
        storage=TrackingStorage()
        smbclient.stat(storage.path(document.emplacement.rstrip('/')+'/'+document.titre))
        return 'available'
    except Exception as exc:
        if _missing(exc):
            try:
                smbclient.stat(storage.root)  # Une racine NAS indisponible n'est pas un fichier supprime.
            except Exception:
                return 'unavailable'
            return 'missing'
        return 'unavailable'


def recreate_missing(pk):
    if not enabled():
        raise TrackingReviewError('La fonctionnalite est desactivee.')
    with advisory_lock(pk) as acquired:
        if not acquired:
            raise TrackingReviewError('Une synchronisation est en cours. Reessayez dans un instant.')
        with transaction.atomic():
            fiche=FicheSuivi.objects.select_for_update().get(pk=pk)
            if not active_docx(fiche) or fiche.id_dossier.id_etape_dossier.est_archivage:
                raise TrackingReviewError('Seule une fiche DOCX active peut etre recreee.')
            if fiche.operation_en_cours or fiche.operation_cycle:
                raise TrackingReviewError('Une operation doit etre verifiee avant recreation.')
            if file_state(fiche) != 'missing':
                raise TrackingReviewError('Le fichier existe ou son absence ne peut pas etre confirmee. Aucune recreation.')
            template=choose_template(fiche.id_dossier)
            if template is None:
                raise TrackingReviewError('Aucun modele valide applicable.')
            old_generation=fiche.id_generation_id
            old_document=fiche.id_generation.id_document_id
            if DossierDocument.objects.filter(id_document_id=old_document).exclude(id_dossier=fiche.id_dossier).exists():
                raise TrackingReviewError('Document partage : verification manuelle requise.')
            fiche.id_generation=None
            fiche.id_template=template
            fiche.controles=fiche.template_snapshot=fiche.operation_en_cours={}
            fiche.empreinte_fichier=fiche.empreinte_sources=fiche.derniere_erreur=''
            fiche.derniere_reussite=None
            fiche.reserve_jusqua=fiche.reservation_token=None
            fiche.statut='en_attente';fiche.tentatives=0
            fiche.revision_demandee+=1
            fiche.prochaine_tentative=timezone.now()
            fiche.save()
            DocumentGeneration.objects.filter(pk=old_generation).delete()
            DossierDocument.objects.filter(id_document_id=old_document,id_dossier=fiche.id_dossier).delete()
            Document.objects.filter(pk=old_document).delete()
            logger.warning('Recreation explicite de fiche manquante dossier=%s fiche=%s',fiche.id_dossier.numero,pk)
