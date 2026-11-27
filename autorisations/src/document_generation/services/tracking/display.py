"""Consultation de la fiche depuis l'instruction, sans accès réseau au Word."""
import logging
import ntpath

from django.db import DatabaseError, transaction

from autorisations.models.models_generation import FicheSuivi
from document_generation.services.files.output import dev_nas_root, _relative, DocumentOutputError
from document_generation.services.tracking.queue import enabled

logger = logging.getLogger('document_generation.services.tracking_display')


def tracking_context(dossier, user=None):
    if not enabled():
        return {}
    try:
        with transaction.atomic():
            fiche = FicheSuivi.objects.select_related('id_generation__id_document', 'id_document_signe',
                'id_dossier__id_etape_dossier').filter(id_dossier=dossier).first()
        if fiche is None:
            return {}
        if fiche.id_document_signe_id and fiche.etat_cycle == 'signe':
            document = fiche.id_document_signe
            icon = 'instruction/img/logo_pdf.png'
        elif fiche.id_dossier.id_etape_dossier.est_archivage:
            return {}
        elif not fiche.id_generation_id:
            if fiche.etat_cycle == 'actif':
                return {'fiche_suivi_pending': True}
            return {}
        else:
            document = fiche.id_generation.id_document
            icon = 'instruction/img/logo_word.png'
        path = ntpath.join(dev_nas_root(), *_relative(document.emplacement), *_relative(document.titre))
        from document_generation.services.tracking.cycle import can_replace_signed
        from document_generation.services.tracking.visit import active_docx
        return {'fiche_suivi_info': {'chemin': path, 'nom': document.titre, 'emplacement': document.emplacement.rstrip('/'),
                                   'icone': icon, 'peut_remplacer': can_replace_signed(fiche, user),
                                   'actualisable': active_docx(fiche) and not fiche.id_dossier.id_etape_dossier.est_archivage}}
    except (DatabaseError, ValueError, DocumentOutputError):
        logger.exception('Consultation fiche indisponible dossier=%s', dossier.pk)
        return {}
