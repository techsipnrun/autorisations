"""Contexte de requete commun aux avertissements et erreurs du back-office."""
from contextvars import ContextVar
import logging

current_request = ContextVar('backoffice_request', default=None)


def rubrique(request):
    path = request.path
    sections = (
        ('/utilisateurs', 'Utilisateurs > Signatures'),
        ('/documents/templates', 'Documents > Templates'),
        ('/documents/balises', 'Documents > Balises'),
        ('/documents/tags', 'Documents > Tags'),
        ('/cartographie/carte', 'Carto > Personnaliser les cartes'),
        ('/cartographie', 'Carto > Catalogue'),
        ('/types-actes', 'Circuit > Types d’actes'),
        ('/actions', 'Circuit > Les actions possibles'),
        ('/avis/thematiques', 'Avis > Thématiques'),
        ('/avis', 'Avis > Formulaires d’avis'),
        ('/demarche', 'Démarches'),
        ('/services-status', 'Services externes'),
    )
    return next((label for prefix, label in sections if path.startswith('/back-office' + prefix)), 'Back Office')


class BackOfficeContextFilter(logging.Filter):
    def filter(self, record):
        if record.levelno < logging.WARNING:
            return False
        request = current_request.get()
        if request is None and not record.name.startswith('backoffice.'):
            return False
        record.bo_section = rubrique(request) if request else 'Back Office'
        record.bo_user, record.bo_user_id = 'anonyme', '-'
        try:
            user = getattr(request, 'user', None)
            if user and user.is_authenticated:
                record.bo_user, record.bo_user_id = user.get_username(), user.pk
        except Exception:
            # Une panne d'authentification/BDD ne doit pas empecher sa journalisation.
            record.bo_user = 'indisponible'
        record.bo_method = request.method if request else '-'
        record.bo_path = request.path if request else '-'
        if request is not None:
            request._backoffice_error_logged = True
            request._backoffice_logged_level = max(record.levelno, getattr(request, '_backoffice_logged_level', 0))
        return True
