"""Banc d'essai NAS DEV. Ne peut écrire que dans ses répertoires UUID dédiés."""
from datetime import date
from contextlib import closing
from hashlib import sha256
import json
import ntpath
import os
import re
from types import SimpleNamespace
from uuid import uuid4

from django.conf import settings
import smbclient

from document_generation.services.files.output import dev_nas_root, _assert_directory, _missing, DocumentOutputError
from document_generation.services.templates.template_path import read_template_bytes
from document_generation.services.tracking.sdt import plan_update, read_package, TrackingSdtError

PREFIX = 'prototype_fiche_suivi_'
FILENAME = 'Fiche_suivi_test_Word.docx'
MARKER = 'agida_tracking_prototype_v1'


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    with smbclient.open_file(path, mode='rb', share_access='rwd') as stream:
        return stream.read()


def create(path, data):
    with smbclient.open_file(path, mode='xb', share_access=None) as stream:
        if stream.write(data) != len(data):
            raise OSError('Écriture du fichier de test incomplète.')
        stream.flush()
    if read(path) != data:
        raise OSError('Vérification du fichier de test échouée.')


def create_json(path, data):
    create(path, json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'))


def read_json(path):
    return json.loads(read(path))


def base():
    if settings.ENVIRONMENT != 'dev':
        raise DocumentOutputError('Le prototype est strictement réservé à la DEV.')
    path = ntpath.join(dev_nas_root(), 'Templates')
    _assert_directory(path)
    return path


def run_folder(run_id):
    if not re.fullmatch('[a-f0-9]{32}', run_id or ''):
        raise DocumentOutputError('Identifiant de prototype invalide (UUID hexadécimal attendu).')
    folder = ntpath.join(base(), PREFIX + run_id)
    _assert_directory(folder)
    marker = read_json(ntpath.join(folder, 'prototype.json'))
    if marker.get('kind') != MARKER or marker.get('run_id') != run_id:
        raise DocumentOutputError('Ce répertoire ne correspond pas à un prototype reconnu.')
    return folder


def prepare(template='fiche_de_suivi_controles.docx'):
    parent = base()
    source = read_template_bytes(SimpleNamespace(chemin_relatif=template))
    archive, _ = read_package(source)
    archive.close()
    run_id = uuid4().hex
    folder = ntpath.join(parent, PREFIX + run_id)
    smbclient.mkdir(folder)
    create_json(ntpath.join(folder, 'prototype.json'), {
        'kind': MARKER, 'run_id': run_id, 'template': template,
        'template_sha256': digest(source),
    })
    create(ntpath.join(folder, 'source.docx'), source)
    create(ntpath.join(folder, FILENAME), source)
    create_json(ntpath.join(folder, 'initial_state.json'), {})
    return {'run_id': run_id, 'path': ntpath.join(folder, FILENAME)}


def operations(folder):
    with closing(smbclient.scandir(folder)) as entries:
        names = sorted(entry.name for entry in entries if re.fullmatch(r'op_\d{8}', entry.name))
    return [ntpath.join(folder, name) for name in names]


def result_or_none(operation):
    try:
        return read_json(ntpath.join(operation, 'result.json'))
    except OSError as exc:
        if _missing(exc):
            return None
        raise


def current_state(folder):
    state = read_json(ntpath.join(folder, 'initial_state.json'))
    for operation in operations(folder):
        result = result_or_none(operation)
        if result is None:
            raise DocumentOutputError('Opération inachevée : exécuter la récupération avant une nouvelle injection.')
        if result.get('status') not in ('applied', 'not_applied'):
            raise DocumentOutputError('Résultat de journal inconnu ; intervention requise.')
        intent = read_json(ntpath.join(operation, 'intent.json'))
        state = intent['fields_after'] if result['status'] == 'applied' else intent['fields_before']
    return state


def check(run_id):
    folder = run_folder(run_id)
    path = ntpath.join(folder, FILENAME)
    try:
        with smbclient.open_file(path, mode='r+b', share_access=None) as held:
            content = held.read()
            try:
                with smbclient.open_file(path, mode='r+b', share_access='rwd'):
                    raise DocumentOutputError('Le NAS autorise un accès concurrent : prototype non validé.')
            except OSError as exc:
                if getattr(exc, 'ntstatus', None) != 0xC0000043:
                    raise
            archive, _ = read_package(content)
            archive.close()
            return {'status': 'exclusive_lock_available', 'sha256': digest(content), 'concurrent_write': 'blocked'}
    except OSError as exc:
        if getattr(exc, 'ntstatus', None) == 0xC0000043:
            return {'status': 'deferred_locked', 'written': False}
        raise


def example_values(day='2026-11-23', complements=True, cs=False):
    return {'dossier.date_reception': date.fromisoformat(day),
            'dossier.demande_complements': complements, 'dossier.avis_cs': cs}


def inject(run_id, values, interruption=None):
    folder = run_folder(run_id)
    path = ntpath.join(folder, FILENAME)
    try:
        # Ne jamais ouvrir en wb : r+b + share_access=None exige un accès exclusif
        # avant la moindre modification et conserve le même handle jusqu'à la vérification.
        with smbclient.open_file(path, mode='r+b', share_access=None, buffering=0) as held:
            state = current_state(folder)
            before = held.read()
            plan = plan_update(before, values, state)
            operation = ntpath.join(folder, f'op_{len(operations(folder)) + 1:08d}')
            smbclient.mkdir(operation)
            create(ntpath.join(operation, 'backup.docx'), before)
            create(ntpath.join(operation, 'prepared.docx'), plan.data)
            create_json(ntpath.join(operation, 'intent.json'), {
                'before_sha256': digest(before), 'after_sha256': digest(plan.data),
                'fields_before': state, 'fields_after': plan.fields, 'events': plan.events,
            })
            if before != plan.data:
                held.seek(0)
                if interruption == 'partial':
                    held.truncate(0)
                    held.write(plan.data[:min(4096, max(1, len(plan.data) // 2))])
                    held.flush()
                    os._exit(73)  # Sous-processus de test, volontairement sans fermeture propre.
                if held.write(plan.data) != len(plan.data):
                    raise OSError('Écriture partielle : récupération requise.')
                held.truncate(len(plan.data))
                held.flush()
                held.seek(0)
                if held.read() != plan.data:
                    raise OSError('Vérification échouée : récupération requise.')
                if interruption == 'complete':
                    os._exit(73)
            create_json(ntpath.join(operation, 'result.json'), {'status': 'applied'})
            return {'status': 'applied', 'document_written': before != plan.data,
                    'operation': operation, 'events': plan.events}
    except OSError as exc:
        if getattr(exc, 'ntstatus', None) == 0xC0000043:
            return {'status': 'deferred_locked', 'written': False}
        raise


def recovery_decision(content, intent):
    actual = digest(content)
    if actual == intent['after_sha256']:
        return 'applied'
    if actual == intent['before_sha256']:
        return 'not_applied'
    # Un DOCX illisible peut aussi provenir d'une écriture utilisateur : ne pas restaurer.
    return 'needs_review'


def recover(run_id):
    folder = run_folder(run_id)
    try:
        with smbclient.open_file(ntpath.join(folder, FILENAME), mode='r+b', share_access=None) as held:
            pending = [operation for operation in operations(folder) if result_or_none(operation) is None]
            if not pending:
                return {'status': 'nothing_to_recover'}
            if len(pending) != 1:
                return {'status': 'needs_review', 'reason': 'Plusieurs opérations inachevées.'}
            operation = pending[0]
            try:
                intent = read_json(ntpath.join(operation, 'intent.json'))
            except OSError as exc:
                if _missing(exc):
                    return {'status': 'needs_review', 'reason': 'Intention absente ; aucune écriture de récupération.'}
                raise
            backup = read(ntpath.join(operation, 'backup.docx'))
            prepared = read(ntpath.join(operation, 'prepared.docx'))
            if digest(backup) != intent['before_sha256'] or digest(prepared) != intent['after_sha256']:
                return {'status': 'needs_review', 'reason': 'Sauvegarde ou préparation altérée.'}
            status = recovery_decision(held.read(), intent)
            if status != 'needs_review':
                create_json(ntpath.join(operation, 'result.json'), {'status': status, 'recovered': True})
            return {'status': status, 'document_written': False, 'operation': operation}
    except OSError as exc:
        if getattr(exc, 'ntstatus', None) == 0xC0000043:
            return {'status': 'deferred_locked', 'written': False}
        raise
