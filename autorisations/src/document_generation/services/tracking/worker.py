"""Traitement DEV des fiches : file durable, fencing PostgreSQL et verrou SMB."""
from contextlib import contextmanager
from datetime import timedelta
import json
import logging

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils import timezone

from autorisations.models.models_documents import Document, DocumentFormat, DocumentNature, DossierDocument
from autorisations.models.models_generation import DocumentGeneration, FicheSuivi
from document_generation.services.files.filename import resolve_filename
from document_generation.services.files.output import resolve_destination, _missing
from document_generation.services.templates.template_path import read_template_bytes
from document_generation.services.tracking.analysis import analyze_tracking
from document_generation.services.tracking.configuration import resolve_values, template_snapshot, choose_template
from document_generation.services.tracking.queue import enabled, reserve_next, request_sync
from document_generation.services.tracking.sdt import plan_update
from document_generation.services.tracking.storage import TrackingStorage, TrackingReviewError, digest, recovery_decision, write_verified, journal_bytes

logger = logging.getLogger('document_generation.services.tracking_worker')


class LostReservation(RuntimeError):
    pass


def json_value(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def sources_digest(values, errors):
    return digest(json.dumps(json_value({'values': values, 'errors': errors}), sort_keys=True,
                             separators=(',', ':'), ensure_ascii=False).encode('utf-8'))


def retry_delay(attempts, *, locked=False):
    return timedelta(minutes=min(15 if locked else 60, 3 * 2 ** min(max(attempts - 1, 0), 5)))


@contextmanager
def advisory_lock(pk):
    if connection.vendor != 'postgresql':
        raise RuntimeError('Le traitement des fiches nécessite PostgreSQL.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_lock(%s, %s)', [0x41474944, pk])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s, %s)', [0x41474944, pk])


class TrackingWorker:
    def __init__(self, storage_factory=TrackingStorage):
        self.storage_factory = storage_factory

    def checkpoint(self, row, **values):
        updated = FicheSuivi.objects.filter(pk=row.pk, reservation_token=row.reservation_token,
            statut=FicheSuivi.Statut.EN_COURS).update(**values, date_modification=timezone.now())
        if updated != 1:
            raise LostReservation('La réservation a changé ; arrêt avant toute nouvelle écriture.')
        for key, value in values.items():
            setattr(row, key, value)

    def finish(self, row, revision, fields, fingerprint, values, errors, events):
        review = [event for event in events if event['status'] in (
            'missing_control', 'renamed_control', 'invalid_identity', 'unsupported_content', 'invalid_value')
            or (event['status'] == 'source_unavailable' and event['tag'] not in row.template_snapshot['sources'])]
        with transaction.atomic():
            current = FicheSuivi.objects.select_for_update().get(pk=row.pk)
            if current.reservation_token != row.reservation_token:
                raise LostReservation('La réservation a changé avant confirmation.')
            current.controles = fields
            reset = row.template_snapshot.get('reset_signatures')
            if reset and current.template_snapshot.get('reset_signatures') == reset:
                current.template_snapshot = {key: value for key, value in current.template_snapshot.items() if key != 'reset_signatures'}
            current.empreinte_fichier = fingerprint
            current.empreinte_sources = sources_digest(values, errors)
            current.operation_en_cours = {}
            current.revision_traitee = revision
            current.reserve_jusqua = current.reservation_token = None
            current.derniere_reussite = timezone.now() if not errors and not review else current.derniere_reussite
            current.derniere_erreur = json.dumps({'sources': errors, 'controles': review}, ensure_ascii=False) if errors or review else ''
            if review:
                current.statut = FicheSuivi.Statut.A_VERIFIER
            elif errors:
                current.statut = FicheSuivi.Statut.ERREUR
            elif current.revision_demandee > revision:
                current.statut = FicheSuivi.Statut.EN_ATTENTE
            else:
                current.statut = FicheSuivi.Statut.SYNCHRONISE
                current.tentatives = 0
            current.prochaine_tentative = timezone.now() + (retry_delay(current.tentatives) if errors else timedelta())
            current.save()
            logger.info('Fiche traitee id=%s statut=%s revision=%s',
                        row.pk, current.statut, revision)
            return current.statut

    def defer(self, row, error, *, review=False, locked=False):
        # Le journal est volontairement conservé pour la prochaine tentative.
        status = FicheSuivi.Statut.A_VERIFIER if review else FicheSuivi.Statut.EN_ATTENTE if locked else FicheSuivi.Statut.ERREUR
        FicheSuivi.objects.filter(pk=row.pk, reservation_token=row.reservation_token).update(
            statut=status, derniere_erreur=str(error)[:4000], reserve_jusqua=None, reservation_token=None,
            prochaine_tentative=timezone.now() + retry_delay(row.tentatives, locked=locked),
            date_modification=timezone.now())
        logger.warning('Fiche reportee id=%s statut=%s verrou=%s verification=%s motif=%s',
                       row.pk, status, locked, review, error)
        return status

    def process(self, pk, token):
        if not enabled():
            raise RuntimeError('Fiches de suivi désactivées ou environnement non DEV.')
        row = FicheSuivi.objects.select_related('id_template__id_nature', 'id_dossier',
            'id_generation__id_document').get(pk=pk)
        if row.reservation_token != token:
            return 'reservation_perdue'
        revision = row.revision_demandee
        try:
            with advisory_lock(pk) as acquired:
                if not acquired:
                    return self.defer(row, 'Une autre instance traite cette fiche.', locked=True)
                # Relire après acquisition : un dépôt ou une réouverture a pu nous précéder.
                row.refresh_from_db(fields=['etat_cycle', 'reservation_token'])
                if row.etat_cycle != 'actif' or row.reservation_token != token:
                    return 'cycle_suspendu'
                storage = self.storage_factory()
                if row.id_generation_id is None:
                    values, errors = self.create_or_recover(row, storage)
                    fresh, fresh_errors = resolve_values(row.id_dossier, row.template_snapshot['sources'])
                    if sources_digest(fresh, fresh_errors) != sources_digest(values, errors):
                        request_sync(row.id_dossier_id, existing_only=True)
                    # Une source en erreur n'est jamais injectée comme une valeur vide.
                    return self.finish(row, revision, row.controles, row.empreinte_fichier,
                                       values, errors, row.operation_events)
                sources = row.template_snapshot.get('sources')
                if not isinstance(sources, dict) or not sources:
                    raise TrackingReviewError('Snapshot des sources absent ; aucune régénération automatique.')
                values, errors = resolve_values(row.id_dossier, sources)
                document = row.id_generation.id_document
                target = document.emplacement.rstrip('/') + '/' + document.titre
                if target != row.template_snapshot.get('document_relative'):
                    raise TrackingReviewError('L’emplacement de la fiche a changé ; vérifier son association.')
                with storage.exclusive(target) as held:
                    before = held.read()
                    if row.operation_en_cours:
                        intent = row.operation_en_cours
                        if intent.get('kind') != 'update' or intent.get('target') != target:
                            raise TrackingReviewError('Journal incompatible avec la fiche.')
                        self.verify_checkpoint(storage, intent)
                        decision = recovery_decision(before, intent)
                        fields = intent['fields_after'] if decision == 'applied' else intent['fields_before']
                        self.checkpoint(row, controles=fields, operation_en_cours={}, empreinte_fichier=digest(before))
                    source, fields = before, row.controles
                    if row.template_snapshot.get('reset_signatures'):
                        from .signing import clear_signatures
                        source, fields = clear_signatures(before, fields)
                    plan = plan_update(source, values, fields,
                        manual_tags=[tag for tag, source in sources.items() if source == {'origine': 'MANUELLE'}])
                    if plan.data != before:
                        work = document.emplacement
                        intent = {**storage.checkpoint(work, row.pk, before, plan.data),
                            'kind': 'update', 'target': target, 'fields_before': row.controles,
                            'fields_after': plan.fields}
                        self.checkpoint(row, operation_en_cours=intent)
                        write_verified(held, plan.data)
                    return self.finish(row, revision, plan.fields, digest(plan.data), values, errors, plan.events)
        except LostReservation:
            logger.warning('Réservation de fiche perdue id=%s', pk)
            return 'reservation_perdue'
        except TrackingReviewError as exc:
            return self.defer(row, exc, review=True)
        except Exception as exc:
            locked = getattr(exc, 'ntstatus', None) == 0xC0000043
            if not locked:
                logger.exception('Synchronisation fiche impossible id=%s', pk)
            if _missing(exc) and row.id_generation_id:
                return self.defer(row, 'Fiche introuvable ; aucune recréation automatique.', review=True)
            return self.defer(row, 'Word ou un autre accès verrouille la fiche.' if locked else str(exc), locked=locked)

    @staticmethod
    def verify_checkpoint(storage, intent):
        if (digest(journal_bytes(storage, intent, 'backup')) != intent['before_sha256']
                or digest(journal_bytes(storage, intent, 'prepared')) != intent['after_sha256']):
            raise TrackingReviewError('Sauvegarde ou version préparée altérée ; aucune restauration.')

    def create_or_recover(self, row, storage):
        intent = row.operation_en_cours
        if not intent:
            template = choose_template(row.id_dossier)
            if template is None:
                raise ValueError('Aucun modèle actif de fiche n’est applicable au dossier.')
            if template.pk != row.id_template_id:
                self.checkpoint(row, id_template=template)
            source = read_template_bytes(template)
            report = analyze_tracking(template, source)
            if not report.valide:
                raise TrackingReviewError('Modèle SDT invalide : ' + '; '.join(report.erreurs))
            snapshot = template_snapshot(template, source)
            snapshot['controles'] = report.controles
            values, errors = resolve_values(row.id_dossier, snapshot['sources'])
            plan = plan_update(source, values,
                manual_tags=[tag for tag, mapping in snapshot['sources'].items() if mapping == {'origine': 'MANUELLE'}])
            _, parts, _ = resolve_destination(template, row.id_dossier)
            work = '/'.join(parts) + '/'
            storage.ensure(work)
            filename = resolve_filename(template.nom_fichier, row.id_dossier)
            from document_generation.services.tracking.cycle import available_name
            target = available_name(storage, work, filename)
            filename = target.rsplit('/', 1)[1]
            if Document.objects.filter(emplacement__iexact=work, titre__iexact=filename).exists():
                raise TrackingReviewError('Cette destination est déjà déclarée dans AGIDA.')
            snapshot['document_relative'] = target
            intent = {**storage.checkpoint(work, row.pk, source, plan.data), 'kind': 'create',
                'target': target, 'work': work, 'filename': filename, 'fields_after': plan.fields,
                'events': plan.events, 'context': json_value(values), 'source_errors': errors}
            self.checkpoint(row, template_snapshot=snapshot, operation_en_cours=intent)
        else:
            if intent.get('kind') != 'create':
                raise TrackingReviewError('Intention de création inconnue.')
            self.verify_checkpoint(storage, intent)
            # Reprendre exactement le document préparé ; actualiser les nouvelles données au passage suivant.
            values, errors = intent['context'], intent['source_errors']
        storage.publish(intent)
        with transaction.atomic():
            current = FicheSuivi.objects.select_for_update().get(pk=row.pk)
            if current.reservation_token != row.reservation_token:
                raise LostReservation()
            if current.id_generation_id is not None:
                raise TrackingReviewError('La fiche a déjà été associée par un autre traitement.')
            if Document.objects.filter(emplacement__iexact=intent['work'], titre__iexact=intent['filename']).exists():
                raise TrackingReviewError('Le fichier est déjà associé dans AGIDA ; vérification nécessaire.')
            nature = DocumentNature.objects.get(nature='Fiche de suivi', est_acte=False, actif=True)
            docx = DocumentFormat.objects.get(format__iexact='docx')
            document = Document.objects.create(id_format=docx, id_nature=nature,
                titre=intent['filename'], emplacement=intent['work'], description='Fiche de suivi synchronisée AGIDA.')
            DossierDocument.objects.create(id_dossier=row.id_dossier, id_document=document)
            generation = DocumentGeneration.objects.create(id_template=row.id_template, id_dossier=row.id_dossier,
                id_document=document, user=None, context_snapshot={'sdt': intent['context']},
                template_snapshot=row.template_snapshot)
            current.id_generation = generation
            current.controles = intent['fields_after']
            current.empreinte_fichier = intent['after_sha256']
            current.operation_en_cours = {}
            current.save(update_fields=['id_generation', 'controles', 'empreinte_fichier', 'operation_en_cours', 'date_modification'])
            row.id_generation = generation
            row.controles, row.empreinte_fichier = current.controles, current.empreinte_fichier
            row.operation_en_cours = {}
            row.operation_events = intent['events']
        return values, errors


def run_batch(*, limit=25, numero=None):
    results, seen = [], []
    for _ in range(limit):
        reserved = reserve_next(excluded=seen, numero=numero)
        if reserved is None:
            break
        pk, token = reserved
        seen.append(pk)
        results.append({'id': pk, 'statut': TrackingWorker().process(pk, token)})
    return results
