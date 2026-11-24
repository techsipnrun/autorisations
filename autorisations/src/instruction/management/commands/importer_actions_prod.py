"""Copie additive des historiques prod vers les dossiers déjà présents en dev."""
from collections import Counter
from contextlib import nullcontext

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from autorisations.models.models_instruction import Action, Dossier, DossierAction
from autorisations.models.models_utilisateurs import Instructeur


def index_unique(rows, key, label):
    result = {}
    for row in rows:
        value = key(row)
        if value in result:
            raise CommandError(f'Correspondance ambiguë : {label} « {value} ».')
        result[value] = row['id']
    return result


def planifier(rows, dossiers, actions, instructeurs, existing):
    """Comparer les occurrences : préserver aussi les répétitions réelles de prod."""
    available = Counter(existing)
    imports, errors, duplicates = [], set(), 0
    for row in rows:
        numero, action, email = row['id_dossier__numero'], row['id_action__action'], row['id_instructeur__email']
        email = (email or '').strip().casefold()
        if action not in actions:
            errors.add(f'Type d’action absent en dev : « {action} ».')
        if email not in instructeurs:
            errors.add(f'Instructeur absent en dev : « {email} ».')
        if row['date'] is None:
            errors.add(f'Action prod {row["id"]} sans date (dossier {numero}).')
        if action not in actions or email not in instructeurs or row['date'] is None:
            continue
        key = (dossiers[numero], row['date'], actions[action], instructeurs[email], row['description'])
        if available[key]:
            available[key] -= 1
            duplicates += 1
        else:
            imports.append(DossierAction(id_dossier_id=key[0], date=key[1], id_action_id=key[2],
                                         id_instructeur_id=key[3], description=key[4]))
    return imports, duplicates, sorted(errors)


class Command(BaseCommand):
    help = 'Importe les DossierAction de production manquants en dev. Simulation par défaut.'

    def add_arguments(self, parser):
        parser.add_argument('--execute', action='store_true', help='Appliquer les ajouts uniquement en dev.')
        parser.add_argument('--dossiers', nargs='+', type=int, help='Limiter à ces numéros de dossiers DN.')
        parser.add_argument('--details', action='store_true', help='Afficher les ajouts par numéro de dossier.')

    def verifier_bases(self):
        if settings.ENVIRONMENT != 'dev':
            raise CommandError('Cette commande est réservée à l’environnement dev.')
        if 'prod_readonly' not in settings.DATABASES:
            raise CommandError('Connexion prod_readonly absente : vérifiez les paramètres BDD de .env.prod.')
        dev, prod = (settings.DATABASES[name] for name in ('default', 'prod_readonly'))
        identity = lambda config: tuple(str(config.get(key, '')) for key in ('HOST', 'PORT', 'NAME'))
        if identity(dev) == identity(prod):
            raise CommandError('La source et la cible désignent la même base. Import refusé.')
        with connections['prod_readonly'].cursor() as cursor:
            cursor.execute('SHOW transaction_read_only')
            if cursor.fetchone()[0] != 'on':
                raise CommandError('La connexion de production doit être en lecture seule.')
        try:
            with connections['default'].cursor() as cursor:
                cursor.execute('SELECT environnement FROM maintenance.environnement_agida WHERE id = true')
                row = cursor.fetchone()
        except Exception as exc:
            raise CommandError('Marqueur dev absent ou inaccessible : voir docs/sql/2026-09-15_garde_fou_bdd_dev.sql.') from exc
        if not row or row[0] != 'dev':
            raise CommandError('La base cible doit être explicitement marquée « dev ».')

    def handle(self, *args, **options):
        self.verifier_bases()
        execute = options['execute']
        # Le verrou empêche deux imports (ou une écriture applicative) d’ajouter
        # la même occurrence entre la comparaison et l’insertion.
        with transaction.atomic(using='default') if execute else nullcontext():
            if execute:
                with connections['default'].cursor() as cursor:
                    cursor.execute('LOCK TABLE instruction.dossier_actions IN SHARE ROW EXCLUSIVE MODE')
            query = Dossier.objects.using('default').exclude(numero__isnull=True)
            if options.get('dossiers'):
                query = query.filter(numero__in=options['dossiers'])
            dossiers = index_unique(query.values('id', 'numero'), lambda row: row['numero'], 'numéro de dossier dev')
            prod_dossiers, rows = [], []
            numeros = sorted(dossiers)
            with transaction.atomic(using='prod_readonly'):
                with connections['prod_readonly'].cursor() as cursor:
                    cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                for start in range(0, len(numeros), 1000):
                    batch = numeros[start:start + 1000]
                    prod_dossiers.extend(Dossier.objects.using('prod_readonly').filter(numero__in=batch).values('id', 'numero'))
                    rows.extend(DossierAction.objects.using('prod_readonly').filter(id_dossier__numero__in=batch).order_by('pk').values(
                        'id', 'id_dossier__numero', 'date', 'id_action__action', 'id_instructeur__email', 'description'))
            shared = index_unique(prod_dossiers, lambda row: row['numero'], 'numéro de dossier prod')
            action_names = {row['id_action__action'] for row in rows}
            actions = index_unique(Action.objects.using('default').filter(action__in=action_names).values('id', 'action'),
                                   lambda row: row['action'], 'type d’action dev')
            emails = {(row['id_instructeur__email'] or '').strip().casefold() for row in rows}
            instructeurs = index_unique([row for row in Instructeur.objects.using('default').values('id', 'email')
                                        if row['email'].strip().casefold() in emails],
                                       lambda row: row['email'].strip().casefold(), 'e-mail instructeur dev')
            existing = DossierAction.objects.using('default').filter(id_dossier_id__in=[dossiers[n] for n in shared]).values_list(
                'id_dossier_id', 'date', 'id_action_id', 'id_instructeur_id', 'description')
            imports, duplicates, errors = planifier(rows, dossiers, actions, instructeurs, existing)
            self.stdout.write(f'Dossiers dev examinés : {len(dossiers)} ; communs à prod : {len(shared)} ; absents de prod : {len(dossiers)-len(shared)}.')
            self.stdout.write(f'Actions prod : {len(rows)} ; déjà présentes : {duplicates} ; à ajouter : {len(imports)}.')
            if errors:
                self.stdout.write(f'Actions sans correspondance valide : {len(rows)-duplicates-len(imports)}. L’import complet est bloqué.')
            if options['details']:
                by_id = {pk: numero for numero, pk in dossiers.items()}
                for pk, count in sorted(Counter(row.id_dossier_id for row in imports).items()):
                    self.stdout.write(f'Dossier {by_id[pk]} : +{count} action(s).')
            if errors:
                for error in errors:
                    self.stderr.write(error)
                raise CommandError('Correspondances manquantes ou invalides. Aucun ajout effectué.')
            if execute:
                DossierAction.objects.using('default').bulk_create(imports, batch_size=500)
        self.stdout.write(self.style.SUCCESS(f'{len(imports)} action(s) ajoutée(s) en dev.') if execute else
                          'Simulation uniquement : aucune écriture. Relancez avec --execute pour appliquer.')
