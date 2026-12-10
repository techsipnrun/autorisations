from django.core.management.base import BaseCommand
from autorisations.models.models_generation import FicheSuiviExportPdf
from document_generation.services.tracking.pdf_export import expire_jobs
from document_generation.services.tracking.queue import enabled


class Command(BaseCommand):
    help = 'Reprendre les exports PDF en attente et clore les traitements interrompus.'

    def handle(self, *args, **options):
        if not enabled():
            self.stdout.write('Fonctionnalité fiche de suivi désactivée.')
            return
        for pk in FicheSuiviExportPdf.objects.filter(statut='en_cours').values_list('id_fiche_id', flat=True).distinct():
            expire_jobs(pk)
        # Mode synchrone pour ordonnanceur : ne pas quitter avec des threads daemon actifs.
        from django.utils import timezone
        from document_generation.services.tracking.pdf_export import process
        for pk in list(FicheSuiviExportPdf.objects.filter(statut='en_attente').values_list('pk', flat=True)[:25]):
            if FicheSuiviExportPdf.objects.filter(pk=pk, statut='en_attente').update(statut='en_cours', date_debut=timezone.now()):
                process(pk)
                self.stdout.write(f'Export traité : {pk}')
