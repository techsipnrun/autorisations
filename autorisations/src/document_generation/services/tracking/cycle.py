"""Socle des cycles. Les vues métier appelleront ces opérations à l'étape suivante.

Les préparations sont persistées avant le NAS. Ne jamais les appeler dans une
transaction englobante qui pourrait annuler le journal après un déplacement.
"""
from contextlib import contextmanager
from pathlib import PurePosixPath
from uuid import uuid4
from io import BytesIO

import smbclient
from django.db import connection, transaction
from django.utils import timezone

from autorisations.models.models_documents import Document, DossierDocument, DocumentNature, DocumentFormat
from autorisations.models.models_generation import FicheSuivi, DocumentGeneration
from document_generation.services.tracking.queue import enabled
from document_generation.services.tracking.storage import TrackingStorage, TrackingReviewError, TrackingBusyError, digest, packed
from document_generation.services.files.output import _missing


def validate_signed_upload(upload):
    if upload is None:
        raise TrackingReviewError('La fiche de suivi signée au format PDF est obligatoire.')
    if PurePosixPath(upload.name).suffix.lower() != '.pdf':
        raise TrackingReviewError('La fiche de suivi signée doit être au format PDF.')
    if upload.size > 25 * 1024 * 1024:
        raise TrackingReviewError('La fiche de suivi signée dépasse 25 Mio.')
    data = upload.read(25 * 1024 * 1024 + 1)
    upload.seek(0)
    if len(data) > 25 * 1024 * 1024:
        raise TrackingReviewError('La fiche de suivi signée dépasse 25 Mio.')
    if not data.startswith(b'%PDF-') or b'%%EOF' not in data[-4096:]:
        raise TrackingReviewError('Le fichier fourni n’est pas un PDF complet.')
    try:
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError('PDF chiffré ou vide')
        for page in reader.pages:
            page.get('/Type')
    except Exception as exc:
        raise TrackingReviewError('Le PDF est illisible, vide ou protégé par un mot de passe.') from exc
    return data


def cycle_finished(fiche):
    return bool(fiche.id_document_signe_id or fiche.id_dossier.id_etape_dossier.est_archivage)


def can_replace_signed(fiche, user):
    return bool(enabled() and user and user.is_authenticated and fiche.id_document_signe_id
                and fiche.etat_cycle == 'signe'
                and (user.is_superuser or (fiche.id_deposant_id and fiche.id_deposant_id == user.pk)))


def replace_signed(pk, upload, user, storage=None):
    """Archiver l'ancien PDF avant publication, avec journal de reprise durable."""
    pdf = validate_signed_upload(upload)
    storage = storage or TrackingStorage()
    with cycle_lock(pk):
        fiche = FicheSuivi.objects.select_related('id_document_signe', 'id_dossier').get(pk=pk)
        if not can_replace_signed(fiche, user):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied('Seuls le déposant initial et un superutilisateur peuvent remplacer cette fiche.')
        root = fiche.id_dossier.emplacement.rstrip('/')
        document = fiche.id_document_signe
        if document.emplacement.rstrip('/') != root:
            raise TrackingReviewError('La fiche signée doit se trouver à la racine du dossier.')
        operation = fiche.operation_cycle
        if operation:
            if operation.get('kind') != 'replace' or operation.get('after_sha256') != digest(pdf):
                raise TrackingReviewError('Une autre opération attend une reprise. Utilisez le même PDF.')
        else:
            source = root + '/' + document.titre
            target = root + f'/Fiche_de_suivi_{fiche.id_dossier.numero}.pdf'
            if target != source and read_optional(storage, target) is not None:
                raise TrackingReviewError('Un PDF existe déjà au nouvel emplacement ; aucun écrasement.')
            work = root + '/Work/'
            storage.ensure(work)
            archive = available_name(storage, work, document.titre)
            operation = {'kind': 'replace', 'token': str(uuid4()), 'source': source,
                'archive': archive, 'target': target, 'prepared_base64': packed(pdf),
                'before_sha256': digest(storage.read(source)), 'after_sha256': digest(pdf)}
            FicheSuivi.objects.filter(pk=pk).update(operation_cycle=operation, date_modification=timezone.now())
        archived = read_optional(storage, operation['archive'])
        if archived is None:
            resume_move(storage, {'source': operation['source'], 'target': operation['archive'],
                                 'sha256': operation['before_sha256']})
        elif digest(archived) != operation['before_sha256']:
            raise TrackingReviewError('La copie précédente dans Work ne correspond plus au journal.')
        elif operation['source'] != operation['target'] and read_optional(storage, operation['source']) is not None:
            raise TrackingReviewError('Deux versions de l’ancienne fiche existent ; vérifier les fichiers.')
        storage.publish(operation)
        with transaction.atomic():
            current = FicheSuivi.objects.select_for_update().get(pk=pk)
            if current.operation_cycle.get('token') != operation['token']:
                raise TrackingReviewError('Le remplacement a changé ; vérification nécessaire.')
            document.titre = operation['target'].rsplit('/', 1)[1]
            document.emplacement = root + '/'
            document.save(update_fields=['titre', 'emplacement'])
            current.operation_cycle = {}
            current.save(update_fields=['operation_cycle', 'date_modification'])


@contextmanager
def cycle_lock(pk):
    if not enabled():
        raise TrackingReviewError('La fonctionnalité Fiche de suivi est désactivée.')
    if connection.in_atomic_block:
        raise TrackingReviewError('La préparation du cycle doit précéder la transaction métier.')
    from document_generation.services.tracking.worker import advisory_lock
    with advisory_lock(pk) as acquired:
        if not acquired:
            raise TrackingBusyError('Une actualisation est en cours. Réessayez dans quelques instants.')
        yield


def read_optional(storage, path):
    try:
        return storage.read(path)
    except OSError as exc:
        if not _missing(exc):
            raise
        return None


def available_name(storage, folder, name):
    """Noms sans écrasement ; la publication doit encore refuser une collision."""
    stem, suffix = PurePosixPath(name).stem, PurePosixPath(name).suffix
    for index in range(1, 10001):
        candidate = name if index == 1 else f'{stem}_{index}{suffix}'
        path = folder.rstrip('/') + '/' + candidate
        if (read_optional(storage, path) is None
                and not Document.objects.filter(emplacement__in=[folder.rstrip('/'), folder.rstrip('/')+'/'],
                                                titre__iexact=candidate).exists()):
            return path
    raise TrackingReviewError('Aucun nom de fichier disponible.')


def resume_move(storage, operation, *, reverse=False):
    """Un rename sans remplacement. Une version ambiguë n'est jamais écrasée."""
    source, target = operation['source'], operation['target']
    if reverse:
        source, target = target, source
    before, after = read_optional(storage, source), read_optional(storage, target)
    expected = operation['sha256']
    if before is None and after is not None and digest(after) == expected:
        return
    if before is None or digest(before) != expected or after is not None:
        raise TrackingReviewError('Déplacement ambigu : vérifier les fichiers avant de poursuivre.')
    # Le serveur SMB doit refuser le rename si Word ne partage pas la suppression.
    smbclient.rename(storage.path(source), storage.path(target))
    if digest(storage.read(target)) != expected:
        raise TrackingReviewError('Le fichier déplacé ne correspond plus au journal.')


def prepare_signature(pk, pdf, storage=None, *, archived=False):
    """Préparer un PDF déjà validé par le formulaire, sans changer l'étape métier."""
    if not pdf.startswith(b'%PDF-') or b'%%EOF' not in pdf[-4096:]:
        raise TrackingReviewError('Un fichier PDF complet est obligatoire.')
    storage = storage or TrackingStorage()
    with cycle_lock(pk):
        fiche = FicheSuivi.objects.select_related('id_dossier__id_etape_dossier').get(pk=pk)
        if fiche.id_dossier.id_etape_dossier.est_archivage and not archived:
            raise TrackingReviewError('Le dossier est archivé ; le dépôt est refusé.')
        if archived and not fiche.id_dossier.id_etape_dossier.est_archivage:
            raise TrackingReviewError('Le dossier doit encore être archivé pour ce dépôt.')
        operation = fiche.operation_cycle
        if fiche.etat_cycle == 'signature' and operation.get('kind') == 'sign':
            if operation['after_sha256'] != digest(pdf):
                raise TrackingReviewError('Un autre PDF est déjà en cours de dépôt ; reprendre cette opération.')
        else:
            if fiche.etat_cycle != 'actif' or operation or fiche.operation_en_cours:
                raise TrackingReviewError('Le cycle ne permet pas un nouveau dépôt.')
            root = fiche.id_dossier.emplacement.rstrip('/')
            filename = f'Fiche_de_suivi_{fiche.id_dossier.numero}.pdf'
            target = root + '/' + filename
            if read_optional(storage, target) is not None:
                raise TrackingReviewError('Une fiche signée existe déjà à la racine ; aucun écrasement.')
            if Document.objects.filter(id_nature__nature='Fiche de suivi signée',
                                       dossierdocument__id_dossier=fiche.id_dossier).exists():
                raise TrackingReviewError('Une fiche signée est déjà rattachée au dossier.')
            operation = {'kind': 'sign', 'token': str(uuid4()), 'cycle': fiche.numero_cycle,
                'target': target, 'prepared_base64': packed(pdf), 'after_sha256': digest(pdf),
                'root': root + '/', 'filename': filename}
            FicheSuivi.objects.filter(pk=pk).update(etat_cycle='signature', operation_cycle=operation,
                reservation_token=None, reserve_jusqua=None, date_modification=timezone.now())
        # Reprise idempotente : un fichier différent à la destination bloque.
        storage.publish(operation)
        return operation['token']


def confirm_signature(pk, token, *, user=None, archived=False):
    """Appeler dans la transaction confirmant le dépôt de l'acte signé."""
    if not enabled() or not connection.in_atomic_block:
        raise TrackingReviewError('Confirmation attendue dans la transaction métier active.')
    fiche = FicheSuivi.objects.select_for_update().select_related('id_dossier__id_etape_dossier').get(pk=pk)
    operation = fiche.operation_cycle
    if fiche.etat_cycle != 'signature' or operation.get('kind') != 'sign' or operation.get('token') != token:
        raise TrackingReviewError('Le dépôt de la fiche a changé.')
    if archived and not fiche.id_dossier.id_etape_dossier.est_archivage:
        raise TrackingReviewError('Le dossier doit encore être archivé pour ce dépôt.')
    if not archived and fiche.id_dossier.id_etape_dossier.etape != 'Acte à envoyer':
        raise TrackingReviewError('La transmission de l’acte signé doit être confirmée dans la même transaction.')
    document = Document.objects.create(titre=operation['filename'], emplacement=operation['root'],
        id_nature=DocumentNature.objects.get(nature='Fiche de suivi signée', actif=True, est_acte=False),
        id_format=DocumentFormat.objects.get(format__iexact='pdf'))
    DossierDocument.objects.create(id_dossier=fiche.id_dossier, id_document=document)
    fiche.id_document_signe = document
    fiche.id_deposant = user
    fiche.etat_cycle, fiche.operation_cycle = 'signe', {}
    fiche.save(update_fields=['id_document_signe', 'id_deposant', 'etat_cycle', 'operation_cycle', 'date_modification'])
    return document


def request_signature_reset(dossier_id):
    """Programmer la remise à zéro dans le worker, avec son journal NAS habituel."""
    if not enabled():
        return
    from .queue import request_sync
    with transaction.atomic():
        fiche = FicheSuivi.objects.select_for_update().filter(id_dossier_id=dossier_id, etat_cycle='actif').first()
        if fiche is None or fiche.id_generation_id is None:
            return
        fiche.template_snapshot = {**fiche.template_snapshot, 'reset_signatures': str(uuid4())}
        fiche.save(update_fields=['template_snapshot', 'date_modification'])
        request_sync(dossier_id, existing_only=True)


def prepare_reopening(pk, storage=None):
    storage = storage or TrackingStorage()
    with cycle_lock(pk):
        fiche = FicheSuivi.objects.select_related('id_dossier__id_etape_dossier', 'id_document_signe').get(pk=pk)
        if fiche.etat_cycle == 'reouverture':
            operation = fiche.operation_cycle
        else:
            if fiche.operation_cycle or fiche.operation_en_cours:
                raise TrackingReviewError('Une opération précédente doit être résolue avant la réouverture.')
            if not cycle_finished(fiche):
                return None  # Avis/compléments : même cycle, rien à détacher.
            operation = {'kind': 'reopen', 'token': str(uuid4()), 'cycle': fiche.numero_cycle}
            if fiche.id_document_signe_id:
                document = fiche.id_document_signe
                root = fiche.id_dossier.emplacement.rstrip('/')
                source = document.emplacement.rstrip('/') + '/' + document.titre
                if document.emplacement.rstrip('/') != root:
                    raise TrackingReviewError('La fiche signée doit être à la racine du dossier.')
                work = root + '/Work/'
                storage.ensure(work)
                operation.update(source=source, target=available_name(storage, work, document.titre),
                                 sha256=digest(storage.read(source)))
            # Une réservation déjà obtenue par un worker devient inopérante.
            FicheSuivi.objects.filter(pk=pk).update(etat_cycle='reouverture', operation_cycle=operation,
                reservation_token=None, reserve_jusqua=None, date_modification=timezone.now())
        if operation.get('kind') != 'reopen':
            raise TrackingReviewError('Journal de réouverture invalide.')
        if 'source' in operation:
            resume_move(storage, operation)
        return operation['token']


def cancel_reopening(pk, token, storage=None):
    """À appeler si DN refuse ; conserve le journal si le retour NAS échoue."""
    storage = storage or TrackingStorage()
    with cycle_lock(pk):
        fiche = FicheSuivi.objects.get(pk=pk)
        operation = fiche.operation_cycle
        if operation.get('kind') != 'reopen' or operation.get('token') != token:
            raise TrackingReviewError('La réouverture a changé.')
        if 'source' in operation:
            resume_move(storage, operation, reverse=True)
        FicheSuivi.objects.filter(pk=pk).update(etat_cycle='signe' if fiche.id_document_signe_id else 'actif',
            operation_cycle={}, date_modification=timezone.now())


def confirm_reopening(pk, token):
    """Dans la même transaction que le retour local en instruction, après DN.

    Aucun fichier n'est supprimé. La prochaine consultation créera le DOCX.
    """
    if not enabled() or not connection.in_atomic_block:
        raise TrackingReviewError('Confirmation attendue dans la transaction métier active.')
    fiche = FicheSuivi.objects.select_for_update().select_related('id_dossier__id_etape_dossier').get(pk=pk)
    if (fiche.etat_cycle != 'reouverture' or fiche.operation_cycle.get('token') != token
            or fiche.id_dossier.id_etape_dossier.etape != 'En instruction'):
        raise TrackingReviewError('Réouverture non confirmée ou dossier hors instruction.')
    old_generation, signed = fiche.id_generation_id, fiche.id_document_signe_id
    old_document = fiche.id_generation.id_document_id if old_generation else None
    fiche.id_generation = fiche.id_document_signe = None
    fiche.id_deposant = None
    fiche.etat_cycle, fiche.operation_cycle = 'actif', {}
    fiche.numero_cycle += 1
    fiche.controles = fiche.template_snapshot = fiche.operation_en_cours = {}
    fiche.empreinte_fichier = fiche.empreinte_sources = fiche.derniere_erreur = ''
    fiche.derniere_reussite = None
    fiche.revision_demandee, fiche.revision_traitee = 1, 0
    fiche.statut, fiche.tentatives = 'en_attente', 0
    fiche.prochaine_tentative = timezone.now()
    fiche.save()
    if old_generation:
        DocumentGeneration.objects.filter(pk=old_generation, id_dossier=fiche.id_dossier).delete()
    for document_id in {old_document, signed} - {None}:
        DossierDocument.objects.filter(id_document_id=document_id, id_dossier=fiche.id_dossier).delete()
        if DossierDocument.objects.filter(id_document_id=document_id).exists():
            raise TrackingReviewError('Ancienne fiche partagée avec un autre dossier : nettoyage refusé.')
        Document.objects.filter(pk=document_id).delete()
