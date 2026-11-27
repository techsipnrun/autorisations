"""Catalogue et vérification des templates, réservés au back-office dev."""

from io import BytesIO
from pathlib import Path, PurePosixPath

from dotenv import dotenv_values

from django.conf import settings
from django.core import signing
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, OperationalError, ProgrammingError, transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.db.models.deletion import RestrictedError, ProtectedError

from autorisations.models.models_generation import DocumentTemplate, Balise, TemplateBalise
from autorisations.models.models_documents import DocumentNature
from autorisations.models.models_instruction import Demarche


def verifier_acces(request):
    if not request.user.is_superuser:
        raise PermissionDenied("Cette fonctionnalité est réservée aux administrateurs.")
    if settings.ENVIRONMENT != "dev":
        raise Http404


def serialiser(template):
    from document_generation.services.tracking.queue import enabled
    configuration_errors = template.erreurs_configuration()
    return {
        "id": template.pk, "nom": template.nom,
        "usage": template.usage, "sources_suivi": template.sources_suivi,
        "fiche_suivi_enabled": enabled(),
        "nature": template.id_nature.nature if template.id_nature_id else "", "chemin_relatif": template.chemin_relatif,
        "actif": template.actif,
        "destination_relative": template.destination_relative,
        "nom_fichier": template.nom_fichier,
        "id_nature": template.id_nature_id,
        "demarche_ids": [demarche.pk for demarche in template.demarches.all()],
        "demarches": [demarche.type for demarche in template.demarches.all()],
        "configuration_complete": not configuration_errors,
        "configuration_errors": configuration_errors,
        "rapport": template.rapport_validation,
        "balise_required": {row.code: row.required for row in template.balises_detectees.all()},
        "date_verification": template.date_verification.isoformat() if template.date_verification else None,
        "verification_url": reverse("back_office_template_verifier", args=[template.pk]),
        "edition_url": reverse("back_office_template_enregistrer", args=[template.pk]),
        "telechargement_url": reverse("back_office_template_telecharger", args=[template.pk]),
    }


def erreur_schema():
    return JsonResponse({"erreur": "Tables de génération inaccessibles. Vérifiez les scripts jusqu’à 0037_catalogue_tags.sql et les droits."}, status=503)


@login_required
@require_http_methods(['GET', 'POST'])
def supprimer(request, template_id):
    verifier_acces(request)
    try:
        with transaction.atomic():
            template = get_object_or_404(DocumentTemplate.objects.select_for_update(), pk=template_id)
            local = list(Balise.objects.select_for_update().filter(
                id_template=template, source__in=[Balise.Source.FORMULAIRE, Balise.Source.MANUELLE]).order_by('code', 'pk'))
            rows = [{'id': b.pk, 'code': b.code, 'libelle': b.libelle,
                     'type': 'Connue formulaire' if b.source == Balise.Source.FORMULAIRE else 'À renseigner'} for b in local]
            snapshot = {'template': template_id, 'nom': template.nom, 'balises': rows}
            if request.method == 'GET':
                return JsonResponse({**snapshot, 'confirmation': signing.dumps(snapshot, salt='supprimer-template')})
            try:
                confirmed = signing.loads(request.POST.get('confirmation', ''), salt='supprimer-template', max_age=900)
            except signing.BadSignature:
                return JsonResponse({'erreur': 'Confirmation absente ou expirée. Relancez la suppression.'}, status=409)
            if confirmed != snapshot:
                return JsonResponse({'erreur': 'Le template ou ses balises ont changé. Relancez la suppression pour vérifier la liste.'}, status=409)
            # Préserver les définitions globales même si un ancien rattachement
            # incorrect les fait encore pointer sur ce template.
            Balise.objects.filter(id_template=template).exclude(pk__in=[b.pk for b in local]).update(id_template=None)
            template.delete()  # Cascade des balises locales et des associations ; aucun accès NAS.
        return JsonResponse({'supprime': True, 'balises_supprimees': len(rows)})
    except (RestrictedError, ProtectedError):
        return JsonResponse({'erreur': 'Ce template est lié à des réservations de numéro ou à des données protégées et ne peut pas être supprimé. Vous pouvez le désactiver.'}, status=409)
    except IntegrityError:
        return JsonResponse({'erreur': 'Des données référencent encore ce template. Suppression annulée.'}, status=409)
    except (OperationalError, ProgrammingError):
        return erreur_schema()


@login_required
@require_POST
def enregistrer_obligation(request, template_id):
    verifier_acces(request)
    try:
        with transaction.atomic():
            template = get_object_or_404(DocumentTemplate.objects.select_for_update(), pk=template_id)
            code, value = request.POST.get('code', ''), request.POST.get('required')
            codes = {row.code for row in template.balises_detectees.all()}
            codes.update(row['code'] for row in (template.rapport_validation or {}).get('balises', []))
            if code not in codes or value not in ('true', 'false'):
                return JsonResponse({'erreur': 'Balise ou obligation invalide pour ce template.'}, status=400)
            if code == 'document.numero' and value != 'true':
                return JsonResponse({'erreur': 'Le numéro du document reste obligatoire.'}, status=400)
            definition = Balise.objects.filter(Balise.perimetre(template), code=code).first()
            TemplateBalise.objects.update_or_create(id_template=template, code=code,
                defaults={'required': value == 'true', 'id_balise': definition})
        return JsonResponse({'code': code, 'required': value == 'true'})
    except (ProgrammingError, OperationalError):
        return erreur_schema()


def catalogue_balises():
    """Définitions globales et usages détectés, deux lectures sans accès NAS."""
    definitions = {}
    for row in Balise.objects.values('id', 'code', 'source', 'mode', 'type', 'actif', 'id_template_id'):
        template_id = row.get('id_template_id')
        if row['source'] != 'AGIDA' and not template_id:
            continue
        definitions[f"{template_id or '*'}:{row['code']}"] = {**row, 'templates': []}
    for row in TemplateBalise.objects.values('code', 'id_template_id', 'id_template__nom').order_by('id_template__nom', 'id_template_id'):
        definition = definitions.get(f"{row['id_template_id']}:{row['code']}") or definitions.get(f"*:{row['code']}")
        if definition:
            definition['templates'].append({'id': row['id_template_id'], 'nom': row['id_template__nom']})
    return definitions


@login_required
@require_GET
def telecharger(request, template_id):
    verifier_acces(request)
    from document_generation.services.templates.template_path import read_template_bytes, TemplatePathError
    template = get_object_or_404(DocumentTemplate, pk=template_id)
    try:
        content = read_template_bytes(template)
    except TemplatePathError as exc:
        raise Http404(str(exc)) from exc
    response = FileResponse(BytesIO(content), as_attachment=True,
                            filename=PurePosixPath(template.chemin_relatif).name,
                            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_GET
def catalogue(request):
    verifier_acces(request)
    try:
        templates = DocumentTemplate.objects.select_related("id_nature").prefetch_related("demarches", "balises_detectees")
        return JsonResponse({"templates": [serialiser(template) for template in templates]})
    except (ProgrammingError, OperationalError):
        return erreur_schema()


@login_required
@require_POST
def verifier_tous(request):
    verifier_acces(request)
    from document_generation.services.templates.verification import TemplateVerificationService
    try:
        # Inclut aussi les modèles inactifs. Chaque modèle a sa transaction :
        # un rapport invalide ne bloque pas les modèles suivants.
        ids = list(DocumentTemplate.objects.order_by("pk").values_list("pk", flat=True))
        service = TemplateVerificationService()
        for template_id in ids:
            try:
                service.verify(template_id)
            except DocumentTemplate.DoesNotExist:
                continue  # Fiche supprimée pendant la vérification du catalogue.
        templates = DocumentTemplate.objects.select_related("id_nature").prefetch_related("demarches", "balises_detectees")
        return JsonResponse({"templates": [serialiser(template) for template in templates]})
    except (ProgrammingError, OperationalError):
        return erreur_schema()


@login_required
@require_POST
def verifier(request, template_id):
    verifier_acces(request)
    from document_generation.services.templates.verification import TemplateVerificationService
    try:
        get_object_or_404(DocumentTemplate, pk=template_id)
        TemplateVerificationService().verify(template_id)
        template = DocumentTemplate.objects.select_related("id_nature").prefetch_related("demarches", "balises_detectees").get(pk=template_id)
        return JsonResponse({"template": serialiser(template)})
    except (ProgrammingError, OperationalError):
        return erreur_schema()


@login_required
@require_GET
def options_edition(request):
    verifier_acces(request)
    nas_root = getattr(settings, "NAS_ROOT", None) or dotenv_values(
        Path(settings.BASE_DIR) / f".env.{settings.ENVIRONMENT}"
    ).get("NAS_ROOT", "")
    if nas_root:
        nas_root = nas_root.strip().replace("\\", "/")
        prefix = "//" if nas_root.startswith("//") else "/" if nas_root.startswith("/") else ""
        nas_root = prefix + "/".join(part for part in nas_root.split("/") if part) + "/"
    today = timezone.localdate()
    from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES
    from document_generation.services.tracking.configuration import DEFAULT_SOURCES
    try:
        definitions = catalogue_balises()
    except (ProgrammingError, OperationalError):
        return erreur_schema()
    return JsonResponse({
        "nas_root": nas_root,
        "filename_date": {"year": str(today.year), "day": today.strftime("%d-%m-%y")},
        "balises_catalogue": definitions,
        "sources_suivi_defaut": DEFAULT_SOURCES,
        "informations_agida": [{'code': code, 'nom': info.label, 'categorie': info.category, 'description': info.description}
                               for code, info in AGIDA_PROPERTIES.items()],
        "natures": [{"id": nature.pk, "nom": nature.nature} for nature in DocumentNature.objects.order_by("nature")],
        "demarches": [{"id": demarche.pk, "nom": demarche.type} for demarche in Demarche.objects.order_by("type", "numero")],
    })


@login_required
@require_POST
def enregistrer(request, template_id=None):
    verifier_acces(request)
    from document_generation.forms import DocumentTemplateForm

    try:
        with transaction.atomic():
            creation = template_id is None
            template = DocumentTemplate() if creation else get_object_or_404(DocumentTemplate.objects.select_for_update(), pk=template_id)
            form = DocumentTemplateForm(request.POST, instance=template)
            if not form.is_valid():
                return JsonResponse({"erreur": "Vérifiez les champs du modèle.", "fields": form.errors.get_json_data()}, status=400)
            if creation or form.has_changed():
                template = form.save(commit=False)
                template.rapport_validation = None
                template.date_verification = None
                template.save()
                form.save_m2m()
            from document_generation.services.templates.verification import TemplateVerificationService
            TemplateVerificationService().verify(template.pk)
        template = DocumentTemplate.objects.select_related("id_nature").prefetch_related("demarches", "balises_detectees").get(pk=template.pk)
        return JsonResponse({"template": serialiser(template)}, status=201 if creation else 200)
    except IntegrityError:
        return JsonResponse({"erreur": "L’enregistrement entre en conflit avec une donnée existante ou une association est invalide."}, status=400)
    except (ProgrammingError, OperationalError):
        return erreur_schema()
