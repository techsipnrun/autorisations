"""Comptage des avis à traiter sans requête par avis ni chargement de documents."""
from django.db.models import Case, CharField, Exists, F, OuterRef, Q, When
from autorisations.models.models_avis import Avis
from autorisations.models.models_instruction import Message


def avis_a_traiter(instructeur_id, expert_id, email_user, publication_cs=False):
    non_lus = Message.objects.filter(id_avis_id=OuterRef('pk'), lu=False)
    queryset = Avis.objects.annotate(
        _email_expert=Case(
            When(id_expert__est_interne=True, then=F('id_expert__id_instructeur__email')),
            default=F('id_expert__id_contact_externe__email'), output_field=CharField()),
    ).alias(
        _message_autre=Exists(non_lus.exclude(email_emetteur=email_user)),
        _message_expert=Exists(non_lus.filter(email_emetteur=OuterRef('_email_expert'))),
    )
    condition = Q(pk__in=[])
    if expert_id is not None:
        condition |= Q(id_expert_id=expert_id, statut='Envoyé') & (
            Q(reponse__isnull=True) | Q(_message_autre=True))
    if instructeur_id is not None:
        condition |= Q(id_instructeur_id=instructeur_id, statut='Envoyé', _message_expert=True)
    if instructeur_id is not None and publication_cs:
        condition |= Q(
            reponse__in=[Avis.Reponse.FAVORABLE, Avis.Reponse.FAVORABLE_SOUS_RESERVE],
            id_expert__est_interne=False,
        ) & (Q(id_expert__id_contact_externe__raison_sociale__iexact='Conseil Scientifique')
             | Q(id_expert__id_contact_externe__organisation__iexact='Conseil Scientifique')
        ) & ~Q(publie_au_raa=True)
    # Une seule ligne par avis : les messages sont testés via EXISTS, sans jointure multiplicative.
    return queryset.filter(condition)
