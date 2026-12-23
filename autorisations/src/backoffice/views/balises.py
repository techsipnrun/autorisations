"""Gestion du catalogue de balises, administrateurs et environnement dev seulement."""

import json
import logging
import re
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, ProgrammingError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET, require_POST
from autorisations.models.models_generation import Balise, BaliseSourceChamp, DocumentTemplate, TemplateBalise
from autorisations.models.models_instruction import Champ, Demarche
from document_generation.forms import BaliseConfigurationForm
from document_generation.services.sources.catalogue_sources import PROPERTY_LABELS, PROPERTY_DESCRIPTIONS, AVAILABLE_PROPERTIES, source_errors
from document_generation.services.sources.catalogue_sources import PROPERTY_CATEGORIES, formulaire_type_error
from .documents import verifier_acces

logger = logging.getLogger(__name__)


def codes_utilises(template):
    """Inclure les codes identifiés par une analyse partielle non synchronisée."""
    detected = [row.code for row in template.balises_detectees.all()]
    report = getattr(template, 'rapport_validation', None) or {}
    return sorted(set(detected) | {row['code'] for row in report.get('balises', []) if row.get('code')})


def serialiser(balise):
    return {**{name: getattr(balise, name) for name in BaliseConfigurationForm.Meta.fields if name != 'id_template'},
            'id_template': balise.id_template_id,
            'valeurs_defaut_templates': {str(row.id_template_id):row.valeur_defaut for row in balise.templatebalise_set.all() if row.valeur_defaut is not None},
            'template_nom': balise.id_template.nom if balise.id_template_id else '',
            'id': balise.pk, 'mode': balise.mode,
            'source': Balise.Source.FORMULAIRE if balise.source==Balise.Source.CALCULEE else balise.source or (Balise.Source.MANUELLE if balise.mode == Balise.Mode.A_RENSEIGNER else Balise.Source.AGIDA),
            'source_propriete': balise.source_propriete or (balise.code if not balise.source and balise.mode == Balise.Mode.CONNUE else ''),
            'sources': [{'id_demarche': row.id_demarche_id, 'id_champ': row.id_champ_id,
                         'demarche': row.id_demarche.type, 'champ': row.id_champ.nom,
                         'conversion_booleenne': {'condition':'compare','operateur':'eq','precision':'day'} if balise.source==Balise.Source.CALCULEE else row.conversion_booleenne, 'id_champ_secondaire':row.id_champ_secondaire_id} for row in balise.sources_champs.all()],
            'erreurs': source_errors(balise)}


def erreur_schema():
    return JsonResponse({'erreur': 'Catalogue inaccessible. Exécutez manuellement les scripts jusqu’à 0021_perimetre_balises.sql et vérifiez les droits.'}, status=503)


@login_required
@require_GET
def catalogue(request):
    verifier_acces(request)
    try:
        rows = Balise.objects.prefetch_related('id_template', 'templatebalise_set', 'sources_champs__id_champ', 'sources_champs__id_demarche')
        templates = DocumentTemplate.objects.prefetch_related('demarches', 'balises_detectees').order_by('nom')
        return JsonResponse({'balises': [serialiser(row) for row in rows],
            'templates': [{'id': template.pk, 'nom': template.nom,
                           'demarche_ids': [row.pk for row in template.demarches.all()],
                           'balise_codes': codes_utilises(template)}
                          for template in templates],
            'proprietes': [{'code': code, 'nom': PROPERTY_LABELS.get(code, code), 'description': PROPERTY_DESCRIPTIONS.get(code, ''), 'categorie': PROPERTY_CATEGORIES[code]} for code in AVAILABLE_PROPERTIES],
            'types': [{'code': code, 'nom': label} for code, label in Balise.Type.choices],
            'demarches': [{'id': row.pk, 'nom': row.type} for row in Demarche.objects.exclude(type__isnull=True).exclude(type='').order_by('type', 'numero')]})
    except (ProgrammingError, OperationalError):
        return erreur_schema()


@login_required
@require_GET
def champs(request, demarche_id):
    verifier_acces(request)
    get_object_or_404(Demarche, pk=demarche_id)
    rows = Champ.objects.filter(id_demarche_id=demarche_id).select_related('id_champ_type').order_by('nom', 'pk')
    return JsonResponse({'champs': [{'id': row.pk, 'nom': row.nom, 'type': row.id_champ_type.type,
        'erreurs_types': {kind: error for kind in Balise.Type.values
                          if (error := formulaire_type_error(row.id_champ_type.type, kind))}} for row in rows]})


@login_required
@require_POST
def supprimer(request, balise_id):
    verifier_acces(request)
    try:
        with transaction.atomic():
            balise = get_object_or_404(Balise.objects.select_for_update(), pk=balise_id)
            absent_template = request.POST.get('template_absent')
            if absent_template:
                template = get_object_or_404(DocumentTemplate.objects.select_for_update(), pk=absent_template)
                report = template.rapport_validation or {}
                if balise.id_template_id != template.pk:
                    return JsonResponse({'erreur':'Seule une définition propre à ce template peut être supprimée ici.'},status=409)
                if not report.get('analyse_complete') or any(row.get('code') == balise.code for row in report.get('balises', [])):
                    return JsonResponse({'erreur':'Relisez le Word avant de supprimer cette définition : son absence doit être confirmée par une analyse complète.'},status=409)
            usages = TemplateBalise.objects.filter(code=balise.code)
            if balise.id_template_id:
                usages = usages.filter(id_template_id=balise.id_template_id)
            ids = list(usages.values_list('id_template_id', flat=True).distinct())
            partial = DocumentTemplate.objects.filter(rapport_validation__balises__contains=[{'code': balise.code}])
            if balise.id_template_id:
                partial = partial.filter(pk=balise.id_template_id)
            ids = sorted(set(ids) | set(partial.values_list('pk', flat=True)))
            # Conserver les balises détectées dans les Word : elles deviennent inconnues.
            TemplateBalise.objects.filter(id_balise=balise).update(id_balise=None)
            DocumentTemplate.objects.filter(pk__in=ids).update(rapport_validation=None, date_verification=None)
            balise.delete()
        return JsonResponse({'supprime': True, 'templates_concernes': len(ids)})
    except (ProgrammingError, OperationalError):
        return erreur_schema()


def valider_sources(raw, source, value_type=None):
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 200:
            raise ValueError
        def identifier(value):
            if not re.fullmatch(r'[1-9][0-9]*', str(value)):
                raise ValueError
            return int(value)
        pairs = [(identifier(row['id_demarche']), identifier(row['id_champ'])) for row in rows]
    except (ValueError, TypeError, KeyError):
        raise ValidationError('Les sources de formulaire sont invalides.') from None
    if source not in (Balise.Source.FORMULAIRE, Balise.Source.CALCULEE):
        if pairs:
            raise ValidationError('Cette origine ne peut pas contenir de sources de formulaire.')
        return []
    if not pairs:
        raise ValidationError('Ajoutez au moins une démarche et son champ de formulaire.')
    if len(set(pairs)) != len(pairs):
        raise ValidationError('Un même champ ne peut pas être utilisé deux fois pour une démarche.')
    blocks = {}
    for (demarche, _), row in zip(pairs, rows):
        block = row.get('bloc', str(demarche))
        if not isinstance(block, (str, int)):
            raise ValidationError('Bloc de démarche invalide.')
        if demarche in blocks and blocks[demarche] != block:
            raise ValidationError('Une démarche ne peut avoir qu’un seul bloc. Ajoutez ses champs dans ce bloc.')
        blocks[demarche] = block
    fields = Champ.objects.filter(pk__in=[champ for _, champ in pairs]).in_bulk()
    for (demarche, champ), raw_row in zip(pairs, rows):
        if champ not in fields or fields[champ].id_demarche_id != demarche:
            raise ValidationError('Un champ ne correspond pas à la démarche sélectionnée.')
        rule=raw_row.get('conversion_booleenne') or {}
        comparison=isinstance(rule,dict) and rule.get('condition')=='compare'
        if comparison:
            if value_type!='BOOLEAN':raise ValidationError('Une comparaison exige le type Oui/Non.')
            try:second=identifier(raw_row.get('id_champ_secondaire'))
            except (TypeError,ValueError):raise ValidationError('Choisissez le second champ.')
            if second==champ:raise ValidationError('Choisissez un second champ différent du premier.')
            second_field=Champ.objects.select_related('id_champ_type').filter(pk=second,id_demarche_id=demarche).first()
            if not second_field:raise ValidationError('Le second champ doit appartenir à la démarche.')
            from document_generation.services.sources.field_comparison import validate
            try:validate(rule,fields[champ].id_champ_type.type,second_field.id_champ_type.type)
            except ValueError as exc:raise ValidationError(str(exc)) from exc
        elif source == Balise.Source.CALCULEE:
            from document_generation.services.sources.catalogue_sources import date_field_type
            if value_type != 'BOOLEAN':raise ValidationError('Une valeur calculée doit être de type Oui/Non.')
            try:second=identifier(raw_row.get('id_champ_secondaire'))
            except (TypeError,ValueError):raise ValidationError('Choisissez le second champ date/heure.')
            second_field=Champ.objects.select_related('id_champ_type').filter(pk=second,id_demarche_id=demarche).first()
            if not second_field or not date_field_type(second_field.id_champ_type.type) or not date_field_type(fields[champ].id_champ_type.type):
                raise ValidationError('Choisissez deux champs date/heure de la démarche.')
        elif value_type and fields[champ].id_champ_type_id:
            error = formulaire_type_error(fields[champ].id_champ_type.type, value_type, raw_row.get('conversion_booleenne'))
            if error:
                raise ValidationError(f'« {fields[champ].nom} » : {error}')
    return pairs


@login_required
@require_POST
def enregistrer(request, balise_id=None):
    verifier_acces(request)
    try:
        with transaction.atomic():
            instance = get_object_or_404(Balise.objects.select_for_update(), pk=balise_id) if balise_id else Balise()
            previous_template_id = instance.id_template_id
            previous_default = instance.valeur_defaut
            form = BaliseConfigurationForm(request.POST, instance=instance)
            if not form.is_valid():
                conflicts = []
                if any(error.code == 'scope_conflict' for error in form.errors.as_data().get('code', [])):
                    conflicts = [{'id':row.pk, 'code':row.code, 'libelle':row.libelle,
                        'template_id':row.id_template_id, 'template_nom':row.id_template.nom if row.id_template_id else '',
                        'source':row.source} for row in form.instance.conflits_code().select_related('id_template').order_by('id_template_id','pk')]
                return JsonResponse({'erreur': 'Vérifiez les champs de la balise.', 'fields': form.errors.get_json_data(),
                    'conflits_balises':conflicts}, status=400)
            pairs = valider_sources(request.POST.get('sources', '[]'), form.cleaned_data['source'], form.cleaned_data['type'])
            template = form.cleaned_data.get('id_template')
            if form.cleaned_data['source'] in (Balise.Source.FORMULAIRE, Balise.Source.CALCULEE) and template:
                allowed = set(template.demarches.values_list('pk', flat=True))
                if allowed and any(demarche not in allowed for demarche, _ in pairs):
                    raise ValidationError('Choisissez uniquement les démarches associées au template sélectionné.')
            balise = form.save(commit=False)
            if balise.source == 'MANUELLE' and balise.id_template_id is None:
                default = balise.valeur_defaut
                context_id = request.POST.get('template_context')
                if default is not None and not context_id:
                    raise ValidationError('Configurez la valeur par défaut depuis le template concerné.')
                if context_id:
                    context = get_object_or_404(DocumentTemplate, pk=context_id)
                    codes = codes_utilises(context)
                    if balise.code not in codes:
                        raise ValidationError('Cette balise n’est pas détectée dans le template concerné.')
                    TemplateBalise.objects.update_or_create(id_template=context,code=balise.code,
                        defaults={'valeur_defaut':default},create_defaults={'valeur_defaut':default,'required':True})
                if previous_template_id and previous_default is not None and str(previous_template_id) != str(context_id):
                    TemplateBalise.objects.update_or_create(id_template_id=previous_template_id,code=balise.code,
                        defaults={'valeur_defaut':previous_default},create_defaults={'valeur_defaut':previous_default,'required':True})
                balise.valeur_defaut = None
            balise.save()
            BaliseSourceChamp.objects.filter(id_balise=balise).delete()
            raw_sources = json.loads(request.POST.get('sources', '[]'))
            conversions = {(int(raw['id_demarche']),int(raw['id_champ'])):raw.get('conversion_booleenne') or {} for raw in raw_sources}
            BaliseSourceChamp.objects.bulk_create([BaliseSourceChamp(id_balise=balise, id_demarche_id=d, id_champ_id=c, priorite=position,
                conversion_booleenne=conversions.get((d,c),{}), id_champ_secondaire_id=next((raw.get('id_champ_secondaire') for raw in raw_sources if int(raw['id_demarche'])==d and int(raw['id_champ'])==c),None) if balise.source==Balise.Source.CALCULEE or conversions.get((d,c),{}).get('condition')=='compare' else None) for position,(d,c) in enumerate(pairs)])
            impacted = TemplateBalise.objects.filter(code=balise.code)
            if balise.source != Balise.Source.AGIDA:
                impacted = impacted.filter(id_template_id=balise.id_template_id)
            template_ids = list(impacted.values_list('id_template_id', flat=True).distinct())
            if balise.id_template_id and balise.id_template_id not in template_ids:
                template_ids.append(balise.id_template_id)
            DocumentTemplate.objects.filter(pk__in=template_ids).update(rapport_validation=None, date_verification=None)
        # Le catalogue est enregistré avant les lectures NAS, qui peuvent échouer.
        from document_generation.services.templates.verification import TemplateVerificationService
        warnings = []
        for template_id in template_ids:
            try:
                TemplateVerificationService().verify(template_id)
            except DocumentTemplate.DoesNotExist:
                continue
            except (OSError, ValueError, ValidationError, ProgrammingError, OperationalError):
                logger.exception('Réanalyse du template %s après édition de la balise %s', template_id, balise.pk)
                warnings.append(f'Balise enregistrée ; le template {template_id} devra être réanalysé.')
        balise = Balise.objects.prefetch_related('sources_champs__id_champ', 'sources_champs__id_demarche').get(pk=balise.pk)
        return JsonResponse({'balise': serialiser(balise), 'warnings': warnings})
    except ValidationError as exc:
        return JsonResponse({'erreur': ' '.join(exc.messages)}, status=400)
    except IntegrityError:
        return JsonResponse({'erreur': 'Ce code existe déjà dans ce périmètre, entre en conflit avec une balise AGIDA globale, ou une source est invalide.'}, status=400)
    except (ProgrammingError, OperationalError):
        return erreur_schema()
