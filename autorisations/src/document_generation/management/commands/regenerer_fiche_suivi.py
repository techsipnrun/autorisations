"""Régénération explicite d'une fiche de test DEV, sans écraser l'ancien Word."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from autorisations.models.models_generation import FicheSuivi
from document_generation.services.tracking.queue import enabled
from document_generation.services.tracking.worker import advisory_lock, run_batch


class Command(BaseCommand):
    help = 'Recrée une fiche Word DEV depuis le modèle ; ancien fichier conservé, saisies non reprises.'

    def add_arguments(self, parser):
        parser.add_argument('--dossier', type=int, required=True)
        parser.add_argument('--execute', action='store_true', help='Confirmer la création du nouveau Word.')

    def handle(self, *args, **options):
        if not enabled():
            raise CommandError('Réservé à la DEV avec FICHE_SUIVI_ENABLED=true.')
        try:
            row = FicheSuivi.objects.get(id_dossier__numero=options['dossier'])
        except FicheSuivi.DoesNotExist as exc:
            raise CommandError('Aucune fiche pour ce dossier.') from exc
        if not options['execute']:
            self.stdout.write('Simulation : nouveau Word depuis le modèle, sans reprise des saisies. '
                              'Ancien fichier conservé. Ajouter --execute pour confirmer.')
            return
        with advisory_lock(row.pk) as acquired:
            if not acquired:
                raise CommandError('Une opération est en cours ; réessayez plus tard.')
            with transaction.atomic():
                row = FicheSuivi.objects.select_for_update().select_related('id_dossier__id_etape_dossier').get(pk=row.pk)
                if (row.etat_cycle != 'actif' or row.id_document_signe_id
                        or row.id_dossier.id_etape_dossier.est_archivage):
                    raise CommandError('Seule une fiche Word active non archivée peut être régénérée.')
                if (row.operation_en_cours or row.operation_cycle
                        or (row.reserve_jusqua and row.reserve_jusqua > timezone.now())):
                    raise CommandError('Une opération est en cours ou doit être vérifiée.')
                row.id_generation = None
                row.controles = {}
                row.template_snapshot = {}
                row.empreinte_fichier = row.empreinte_sources = row.derniere_erreur = ''
                row.derniere_reussite = row.reserve_jusqua = row.reservation_token = None
                row.statut = 'en_attente'
                row.tentatives = 0
                row.revision_demandee += 1
                row.prochaine_tentative = timezone.now()
                row.save()
        run_batch(limit=1, numero=options['dossier'])
        row.refresh_from_db()
        if not row.id_generation_id or row.statut != 'synchronise':
            raise CommandError(row.derniere_erreur or 'Fiche en attente : relancer synchroniser_fiches_suivi pour la reprendre.')
        document = row.id_generation.id_document
        self.stdout.write(self.style.SUCCESS(document.emplacement + document.titre))
