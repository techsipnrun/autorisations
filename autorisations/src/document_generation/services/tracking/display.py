"""Consultation de la fiche et lecture des signatures presentes dans le Word."""
import logging
import ntpath
from smbprotocol.exceptions import SMBException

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
        if dossier.id_etape_dossier.est_archivage and (fiche is None or not fiche.id_document_signe_id):
            from instruction.templatetags.group_tags import est_concerne_par_le_dossier
            return {'fiche_suivi_archive_sans_pdf': True,
                    'fiche_suivi_peut_deposer': bool(user and est_concerne_par_le_dossier(user, dossier))}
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
        from .signing import signature_context, picture_signature_roles
        from autorisations.models.models_generation import DocumentTag
        controls = fiche.template_snapshot.get('controles', [])
        labels = {code:(label,required) for code,label,required in DocumentTag.objects.filter(
            code__in=[entry['tag'] for entry in controls]).values_list('code', 'libelle', 'obligatoire')}
        preview_controls = [{'key': entry['partie'] + '#' + entry['id'], 'tag':entry['tag'], 'type':entry.get('type'),
                             'label': labels.get(entry['tag'],(None,None))[0] or entry['tag'],
                             'required':labels.get(entry['tag'],(None,None))[1] is True}
                            for entry in controls if entry.get('partie') and entry.get('id')]
        signatures = []
        if active_docx(fiche) and fiche.etat_cycle == 'actif':
            present_roles = set()
            try:
                from .storage import TrackingStorage
                present_roles = picture_signature_roles(TrackingStorage().read(document.emplacement.rstrip('/') + '/' + document.titre))
            except (OSError, ValueError, SMBException):
                logger.warning('Lecture des signatures Word indisponible dossier=%s', dossier.pk)
            signatures = signature_context(fiche, user, present_roles)
        return {'fiche_suivi_info': {'chemin': path, 'nom': document.titre, 'emplacement': document.emplacement.rstrip('/'),
                                   'icone': icon, 'peut_remplacer': can_replace_signed(fiche, user), 'signatures': signatures, 'controles_apercu': preview_controls,
                                   'actualisable': active_docx(fiche) and not fiche.id_dossier.id_etape_dossier.est_archivage}}
    except (DatabaseError, ValueError, DocumentOutputError, SMBException):
        logger.exception('Consultation fiche indisponible dossier=%s', dossier.pk)
        return {}
