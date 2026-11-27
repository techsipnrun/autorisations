"""Essais reproductibles ; aucune requête BDD, aucun dossier métier cible."""
import json
import os
from pathlib import Path
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from document_generation.services import tracking_prototype as prototype
from document_generation.services.files.output import DocumentOutputError
from document_generation.services.templates.template_path import TemplatePathError
from document_generation.services.tracking.sdt import TrackingSdtError


class Command(BaseCommand):
    help = 'Prototype SDT et verrous SMB sur copies isolées du NAS DEV, sans BDD.'
    requires_system_checks = []
    requires_migrations_checks = False

    def add_arguments(self, parser):
        parser.add_argument('--action', choices=['prepare', 'check', 'inject', 'recover', 'scenarios'], default='scenarios')
        parser.add_argument('--run', help='UUID renvoyé par prepare ; aucun chemin arbitraire accepté.')
        parser.add_argument('--template', default='fiche_de_suivi_controles.docx')
        parser.add_argument('--date', default='2026-11-23', help='Date fictive ISO du contrôle réception.')
        parser.add_argument('--complements', choices=['oui', 'non'], default='oui')
        parser.add_argument('--cs', choices=['oui', 'non'], default='non')
        parser.add_argument('--simulate-interruption', choices=['partial', 'complete'], help='Arrêt brutal du processus, uniquement sur la copie dédiée.')

    def handle(self, *args, **options):
        if settings.ENVIRONMENT != 'dev':
            raise CommandError('Prototype réservé à la DEV.')
        if options['simulate_interruption'] and options['action'] != 'inject':
            raise CommandError('--simulate-interruption nécessite --action inject.')
        try:
            action = options['action']
            if action == 'prepare':
                result = prototype.prepare(options['template'])
            elif action == 'scenarios':
                result = self.scenarios(options)
            elif not options['run']:
                raise CommandError('--run est requis pour cette action.')
            elif action == 'check':
                result = prototype.check(options['run'])
            elif action == 'recover':
                result = prototype.recover(options['run'])
            else:
                values = prototype.example_values(options['date'], options['complements'] == 'oui', options['cs'] == 'oui')
                result = prototype.inject(options['run'], values, options['simulate_interruption'])
        except (DocumentOutputError, TemplatePathError, TrackingSdtError, OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))

    def scenarios(self, options):
        normal = prototype.prepare(options['template'])
        first = prototype.inject(normal['run_id'], prototype.example_values())
        second = prototype.inject(normal['run_id'], prototype.example_values())
        injected = {event['tag'] for event in first.get('events', []) if event['status'] == 'injected'}
        if first['status'] != 'applied' or second.get('document_written') or injected != set(prototype.example_values()):
            raise CommandError('Échec du contrôle d’idempotence.')
        result = {'normal': normal, 'injection': first, 'idempotent': True,
                  'lock': prototype.check(normal['run_id']), 'interruptions': []}
        if result['lock']['status'] != 'exclusive_lock_available':
            raise CommandError('Verrou indisponible pour le scénario isolé.')
        for phase in ('partial', 'complete'):
            run = prototype.prepare(options['template'])
            self.stdout.write(f"Simulation {phase} sur {run['path']}")
            process = subprocess.run([
                sys.executable, str(Path(settings.BASE_DIR) / 'manage.py'), 'prototype_fiche_suivi',
                '--action', 'inject', '--run', run['run_id'], '--simulate-interruption', phase,
            ], cwd=settings.BASE_DIR, env={**os.environ, 'DJANGO_ENV': 'dev'}, capture_output=True, timeout=45)
            if process.returncode != 73:
                raise CommandError(f'Arrêt simulé non confirmé ({phase}, code {process.returncode}).')
            recovered = prototype.recover(run['run_id'])
            expected = 'needs_review' if phase == 'partial' else 'applied'
            if recovered['status'] != expected:
                raise CommandError(f'Résultat de récupération inattendu : {recovered["status"]}.')
            result['interruptions'].append({**run, 'phase': phase, 'recovery': recovered})
        return result
