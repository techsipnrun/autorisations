"""Sources configurables contrôlées : propriétés autorisées ou champ identifié."""

from datetime import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable
from django.core.exceptions import ValidationError
from django.utils.dateparse import parse_date
from autorisations.models.models_generation import Balise
from autorisations.models.models_instruction import DossierChamp
from document_generation.services.sources.providers import KNOWN_PROVIDERS, dossier_numero, dossier_nom, beneficiaire_prenom_nom, beneficiaire_raison_sociale
from document_generation.services.sources.providers import (annee_provider, date_instruction, derniere_demande_complements,
                        date_affichee, intermediaire_prenom_nom, intermediaire_raison_sociale)
from document_generation.services.sources.providers import dossier_demande_complements, mois_provider
from document_generation.services.sources.providers import dossier_equipe
from document_generation.services.sources.providers import dossier_service_raccourci, dossier_service_email
from document_generation.services.sources.providers import date_reponse_cs
from document_generation.services.sources.providers import dossier_emplacement, noms_instructeurs, derniere_validation, dernier_envoi_cs, reponse_cs
from document_generation.services.sources.providers import beneficiaire_identite, dossier_nom_parlant, demarche_delai_instruction, dossier_format_decision, demarche_nom_raccourci, dossier_date_limite_instruction
from document_generation.services.sources.providers import dernier_envoi_cesc, reponse_cesc
from document_generation.services.sources.providers import dossier_valide_avant_signature
from document_generation.services.sources.providers import date_preinstruction
from document_generation.services.sources.providers import date_reception_derniers_complements

@dataclass(frozen=True)
class AgidaProperty:
    label: str
    description: str
    category: str
    resolve: Callable
    tag_compatible: bool = True


# Une seule définition par information : identité, aide, catégorie et résolution.
AGIDA_PROPERTIES = {
    'annee.n_plus_0': AgidaProperty(
        'Année en cours',
        'Année courante dans le fuseau horaire de l’application, augmentée de 0 an(s).',
        'Année', annee_provider(0),
    ),
    'annee.n_plus_1': AgidaProperty(
        'Année N+1',
        'Année courante dans le fuseau horaire de l’application, augmentée de 1 an(s).',
        'Année', annee_provider(1),
    ),
    'annee.n_plus_2': AgidaProperty(
        'Année N+2',
        'Année courante dans le fuseau horaire de l’application, augmentée de 2 an(s).',
        'Année', annee_provider(2),
    ),
    'annee.n_plus_3': AgidaProperty(
        'Année N+3',
        'Année courante dans le fuseau horaire de l’application, augmentée de 3 an(s).',
        'Année', annee_provider(3),
    ),
    'annee.n_plus_4': AgidaProperty(
        'Année N+4',
        'Année courante dans le fuseau horaire de l’application, augmentée de 4 an(s).',
        'Année', annee_provider(4),
    ),
    'annee.n_plus_5': AgidaProperty(
        'Année N+5',
        'Année courante dans le fuseau horaire de l’application, augmentée de 5 an(s).',
        'Année', annee_provider(5),
    ),
    'mois.n_plus_0': AgidaProperty(
        'Mois en cours', 'Nom du mois courant en français et en minuscules, dans le fuseau de l’application. Exemple : décembre.',
        'Mois', mois_provider(0),
    ),
    'mois.n_plus_1': AgidaProperty(
        'Mois N+1', 'Nom du mois suivant en français et en minuscules. Après décembre : janvier.',
        'Mois', mois_provider(1),
    ),
    'mois.n_plus_2': AgidaProperty(
        'Mois N+2', 'Nom du mois courant augmenté de deux mois, en français et en minuscules.',
        'Mois', mois_provider(2),
    ),
    'date.reponse_cs': AgidaProperty(
        'Date de la réponse du CS',
        'Date de réponse du même dernier avis CS ou BCS que celui retenu pour « Réponse du CS ». Vide si cet avis n’a pas de date de réponse ; aucun repli sur la date d’envoi. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(date_reponse_cs(s)),
    ),
    'date.reception_derniers_complements': AgidaProperty(
        'Date de réception des derniers compléments',
        'Date de saisie la plus récente des champs du formulaire, postérieure au dépôt et à une demande de compléments. Vide sans demande de compléments ou sans champ modifié après celle-ci. Une nouvelle demande sans réponse conserve la dernière date connue. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(date_reception_derniers_complements(s)),
    ),
    'date.premier_passage_preinstruction': AgidaProperty(
        'Date du passage en pré-instruction',
        'Date du premier passage en pré-instruction enregistré dans l’historique du dossier. Vide si aucun passage daté n’est enregistré. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(date_preinstruction(s)),
    ),
    'date.premier_passage_instruction': AgidaProperty(
        'Date du premier passage en instruction',
        'Premier passage ou repassage en instruction enregistré dans l’historique. À défaut, date de début d’instruction du dossier. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(date_instruction(s)),
    ),
    'date.dernier_passage_instruction': AgidaProperty(
        'Date du dernier passage en instruction',
        'Dernier passage ou repassage en instruction enregistré dans l’historique. À défaut, date de début d’instruction du dossier. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(date_instruction(s, dernier=True)),
    ),
    'date.instruction_apres_complements': AgidaProperty(
        'Date du dernier passage en instruction après une demande de compléments',
        'Dernier passage ou repassage en instruction postérieur à la dernière demande de compléments enregistrée. Vide si aucun passage ne suit cette demande. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(date_instruction(s, dernier=True, apres_complements=True)),
    ),
    'date.reception_dossier': AgidaProperty(
        'Date de réception du dossier',
        'Date de dépôt enregistrée sur le dossier dans AGIDA, au format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(s.dossier.date_depot),
    ),
    'date.derniere_demande_complements': AgidaProperty(
        'Date de la dernière demande de compléments',
        'Date de la dernière action Demande de compléments dans l’historique. Vide si aucune demande n’est enregistrée. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(derniere_demande_complements(s)),
    ),
    'dossier.numero': AgidaProperty(
        'Numéro du dossier',
        'Numéro du dossier concerné.',
        'Dossier', dossier_numero,
    ),
    'dossier.nom': AgidaProperty(
        'Nom du dossier',
        'Nom du dossier enregistré dans AGIDA.',
        'Dossier', dossier_nom,
    ),
    'dossier.date_limite_instruction': AgidaProperty(
        'Date limite d’instruction',
        'Premier passage en pré-instruction + délai en jours calendaires de la démarche + durée cumulée des attentes de compléments. Chaque pause commence à la demande et finit au passage/repassage en instruction ; une pause en cours est comptée jusqu’à aujourd’hui. Vide sans passage en pré-instruction ou sans délai. Type Date ; format Word dd/MM/yy (JJ/MM/AA).',
        'Dossier', dossier_date_limite_instruction,
    ),
    'dossier.format_decision': AgidaProperty(
        'Format de la décision',
        'Format de décision de la démarche rattachée au dossier : Autorisation, Avis simple ou Avis conforme. Vide si non renseigné. À utiliser avec le type Texte.',
        'Dossier', dossier_format_decision,
    ),
    'dossier.nom_parlant': AgidaProperty(
        'Nom dossier parlant',
        'Valeur du champ « Nom dossier plus parlant » du dossier. Vide si ce champ n’est pas renseigné, sans repli sur le nom habituel ou le nom généré.',
        'Dossier', dossier_nom_parlant,
    ),
    'dossier.service_raccourci': AgidaProperty(
        'Raccourci du nom du service instructeur',
        'Raccourci du nom de l’équipe rattachée au groupe instructeur du dossier (ex. SAADD : AD, SPPN : PN). Vide sans groupe, sans équipe ou sans raccourci renseigné.',
        'Dossier', dossier_service_raccourci,
    ),
    'dossier.equipe': AgidaProperty(
        'Service ou secteur qui instruit',
        'Nom de l’équipe rattachée au groupe instructeur actuellement affecté au dossier. Vide si ce groupe n’a pas d’équipe. À utiliser avec le type Texte.',
        'Dossier', dossier_equipe,
    ),
    'dossier.service_email': AgidaProperty(
        'Email du service ou secteur qui instruit',
        'Email de l’équipe rattachée au groupe instructeur actuellement affecté au dossier. Vide sans groupe, sans équipe ou sans email renseigné. À utiliser avec le type Texte.',
        'Dossier', dossier_service_email,
    ),
    'demarche.nom_raccourci': AgidaProperty(
        'Nom raccourci de la démarche',
        'Valeur du champ Type de la démarche rattachée au dossier. Vide si non renseigné, sans repli sur le titre complet. À utiliser avec le type Texte.',
        'Démarche', demarche_nom_raccourci,
    ),
    'demarche.delai_minimal_instruction': AgidaProperty(
        'Délai minimal d’instruction',
        'Nombre de jours enregistré dans « Délais jours instruction » de la démarche rattachée au dossier. Vide si aucun délai n’est renseigné ; un délai de zéro reste égal à 0. À utiliser avec le type Entier pour une balise.',
        'Démarche', demarche_delai_instruction,
    ),
    'document.numero': AgidaProperty(
        'Numéro du document (réservation système)',
        'Numéro attribué ou récupéré pour le document dans la page de génération ; il n’est pas attribué à l’ouverture du formulaire.',
        'Document', lambda source: getattr(source.dossier, '_generation_number', None),
        tag_compatible=False,
    ),
    'dossier.demande_complements': AgidaProperty(
        'Demande de compléments (Oui/Non)',
        'Oui si au moins une action « Demande de compléments » est enregistrée dans l’historique du dossier, sinon Non. Prend en compte toutes les demandes, même anciennes ou déjà traitées. À utiliser avec le type Oui / Non.',
        'Dossier', dossier_demande_complements,
    ),
    'dossier.valide_avant_signature': AgidaProperty(
        'Le dossier a été validé (Oui ou vide)',
        'Oui lorsque l’étape actuelle est au-delà de En instruction, archivage inclus. Vide en réception, pré-instruction, attente de compléments ou instruction. Ne renvoie jamais Non.',
        'Dossier', dossier_valide_avant_signature,
    ),
    'beneficiaire.identite': AgidaProperty(
        'Identité du pétitionnaire',
        'Raison sociale du pétitionnaire ; si vide, nom de son organisation ; sinon NOM en majuscules suivi du prénom. Si un seul nom ou prénom est renseigné, il est utilisé seul. Vide si aucune de ces informations n’est renseignée.',
        'Pétitionnaire', beneficiaire_identite,
    ),
    'beneficiaire.prenom_nom': AgidaProperty(
        'Prénom NOM du bénéficiaire',
        'Prénom suivi du NOM en majuscules, séparés par un espace. Si un seul est renseigné, il est utilisé seul. Si les deux sont absents, la valeur reste vide.',
        'Pétitionnaire', beneficiaire_prenom_nom,
    ),
    'beneficiaire.raison_sociale': AgidaProperty(
        'Raison sociale du bénéficiaire',
        'Raison sociale enregistrée pour le bénéficiaire ; si elle est vide, utilise son organisation. Si les deux sont absentes, la valeur reste vide. Aucun raccourci d’affichage n’est utilisé.',
        'Pétitionnaire', beneficiaire_raison_sociale,
    ),
    'demandeur_intermediaire.prenom_nom': AgidaProperty(
        'Prénom NOM du demandeur intermédiaire',
        'Prénom suivi du NOM en majuscules du demandeur intermédiaire. Vide si aucun n’est renseigné ; plusieurs contacts distincts sont signalés comme ambigus.',
        'Pétitionnaire', intermediaire_prenom_nom,
    ),
    'demandeur_intermediaire.raison_sociale': AgidaProperty(
        'Raison sociale du demandeur intermédiaire',
        'Raison sociale du demandeur intermédiaire ; si vide, utilise son organisation. Vide si les deux sont absentes. Aucun raccourci d’affichage n’est utilisé.',
        'Pétitionnaire', intermediaire_raison_sociale,
    ),
    'dossier.emplacement': AgidaProperty(
        'Emplacement',
        'Chemin Windows complet du dossier : racine NAS de l’environnement suivie de l’emplacement enregistré, avec une barre oblique inverse finale. Vide si la racine ou l’emplacement manque.',
        'Dossier', dossier_emplacement,
    ),
    'dossier.instructeurs': AgidaProperty(
        'Instructeurs',
        'Prénom NOM des instructeurs actuellement affectés au dossier, séparés par des virgules et sans doublons. Vide si aucune identité n’est renseignée.',
        'Dossier', noms_instructeurs,
    ),
    'dossier.valideur': AgidaProperty(
        'Valideur',
        'Prénom NOM du valideur affecté. Pour un passage direct à la signature sans validation du cycle courant, utilise l’instructeur ayant effectué ce passage. Vide sans identité.',
        'Dossier', lambda s: noms_instructeurs(s, valideur=True),
    ),
    'date.dernier_avis_cs': AgidaProperty(
        'Date du dernier avis envoyé au CS',
        'Dernière date de transmission au Conseil scientifique parmi les avis envoyés liés au dossier ; à défaut de transmission renseignée, utilise la date de demande de cet avis. Inclut CS et BCS. Vide sans avis envoyé ou sans date disponible. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(dernier_envoi_cs(s)),
    ),
    'date.derniere_validation': AgidaProperty(
        'Date de la dernière validation',
        'Dernière action « Validé avant demande d’avis » ou « Validé avant signature » dans l’historique du dossier. Vide si aucune validation n’est enregistrée. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(derniere_validation(s)),
    ),
    'avis.reponse_cs': AgidaProperty(
        'Réponse du CS',
        'Réponse exploitable du dernier avis envoyé au Conseil scientifique (CS ou BCS), classé par date de réponse, à défaut de transmission puis de demande. Ignore les avis sans réponse reconnue. Vide si aucune réponse exploitable.',
        'Avis', reponse_cs,
    ),
    'avis.cs': AgidaProperty(
        'Avis du CS (Oui/Non)',
        'Oui si au moins une demande d’avis liée au dossier a été envoyée au Conseil scientifique (CS ou BCS), même sans réponse ; sinon Non. Les brouillons sont exclus. À utiliser avec le type Oui / Non.',
        'Avis', lambda s: bool(s.avis_cs_envoyes),
    ),
    'date.dernier_avis_cesc': AgidaProperty(
        'Date du dernier avis envoyé au CESC',
        'Dernière date de demande parmi les avis envoyés au Conseil économique social et culturel (CESC) liés au dossier. Les brouillons sont exclus. Vide sans avis envoyé ou sans date renseignée. Format JJ/MM/AAAA.',
        'Date', lambda s: date_affichee(dernier_envoi_cesc(s)),
    ),
    'avis.cesc': AgidaProperty(
        'Avis du CESC (Oui/Non)',
        'Oui si au moins une demande d’avis liée au dossier a été envoyée au Conseil économique social et culturel (CESC), même sans réponse ; sinon Non. Les brouillons sont exclus. À utiliser avec le type Oui / Non.',
        'Avis', lambda s: bool(s.avis_cesc_envoyes),
    ),
    'avis.reponse_cesc': AgidaProperty(
        'Réponse du CESC',
        'Réponse exploitable du dernier avis envoyé au CESC, classé par date de réponse puis, à défaut, par date de demande. Ignore les avis sans réponse reconnue. Vide si aucune réponse exploitable. Le CESC est identifié par sa raison sociale ou son organisation (nom complet ou sigle CESC).',
        'Avis', reponse_cesc,
    ),
}

AVAILABLE_PROPERTIES = {code: info.resolve for code, info in AGIDA_PROPERTIES.items()}
PROPERTY_LABELS = {code: info.label for code, info in AGIDA_PROPERTIES.items()}
PROPERTY_DESCRIPTIONS = {code: info.description for code, info in AGIDA_PROPERTIES.items()}
PROPERTY_CATEGORIES = {code: info.category for code, info in AGIDA_PROPERTIES.items()}


def grouped_property_choices():
    return [(category, [(code, info.label) for code, info in AGIDA_PROPERTIES.items() if info.category == category])
            for category in dict.fromkeys(PROPERTY_CATEGORIES.values())]


def formulaire_type_error(champ_type, value_type, conversion=None):
    """Vérifier le type déclaré du champ, sans dépendre d'un dossier particulier."""
    import unicodedata
    if conversion == {'condition':'date_only'}:
        return '' if value_type == 'DATE' and date_field_type(champ_type) else 'Récupérer uniquement la date exige un champ date/heure et le type Date.'
    if conversion:
        from .boolean_conversion import validate
        if value_type != 'BOOLEAN':
            return 'La conversion Oui/Non exige le type Oui/Non.'
        try:
            validate(conversion)
        except ValueError as exc:
            return str(exc)
        return ''
    kind = ''.join(c for c in unicodedata.normalize('NFKD', champ_type or '')
                   if not unicodedata.combining(c)).casefold()
    kind = ''.join(c for c in kind if c.isalnum()).removesuffix('champ')
    allowed = {
        'DATE': {'date'},
        'INTEGER': {'integernumber', 'integer', 'entier', 'number', 'nombre'},
        'DECIMAL': {'decimalnumber', 'decimal', 'integernumber', 'integer', 'entier', 'number', 'nombre'},
        'BOOLEAN': {'checkbox', 'yesno', 'boolean', 'booleen', 'ouiNon'.casefold()},
    }
    if value_type in allowed and kind not in allowed[value_type]:
        return (f'Le champ de formulaire de type « {champ_type} » est incompatible avec le type '
                f'« {value_type} ». Choisissez « Texte » pour conserver la réponse telle quelle, '
                'ou sélectionnez un champ compatible.')
    return ''


def source_errors(balise):
    if balise.code == 'document.numero' and (balise.type != Balise.Type.TEXT or balise.mode != Balise.Mode.CONNUE
        or balise.source not in ('', Balise.Source.AGIDA)
        or balise.source_propriete not in ('', 'document.numero')):
        return ['document.numero est une balise système réservée, résolue depuis une réservation BDD.']
    if balise.source_propriete == 'document.numero' and balise.code != 'document.numero':
        return ['Utilisez le code système document.numero pour cette source.']
    if balise.type in (Balise.Type.SELECT, Balise.Type.MULTISELECT):
        choices = getattr(balise, 'choix', [])
        if balise.source != Balise.Source.MANUELLE or not isinstance(choices, list) or not choices:
            return ['Les choix multiples exigent une saisie instructeur et des choix configurés.']
    if balise.type == Balise.Type.LIST and balise.mode != Balise.Mode.A_RENSEIGNER:
        return ["La liste répétable doit être renseignée par l'instructeur."]
    source = balise.source
    if not source:
        return [] if balise.mode != Balise.Mode.CONNUE or balise.code in KNOWN_PROVIDERS else ["Aucune source connue configurée."]
    if source not in Balise.Source.values:
        return ["Origine de la valeur invalide."]
    if (source == Balise.Source.MANUELLE) != (balise.mode == Balise.Mode.A_RENSEIGNER):
        return ["Le mode et l'origine de la valeur sont incohérents."]
    if source == Balise.Source.AGIDA:
        return [] if balise.source_propriete in AVAILABLE_PROPERTIES else ["Information AGIDA non disponible."]
    if source == Balise.Source.CALCULEE:
        mappings=list(balise.sources_champs.all())
        if balise.type != 'BOOLEAN':return ['La règle « Deux dates sont le même jour » exige le type Oui/Non.']
        if not mappings:return ['Choisissez deux champs date/heure par démarche.']
        errors=[]
        for item in mappings:
            if not item.id_champ_secondaire_id:
                errors.append('Choisissez le second champ date/heure.');continue
            for field in (item.id_champ,item.id_champ_secondaire):
                if field.id_demarche_id != item.id_demarche_id:errors.append('Le champ doit appartenir à la démarche.')
                if not date_field_type(field.id_champ_type.type):errors.append('Choisissez uniquement des champs date ou date/heure.')
        return errors
    if source == Balise.Source.FORMULAIRE:
        mappings = list(balise.sources_champs.all())
        if not mappings:
            return ["Aucun champ de formulaire configuré."]
        if any(item.id_champ.id_demarche_id != item.id_demarche_id for item in mappings):
            return ["Un champ source n'appartient pas à sa démarche."]
        errors=[]
        for item in mappings:
            rule=getattr(item,'conversion_booleenne',None)
            if isinstance(rule,dict) and rule.get('condition')=='compare':
                if item.id_champ_id==item.id_champ_secondaire_id:
                    errors.append('Choisissez un second champ différent du premier.');continue
                if balise.type!='BOOLEAN' or not item.id_champ_secondaire_id:
                    errors.append('Une comparaison exige deux champs et le type Oui/Non.');continue
                if item.id_champ_secondaire.id_demarche_id!=item.id_demarche_id:
                    errors.append('Le second champ doit appartenir à la démarche.');continue
                from .field_comparison import validate
                try:validate(rule,item.id_champ.id_champ_type.type,item.id_champ_secondaire.id_champ_type.type)
                except ValueError as exc:errors.append(str(exc))
            elif item.id_champ.id_champ_type_id:
                error=formulaire_type_error(item.id_champ.id_champ_type.type,balise.type,rule)
                if error:errors.append(error)
        return errors
    return []


def _convert(value, balise):
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    try:
        if balise.type == Balise.Type.INTEGER:
            return int(text)
        if balise.type == Balise.Type.DECIMAL:
            result = Decimal(text.replace(',', '.'))
            if not result.is_finite():
                raise ValueError
            return result
        if balise.type == Balise.Type.BOOLEAN:
            if text.casefold() not in ('oui', 'non', 'true', 'false', '1', '0'):
                raise ValueError
            return text.casefold() in ('oui', 'true', '1')
        if balise.type == Balise.Type.DATE:
            return parse_date(text) or datetime.strptime(text, '%d/%m/%Y').date()
        if balise.type not in (Balise.Type.TEXT, Balise.Type.TEXTAREA):
            raise ValueError
        return text
    except (ValueError, ArithmeticError, ValidationError) as exc:
        raise ValueError(f"La réponse du formulaire pour {balise.code} ne correspond pas au type {balise.type}.") from exc


def date_field_type(value):
    return ''.join(c for c in (value or '').casefold() if c.isalnum()).removesuffix('champ') in ('date','datetime','datetimefield','datetimepicker','dateheure')


def resolve_catalogue_source(balise, source):
    errors = source_errors(balise)
    if errors:
        raise ValueError(f"{balise.code} : {' '.join(errors)}")
    if not balise.source or balise.source == Balise.Source.AGIDA:
        value = AVAILABLE_PROPERTIES[balise.source_propriete or balise.code](source)
        return _convert(value, balise) if balise.type == Balise.Type.DATE else value
    if balise.source == Balise.Source.CALCULEE:
        matches=[item for item in balise.sources_champs.all() if item.id_demarche_id==source.dossier.id_demarche_id]
        if not matches:return None
        if len(matches)!=1:raise ValueError('Source calculée ambiguë.')
        from .same_day import same_day
        values=[DossierChamp.objects.filter(id_dossier=source.dossier,id_champ_id=pk).order_by('-date_saisie','-pk').values_list('valeur',flat=True).first()
                for pk in (matches[0].id_champ_id,matches[0].id_champ_secondaire_id)]
        return same_day(*values)
    if balise.source == Balise.Source.FORMULAIRE:
        matches = [item for item in balise.sources_champs.all() if item.id_demarche_id == source.dossier.id_demarche_id]
        if not matches:
            return None
        matches.sort(key=lambda item:(getattr(item,'priorite',0),getattr(item,'pk',0)))
        value=None
        for mapping in matches:
            value = DossierChamp.objects.filter(id_dossier=source.dossier, id_champ_id=mapping.id_champ_id).order_by(
                '-date_saisie', '-pk').values_list('valeur', flat=True).first()
            if value is not None and (not isinstance(value,str) or value.strip()) and value != []:
                break
        else:
            value=None
        if value is None:return None
        conversion = getattr(mapping, 'conversion_booleenne', None)
        if conversion=={'condition':'date_only'}:
            from .same_day import calendar_day
            return calendar_day(value)
        if conversion:
            if conversion.get('condition')=='compare':
                second=DossierChamp.objects.filter(id_dossier=source.dossier,id_champ_id=mapping.id_champ_secondaire_id).order_by('-date_saisie','-pk').values_list('valeur',flat=True).first()
                from .field_comparison import compare
                return compare(value,second,conversion,mapping.id_champ.id_champ_type.type,mapping.id_champ_secondaire.id_champ_type.type)
            from .boolean_conversion import convert
            return convert(value, conversion)
        return _convert(value, balise)
    raise ValueError(f"La balise {balise.code} doit être saisie par l'instructeur.")
