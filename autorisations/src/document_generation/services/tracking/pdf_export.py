"""Exports PDF persistants : contrôle du DOCX, conversion locale, publication SMB exclusive."""
from datetime import timedelta
from io import BytesIO
import logging
import ntpath
import posixpath
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

import smbclient
from django.db import close_old_connections, transaction
from django.utils import timezone
from pypdf import PdfReader
from lxml import etree
from PIL import Image

from autorisations.models.models_generation import DocumentTag, FicheSuivi, FicheSuiviExportPdf
from . import sdt
from .cycle import cycle_lock, available_name
from .editing import is_choice_placeholder
from .queue import enabled, request_sync, reserve_next
from .storage import TrackingStorage, TrackingReviewError, digest
from .visit import active_docx
from document_generation.services.files.output import _collision
from document_generation.services.rendering.pdf_preview import PdfPreviewService

logger = logging.getLogger(__name__)
ACTIVE = ('en_attente', 'en_cours')


def filled_picture(archive, part, control):
    ns = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    relpath = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part)+'.rels')
    blips = control.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip')
    if not blips or relpath not in archive.namelist():
        return False
    relations = etree.fromstring(archive.read(relpath), etree.XMLParser(resolve_entities=False, no_network=True))
    for blip in blips:
        relation = next((node for node in relations if node.get('Id') == blip.get('{'+ns+'}embed')), None)
        if relation is None or relation.get('TargetMode') == 'External' or relation.get('Type') != ns+'/image':
            return False
        target = posixpath.normpath(posixpath.join(posixpath.dirname(part), relation.get('Target', '')))
        if target not in archive.namelist():
            return False
        try:
            with Image.open(BytesIO(archive.read(target))) as image:
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            return False
    return True


def required_missing(data, required):
    """Chaque occurrence doit être renseignée ; les indications Word ne comptent pas."""
    found = {code: [] for code in required}
    archive, trees = sdt.read_package(data)
    with archive:
        for part, tree in trees.items():
            for control in tree.findall('.//w:sdt', sdt.NS):
                props = control.find('w:sdtPr', sdt.NS)
                node = props.find('w:tag', sdt.NS) if props is not None else None
                code = node.get(sdt.q('val')) if node is not None else None
                if code not in found:
                    continue
                content = control.find('w:sdtContent', sdt.NS)
                filled = content is not None and not sdt.enabled(props.find('w:showingPlcHdr', sdt.NS))
                if props.find('w:picture', sdt.NS) is not None:
                    filled = filled and filled_picture(archive, part, control)
                else:
                    text = sdt.content_text(content).strip() if content is not None else ''
                    filled = filled and bool(text) and not is_choice_placeholder(text)
                    if filled and props.find('w:date', sdt.NS) is not None:
                        try:
                            filled = bool(sdt.normal_date(text, props))
                        except (TypeError, ValueError):
                            filled = False
                found[code].append(filled)
    return [label for code, label in required.items() if not found[code] or not all(found[code])]


def requirements(row, data):
    # Le snapshot définit les tags attendus, même si un contrôle a été retiré du Word.
    codes = set(row.template_snapshot.get('sources', {}))
    codes.update(item.get('tag') for item in row.template_snapshot.get('controles', []))
    archive, trees = sdt.read_package(data)
    with archive:
        for tree in trees.values():
            codes.update(node.get(sdt.q('val')) for node in tree.findall('.//w:sdtPr/w:tag', sdt.NS))
    required = dict(DocumentTag.objects.filter(code__in=codes, obligatoire=True).order_by('libelle', 'code').values_list('code', 'libelle'))
    return required_missing(data, required)


def get_row(pk):
    row = FicheSuivi.objects.select_related('id_dossier__id_etape_dossier', 'id_generation__id_document').get(pk=pk)
    if not active_docx(row) or row.id_dossier.id_etape_dossier.est_archivage:
        raise TrackingReviewError('Seule une fiche Word active peut être exportée.')
    document = row.id_generation.id_document
    source = document.emplacement.rstrip('/') + '/' + document.titre
    if source != row.template_snapshot.get('document_relative'):
        raise TrackingReviewError('L’association de la fiche Word doit être vérifiée.')
    expected_work = PurePosixPath(row.id_dossier.emplacement)/'Work'
    if str(PurePosixPath(source).parent).casefold() != str(expected_work).casefold():
        raise TrackingReviewError('La fiche Word doit se trouver dans le dossier Work du dossier.')
    return row, source


def count_files(storage, source):
    path = PurePosixPath(source)
    pattern = re.compile(re.escape(path.stem) + r'(?:_(?:[2-9]|[1-9][0-9]+))?\.pdf', re.IGNORECASE)
    # path() vérifie la racine et les parents ; son dernier composant n'est pas ouvert.
    folder = ntpath.dirname(storage.path(str(path.parent) + '/.agida_export_check'))
    return sum(1 for entry in smbclient.scandir(folder) if pattern.fullmatch(entry.name) and entry.is_file())


def job_payload(job):
    if job is None:
        return None
    return {'id':job.pk, 'statut':job.statut, 'fichier':PurePosixPath(job.cible).name if job.cible else '',
            'erreur':job.erreur, 'duree_secondes':job.duree_secondes}


def expire_jobs(pk):
    # Une interruption serveur ne doit pas laisser « en cours » indéfiniment.
    stale = list(FicheSuiviExportPdf.objects.filter(id_fiche_id=pk, statut='en_cours',
        date_debut__lt=timezone.now()-timedelta(minutes=10)))
    for job in stale:
        success = False
        if job.cible and job.empreinte_pdf:
            try:
                success = digest(TrackingStorage().read(job.cible)) == job.empreinte_pdf
            except OSError:
                pass
        FicheSuiviExportPdf.objects.filter(pk=job.pk, statut='en_cours').update(
            statut='succes' if success else 'erreur', date_fin=timezone.now(),
            erreur='' if success else 'L’export a été interrompu. Vérifiez Work avant de relancer.')


def status(pk):
    expire_jobs(pk)
    row, source = get_row(pk)
    job = (FicheSuiviExportPdf.objects.filter(id_fiche=row, statut__in=ACTIVE).first()
        or FicheSuiviExportPdf.objects.filter(id_fiche=row, generation_id=row.id_generation_id).first())
    if job and job.statut == 'en_attente':
        launch(job.pk)
        job.refresh_from_db()
    if job and job.statut in ACTIVE:
        return {'missing':[], 'count':0, 'job':job_payload(job), 'generation':row.id_generation_id,
                'version':'', 'can_export':False}
    storage = TrackingStorage()
    data = storage.read(source)
    missing = requirements(row, data)
    return {'missing':missing, 'count':count_files(storage, source), 'job':job_payload(job),
            'generation':row.id_generation_id, 'version':digest(data),
            'can_export':not missing and not (job and job.statut in ACTIVE)}


def enqueue(pk, user, *, generation, version, count):
    # Le POST doit confirmer exactement la fiche et le nombre annoncés par le dialogue.
    storage = TrackingStorage()
    expire_jobs(pk)
    with cycle_lock(pk):
        row, source = get_row(pk)
        with storage.exclusive(source) as held:
            data = held.read()
        missing = requirements(row, data)
        if missing:
            raise TrackingReviewError('Champs obligatoires à compléter : ' + ', '.join(missing))
        if generation != row.id_generation_id or version != digest(data) or count != count_files(storage, source):
            raise TrackingReviewError('La fiche ou le nombre d’exports a changé. Vérifiez puis confirmez à nouveau.')
        with transaction.atomic():
            FicheSuivi.objects.select_for_update().get(pk=pk)
            running = FicheSuiviExportPdf.objects.filter(id_fiche_id=pk, statut__in=ACTIVE).first()
            if running:
                return running
            job = FicheSuiviExportPdf.objects.create(id_fiche=row, user=user,
                generation_id=row.id_generation_id, source=source)
            transaction.on_commit(lambda:launch(job.pk))
        return job


def synchronize(row):
    from .worker import TrackingWorker
    request_sync(row.id_dossier_id, existing_only=True)
    deadline = monotonic()+60
    while monotonic()<deadline:
        reservation = reserve_next(numero=row.id_dossier.numero)
        if reservation:
            TrackingWorker().process(*reservation)
        row.refresh_from_db()
        if row.statut == FicheSuivi.Statut.SYNCHRONISE and row.revision_traitee >= row.revision_demandee:
            return
        if row.statut in (FicheSuivi.Statut.ERREUR, FicheSuivi.Statut.A_VERIFIER):
            raise TrackingReviewError('La synchronisation de la fiche a échoué. Vérifiez sa disponibilité dans Word avant de relancer.')
        sleep(.5)
    raise TrackingReviewError('La fiche est encore en cours d’actualisation ou ouverte dans Word. Réessayez après sa fermeture.')


def process(job_id):
    start = monotonic()
    storage = TrackingStorage()
    try:
        job = FicheSuiviExportPdf.objects.get(pk=job_id)
        row, source = get_row(job.id_fiche_id)
        if row.id_generation_id != job.generation_id or source != job.source:
            raise TrackingReviewError('La fiche a été remplacée. Relancez depuis la nouvelle fiche.')
        synchronize(row)
        with cycle_lock(row.pk):
            row, source = get_row(row.pk)
            if row.id_generation_id != job.generation_id or source != job.source:
                raise TrackingReviewError('La fiche a été remplacée pendant sa préparation.')
            with storage.exclusive(source) as held:
                data = held.read()
            missing = requirements(row, data)
            if missing:
                raise TrackingReviewError('Champs obligatoires à compléter : '+', '.join(missing))
            fingerprint = digest(data)
        with TemporaryDirectory(prefix='agida_export_pdf_') as temporary:
            local = Path(temporary)/PurePosixPath(source).name
            local.write_bytes(data)
            pdf = PdfPreviewService().convert_docx_to_pdf(local, Path(temporary)/'converted').read_bytes()
        reader = PdfReader(BytesIO(pdf))
        if reader.is_encrypted or not reader.pages:
            raise TrackingReviewError('Le PDF produit est vide ou protégé.')
        # Pas de verrou NAS pendant la conversion ; refuser une publication devenue obsolète.
        with cycle_lock(row.pk):
            current, current_source = get_row(row.pk)
            if current.id_generation_id != job.generation_id or current_source != source:
                raise TrackingReviewError('La fiche a été remplacée pendant l’export.')
            with storage.exclusive(source) as held:
                if digest(held.read()) != fingerprint:
                    raise TrackingReviewError('La fiche Word a changé pendant la conversion. Relancez l’export pour inclure ces modifications.')
                if requirements(current, data):
                    raise TrackingReviewError('Les tags obligatoires ont changé. Vérifiez les champs avant de relancer.')
                for attempt in range(10):
                    target = available_name(storage, str(PurePosixPath(source).parent), PurePosixPath(source).stem+'.pdf')
                    FicheSuiviExportPdf.objects.filter(pk=job_id, statut='en_cours').update(
                        cible=target, empreinte_source=fingerprint, empreinte_pdf=digest(pdf))
                    try:
                        storage.create(target, pdf)
                        break
                    except OSError as exc:
                        if not _collision(exc):
                            raise
                else:
                    raise TrackingReviewError('Plusieurs fichiers ont été créés simultanément. Relancez l’export.')
                if digest(storage.read(target)) != digest(pdf):
                    raise TrackingReviewError('L’écriture du PDF n’a pas pu être vérifiée.')
        FicheSuiviExportPdf.objects.filter(pk=job_id, statut='en_cours').update(statut='succes',
            date_fin=timezone.now(), duree_secondes=round(monotonic()-start, 2))
        logger.info('Export PDF terminé fiche=%s export=%s user=%s fichier=%s', row.pk, job_id, job.user_id, target)
    except Exception as exc:
        logger.exception('Export PDF impossible export=%s', job_id)
        message = str(exc) if isinstance(exc, TrackingReviewError) else 'L’export PDF a échoué. Vérifiez la disponibilité du document et de LibreOffice, puis réessayez.'
        FicheSuiviExportPdf.objects.filter(pk=job_id, statut='en_cours').update(statut='erreur',
            erreur=message, date_fin=timezone.now(), duree_secondes=round(monotonic()-start, 2))


def launch(job_id):
    if not enabled():
        return
    # Réservation atomique partagée par tous les processus web et tous les utilisateurs.
    if not FicheSuiviExportPdf.objects.filter(pk=job_id, statut='en_attente').update(statut='en_cours', date_debut=timezone.now()):
        return
    def run():
        close_old_connections()
        try:
            process(job_id)
        finally:
            close_old_connections()
    try:
        Thread(target=run, name=f'fiche-pdf-{job_id}', daemon=True).start()
    except Exception:
        FicheSuiviExportPdf.objects.filter(pk=job_id, statut='en_cours').update(statut='en_attente', date_debut=None)
        logger.exception('Lancement export PDF impossible export=%s', job_id)
