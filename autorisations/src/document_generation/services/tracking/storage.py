"""Écritures des fiches DEV : sauvegardes immuables et handle SMB exclusif."""
from contextlib import contextmanager
from hashlib import sha256
import ntpath
import stat
from pathlib import PurePosixPath
from uuid import uuid4
from base64 import b64encode, b64decode

import smbclient
from smbprotocol.open import CreateOptions

from document_generation.services.files.output import dev_nas_root, _relative, _assert_directory, _missing, _collision


class TrackingReviewError(ValueError):
    """État ambigu : aucune écriture automatique de récupération autorisée."""


class TrackingBusyError(TrackingReviewError):
    """Synchronisation en cours : le client peut réessayer sans perdre sa saisie."""


def digest(data):
    return sha256(data).hexdigest()


def packed(data):
    return b64encode(data).decode('ascii')


def journal_bytes(storage, intent, kind):
    key = kind + '_base64'
    if key in intent:
        return b64decode(intent[key], validate=True)
    return storage.read(intent[kind])  # Compatibilité avec les anciens journaux NAS.


def recovery_decision(data, intent):
    fingerprint = digest(data)
    if fingerprint == intent['after_sha256']:
        return 'applied'
    if fingerprint == intent['before_sha256']:
        return 'not_applied'
    raise TrackingReviewError('Le fichier diffère des deux versions journalisées ; vérification nécessaire.')


class TrackingStorage:
    def __init__(self):
        self.root = dev_nas_root()

    def path(self, relative):
        parts = _relative(relative)
        path = ntpath.join(self.root, *parts)
        if ntpath.commonpath([self.root, path]).rstrip('\\').casefold() != self.root.rstrip('\\').casefold():
            raise TrackingReviewError('Chemin de fiche hors de la racine DEV.')
        parent = self.root
        _assert_directory(parent)
        for part in parts[:-1]:
            parent = ntpath.join(parent, part)
            _assert_directory(parent)
        return path

    def ensure(self, relative):
        parent = self.root
        _assert_directory(parent)
        for part in _relative(relative):
            parent = ntpath.join(parent, part)
            try:
                _assert_directory(parent)
            except OSError as exc:
                if not _missing(exc):
                    raise
                try:
                    smbclient.mkdir(parent)
                except OSError as collision:
                    if not _collision(collision):
                        raise
                _assert_directory(parent)

    def create(self, relative, data):
        with smbclient.open_file(self.path(relative), mode='x+b', share_access=None) as target:
            if target.write(data) != len(data):
                raise OSError('Écriture de sauvegarde incomplète.')
            target.flush()
            target.seek(0)
            if target.read() != data:
                raise OSError('Sauvegarde non vérifiée.')

    def read(self, relative):
        with smbclient.open_file(self.path(relative), mode='rb', share_access='rwd',
                                 create_options=CreateOptions.FILE_OPEN_REPARSE_POINT) as source:
            return source.read()

    def checkpoint(self, work, fiche_id, before, after):
        return {'backup_base64': packed(before), 'prepared_base64': packed(after),
                'before_sha256': digest(before), 'after_sha256': digest(after)}

    @contextmanager
    def exclusive(self, relative):
        path = self.path(relative)
        info = smbclient.lstat(path)
        if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise TrackingReviewError('La fiche doit être un fichier ordinaire, sans lien réseau.')
        with smbclient.open_file(path, mode='r+b', share_access=None, buffering=0,
                                 create_options=CreateOptions.FILE_OPEN_REPARSE_POINT) as held:
            yield held

    def publish(self, intent):
        """Première création seulement : rename sans remplacement, jamais _2 ni replace."""
        prepared = journal_bytes(self, intent, 'prepared')
        if digest(prepared) != intent['after_sha256']:
            raise TrackingReviewError('La préparation de création a été altérée.')
        try:
            existing = self.read(intent['target'])
        except OSError as exc:
            if not _missing(exc):
                raise
        else:
            if digest(existing) != intent['after_sha256']:
                raise TrackingReviewError('Un fichier différent existe déjà à la destination de la fiche.')
            return
        # Copie supplémentaire publiée, afin de conserver prepared.docx comme preuve.
        extension = PurePosixPath(intent['target']).suffix
        publishing = intent['target'].rsplit('/', 1)[0] + f'/.agida_publish_{uuid4().hex}{extension}'
        self.create(publishing, prepared)
        try:
            smbclient.rename(self.path(publishing), self.path(intent['target']))
        except OSError as exc:
            if _collision(exc):
                raise TrackingReviewError('La destination a été occupée pendant la création ; aucun écrasement.') from exc
            raise
        finally:
            try:
                smbclient.remove(self.path(publishing))
            except OSError as exc:
                if not _missing(exc):
                    raise TrackingReviewError('Publication à vérifier : le fichier temporaire n’a pas pu être retiré.') from exc


def write_verified(held, data):
    held.seek(0)
    if held.write(data) != len(data):
        raise OSError('Écriture partielle de la fiche ; journal conservé.')
    held.truncate(len(data))
    held.flush()
    held.seek(0)
    if held.read() != data:
        raise OSError('Vérification de la fiche échouée ; journal conservé.')
