"""Rattrapage BDD uniquement : aucun accès au stockage SMB."""
from autorisations.models.models_generation import FicheSuivi
from autorisations.models.models_instruction import Dossier
from document_generation.services.tracking.configuration import choose_template, resolve_values
from document_generation.services.tracking.queue import enabled, request_sync
from document_generation.services.tracking.worker import sources_digest


def reconcile(*, execute=False, numero=None):
    if not enabled():
        raise RuntimeError('Fiches de suivi désactivées ou environnement non DEV.')
    summary = {'changements': 0, 'sans_fiche': 0, 'mis_en_attente': 0, 'erreurs': []}
    rows = FicheSuivi.objects.filter(statut=FicheSuivi.Statut.SYNCHRONISE, etat_cycle='actif',
        id_dossier__id_etape_dossier__est_archivage=False).select_related('id_dossier')
    missing = Dossier.objects.filter(fiche_suivi__isnull=True)
    if numero is not None:
        rows = rows.filter(id_dossier__numero=numero)
        missing = missing.filter(numero=numero)
    for row in rows.iterator(chunk_size=100):
        try:
            values, errors = resolve_values(row.id_dossier, row.template_snapshot['sources'])
            if sources_digest(values, errors) == row.empreinte_sources:
                continue
            summary['changements'] += 1
            if execute and request_sync(row.id_dossier_id, existing_only=True):
                summary['mis_en_attente'] += 1
        except Exception as exc:
            summary['erreurs'].append({'dossier': row.id_dossier.numero, 'erreur': str(exc)})
    for dossier in missing.iterator(chunk_size=100):
        try:
            if choose_template(dossier) is None:
                continue
            summary['sans_fiche'] += 1
            if execute and request_sync(dossier.pk):
                summary['mis_en_attente'] += 1
        except Exception as exc:
            summary['erreurs'].append({'dossier': dossier.numero, 'erreur': str(exc)})
    return summary
