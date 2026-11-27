import json
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from autorisations.models.models_generation import FicheSuivi
from document_generation.services.tracking.queue import enabled, request_sync
from document_generation.services.tracking.worker import run_batch


class Command(BaseCommand):
    help = 'Traite les fiches DEV en attente ; simulation par défaut, --execute pour écrire.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--execute', action='store_true')
        parser.add_argument('--dossier', type=int, help='Limiter strictement à ce numéro de dossier.')
        parser.add_argument('--limit', type=int, default=25)
        parser.add_argument('--rattrapage', action='store_true', help='Comparer les sources BDD, sans ouvrir les Word.')
        parser.add_argument('--demander', action='store_true', help='Mettre le dossier ciblé en attente.')
        parser.add_argument('--reprendre', action='store_true', help='Reprogrammer une fiche à vérifier sans effacer son journal.')

    def handle(self, *args, **options):
        if not enabled():
            raise CommandError('Réservé à la DEV avec FICHE_SUIVI_ENABLED=true après application des scripts SQL.')
        if not 1 <= options['limit'] <= 100:
            raise CommandError('--limit doit être compris entre 1 et 100.')
        if (options['demander'] or options['reprendre']) and options['dossier'] is None:
            raise CommandError('--demander et --reprendre nécessitent --dossier.')
        if options['rattrapage'] and (options['demander'] or options['reprendre']):
            raise CommandError('Le rattrapage ne se combine pas avec une demande ou une reprise ciblée.')
        try:
            if options['rattrapage']:
                from document_generation.services.tracking.reconciliation import reconcile
                result = reconcile(execute=options['execute'], numero=options['dossier'])
            else:
                rows = FicheSuivi.objects.all()
                if options['dossier'] is not None:
                    rows = rows.filter(id_dossier__numero=options['dossier'])
                if not options['execute']:
                    result = {'simulation': True, 'fiches': list(rows.values('id', 'statut', 'prochaine_tentative')[:options['limit']])}
                else:
                    if options['reprendre']:
                        with transaction.atomic():
                            row = rows.select_for_update().get()
                            if row.reserve_jusqua and row.reserve_jusqua > timezone.now():
                                raise CommandError('Un traitement possède encore une réservation active.')
                            row.statut = FicheSuivi.Statut.EN_ATTENTE
                            row.reserve_jusqua = row.reservation_token = None
                            row.prochaine_tentative = timezone.now()
                            row.save(update_fields=['statut', 'reserve_jusqua', 'reservation_token', 'prochaine_tentative', 'date_modification'])
                    if options['demander']:
                        from autorisations.models.models_instruction import Dossier
                        dossier = Dossier.objects.get(numero=options['dossier'])
                        request_sync(dossier.pk)
                    result = run_batch(limit=options['limit'], numero=options['dossier'])
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2, default=str))
