"""Dossiers en attente pour lesquels un retour demande l'attention des instructeurs."""
from django.db.models import Exists, OuterRef, Subquery, Q
from autorisations.models.models_instruction import Dossier, DossierAction, DossierChamp, Message


def dossiers_complements_a_traiter(dossier_ids):
    if not dossier_ids:
        return set()
    derniere_demande = DossierAction.objects.filter(
        id_dossier_id=OuterRef('pk'), id_action__action='Demande de compléments'
    ).order_by('-date', '-pk').values('date')[:1]
    champs = DossierChamp.objects.filter(
        id_dossier_id=OuterRef('pk'), date_saisie__gt=OuterRef('derniere_demande_complements'),
    ).filter(date_saisie__gt=OuterRef('date_depot')).exclude(
        id_champ__id_champ_type__type__in=['header_section', 'explication'])
    modifications = DossierAction.objects.filter(
        id_dossier_id=OuterRef('pk'), id_action__action='Formulaire modifié',
        date__gt=OuterRef('derniere_demande_complements'))
    messages = Message.objects.filter(id_dossier_id=OuterRef('pk'), lu=False).exclude(
        email_emetteur__in=['contact@demarches-simplifiees.fr', 'contact@demarche.numerique.gouv.fr']
    ).exclude(email_emetteur__endswith='reunion-parcnational.fr')
    return set(Dossier.objects.filter(pk__in=dossier_ids,
        id_etape_dossier__etape='En attente de compléments').annotate(
            derniere_demande_complements=Subquery(derniere_demande),
        ).annotate(retour_champ=Exists(champs), retour_formulaire=Exists(modifications),
                   message_non_lu=Exists(messages)).filter(
            Q(retour_champ=True) | Q(retour_formulaire=True) | Q(message_non_lu=True)
        ).values_list('pk', flat=True))
