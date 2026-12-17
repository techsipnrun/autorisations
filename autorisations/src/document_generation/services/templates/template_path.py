"""Source Word du NAS : résolution centralisée et lecture seule."""

import ntpath
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from dotenv import dotenv_values
import smbclient
from smbprotocol.exceptions import SMBException

from autorisations.models.models_generation import valider_chemin_template


class TemplatePathError(Exception):
    pass


def get_template_absolute_path(document_template):
    try:
        valider_chemin_template(document_template.chemin_relatif)
    except ValidationError as exc:
        raise TemplatePathError("Le chemin du modèle Word est invalide.") from exc
    from document_generation.services.files.output import active_nas_root, DocumentOutputError
    try:
        nas_root = active_nas_root()
    except DocumentOutputError as exc:
        raise TemplatePathError(str(exc)) from exc
    nas_root = "\\\\" + "\\".join(part for part in nas_root.strip().split("\\") if part)
    base = ntpath.normpath(ntpath.join(nas_root, "Templates"))
    path = ntpath.normpath(ntpath.join(base, *document_template.chemin_relatif.split("/")))
    if ntpath.commonpath([base, path]).casefold() != base.casefold():
        raise TemplatePathError("Le modèle doit rester dans le dossier Templates/.")
    try:
        if not smbclient.path.isfile(path):
            raise TemplatePathError("Template introuvable : vérifiez son chemin dans Templates/.")
    except (OSError, SMBException, ValueError) as exc:
        raise TemplatePathError("Impossible de lire le template sur le NAS (chemin ou droits à vérifier).") from exc
    return path


def read_template_bytes(document_template):
    path = get_template_absolute_path(document_template)
    try:
        with smbclient.open_file(path, mode="rb", share_access="rwd") as source:
            return source.read()
    except (OSError, SMBException, ValueError) as exc:
        raise TemplatePathError("Impossible de lire le template sur le NAS (chemin ou droits à vérifier).") from exc
