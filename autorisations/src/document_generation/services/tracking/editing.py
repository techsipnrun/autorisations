"""Édition ciblée des occurrences SDT, avec verrou et journal de reprise existants."""
from copy import deepcopy
from contextlib import nullcontext
from datetime import date
from io import BytesIO
from zipfile import ZipFile

from lxml import etree

from . import sdt
from .storage import TrackingReviewError, TrackingStorage, digest, write_verified


def is_choice_placeholder(value):
    return ' '.join(value.split()).casefold().rstrip('.… ') in (
        'choisissez un élément', 'choose an item')


def inventory(data, fields=None):
    archive, trees = sdt.read_package(data)
    result = []
    with archive:
        present_roles = set()
        for tree in trees.values():
            for candidate in tree.findall('.//w:sdt', sdt.NS):
                props = candidate.find('w:sdtPr', sdt.NS)
                tag = props.find('w:tag', sdt.NS) if props is not None else None
                if (tag is not None and tag.get(sdt.q('val')) in sdt.SIGNATURE_TAGS
                        and not sdt.enabled(props.find('w:showingPlcHdr', sdt.NS))
                        and candidate.find('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip') is not None):
                    present_roles.add(tag.get(sdt.q('val')).split('.')[1])
        for part, tree in trees.items():
            controls = tree.findall('.//w:sdt', sdt.NS)
            ids = [c.find('w:sdtPr/w:id', sdt.NS) for c in controls]
            ids = [n.get(sdt.q('val')) for n in ids if n is not None]
            for control in controls:
                props = control.find('w:sdtPr', sdt.NS)
                if sdt.is_group_control(control, props):
                    continue
                if props is None:
                    continue
                identity, tag = props.find('w:id', sdt.NS), props.find('w:tag', sdt.NS)
                if identity is None or tag is None or ids.count(identity.get(sdt.q('val'))) != 1:
                    continue
                if tag.get(sdt.q('val')) in sdt.SIGNATURE_TAGS:
                    continue
                if sdt.unsupported_content(control, props):
                    continue
                lock = props.find('w:lock', sdt.NS)
                if lock is not None and lock.get(sdt.q('val')) in ('contentLocked', 'sdtContentLocked'):
                    continue
                content = control.find('w:sdtContent', sdt.NS)
                empty = sdt.enabled(props.find('w:showingPlcHdr', sdt.NS))
                text = sdt.content_text(content)
                if tag.get(sdt.q('val')) in sdt.SIGNATURE_DATE_TAGS:
                    role = tag.get(sdt.q('val')).removeprefix('date.signature_')
                    signed_in_app = any(isinstance(entry, dict) and entry.get('tag') == 'signature.' + role
                        and entry.get('signed_at') for entry in (fields or {}).values())
                    if role not in present_roles or signed_in_app or (not empty and text.strip()):
                        continue
                kind, value, choices = 'text', '' if empty else text, []
                if props.find('w:date', sdt.NS) is not None:
                    try:
                        value = sdt.normal_date(value, props)
                    except (ValueError, TypeError):
                        continue
                    kind = 'date'
                combo = props.find('w:dropDownList', sdt.NS)
                if combo is None:
                    combo = props.find('w:comboBox', sdt.NS)
                if combo is not None:
                    kind = 'choice'
                    choices = [n.get(sdt.q('displayText'), n.get(sdt.q('value'), ''))
                               for n in combo.findall('w:listItem', sdt.NS)]
                    choices = [choice for choice in choices if not is_choice_placeholder(choice)]
                    if is_choice_placeholder(value):
                        value, empty = '', True
                alias = props.find('w:alias', sdt.NS)
                placeholder = text if empty else ''
                if is_choice_placeholder(placeholder) or ' '.join(placeholder.split()).casefold() in (
                    'cliquez ou appuyez ici pour entrer du texte.', 'cliquez ici pour entrer du texte.',
                    'à renseigner', 'a renseigner'):
                    placeholder = ''
                result.append({'key': f"{part}#{identity.get(sdt.q('val'))}", 'tag': tag.get(sdt.q('val'), ''),
                               'label': alias.get(sdt.q('val')) if alias is not None else tag.get(sdt.q('val'), ''),
                               'type': kind, 'value': value, 'placeholder': placeholder, 'choices': choices})
                if kind == 'date':
                    result[-1]['date_format'] = props.find('w:date/w:dateFormat', sdt.NS).get(sdt.q('val'))
    return result


def apply_edits(data, changes, fields):
    if not isinstance(changes, dict) or not 1 <= len(changes) <= 200:
        raise TrackingReviewError('Sélection de champs invalide.')
    available = {item['key']: item for item in inventory(data, fields)}
    if changes.keys() - available.keys():
        raise TrackingReviewError('Un contrôle a changé ou ne peut pas être modifié.')
    archive, trees = sdt.read_package(data)
    state, modified = deepcopy(fields), set()
    with archive:
        for key, value in changes.items():
            item = available[key]
            if not isinstance(value, str) or len(value) > 10000:
                raise TrackingReviewError('Valeur trop longue ou invalide.')
            part, identity = key.rsplit('#', 1)
            control = next(c for c in trees[part].findall('.//w:sdt', sdt.NS)
                           if c.find('w:sdtPr/w:id', sdt.NS) is not None
                           and c.find('w:sdtPr/w:id', sdt.NS).get(sdt.q('val')) == identity)
            props = control.find('w:sdtPr', sdt.NS)
            rendered = value
            if item['type'] == 'date' and value:
                try:
                    pattern = props.find('w:date/w:dateFormat', sdt.NS).get(sdt.q('val'))
                    rendered = date.fromisoformat(value).strftime(sdt.DATE_FORMATS[pattern])
                except (ValueError, KeyError, AttributeError) as exc:
                    raise TrackingReviewError('Date invalide.') from exc
            if item['type'] == 'choice' and value and value not in item['choices']:
                raise TrackingReviewError('Choix absent du contrôle Word.')
            label = sdt.placeholder_label(archive, props, state.get(key), props.find('w:date', sdt.NS))
            sdt.write_text(control, rendered if value else label, force_black=False)
            for marker in props.findall('w:showingPlcHdr', sdt.NS):
                props.remove(marker)
            if not value:
                etree.SubElement(props, sdt.q('showingPlcHdr'))
            date_node = props.find('w:date', sdt.NS)
            if date_node is not None:
                date_node.attrib.pop(sdt.q('fullDate'), None)
                if value:
                    date_node.set(sdt.q('fullDate'), value + 'T00:00:00Z')
            for combo in [*props.findall('w:comboBox', sdt.NS), *props.findall('w:dropDownList', sdt.NS)]:
                combo.attrib.pop(sdt.q('lastValue'), None)
                for option in combo.findall('w:listItem', sdt.NS):
                    if value and option.get(sdt.q('displayText'), option.get(sdt.q('value'), '')) == value:
                        combo.set(sdt.q('lastValue'), option.get(sdt.q('value'), value))
            state[key] = {**state.get(key, {}), 'tag': item['tag'], 'manual': True, 'placeholder_text': label}
            modified.add(part)
        output = BytesIO()
        with ZipFile(output, 'w') as destination:
            for info in archive.infolist():
                content = etree.tostring(trees[info.filename], xml_declaration=True, encoding='UTF-8', standalone=True) if info.filename in modified else archive.read(info.filename)
                destination.writestr(info, content)
        return output.getvalue(), state


def edit_document(pk, *, version=None, generation=None, changes=None, storage=None, transform=None, original_values=None, read_only=False):
    from django.db import transaction
    from django.utils import timezone
    from autorisations.models.models_generation import FicheSuivi
    from .cycle import cycle_lock
    from .visit import active_docx
    from .storage import packed
    from .storage import TrackingBusyError
    with cycle_lock(pk):
        row = FicheSuivi.objects.select_related('id_dossier__id_etape_dossier', 'id_generation__id_document').get(pk=pk)
        if (row.id_dossier.id_etape_dossier.est_archivage or row.etat_cycle != 'actif'
                or not active_docx(row) or row.operation_cycle):
            raise TrackingReviewError('Cette fiche ne peut pas être modifiée actuellement. Réessayez après son actualisation.')
        if row.operation_en_cours:
            raise TrackingBusyError('Actualisation de la fiche de suivi en cours.')
        document = row.id_generation.id_document
        target = document.emplacement.rstrip('/') + '/' + document.titre
        if target != row.template_snapshot.get('document_relative'):
            raise TrackingReviewError('Association du fichier à vérifier.')
        storage = storage or TrackingStorage()
        if read_only and (changes is not None or transform is not None):
            raise TrackingReviewError('Une écriture exige un accès exclusif.')
        access = nullcontext(BytesIO(storage.read(target))) if read_only else storage.exclusive(target)
        with access as held:
            before = held.read()
            if changes is None and transform is None:
                from autorisations.models.models_generation import DocumentTag
                controls = inventory(before, row.controles)
                labels = {code:(label,required) for code,label,required in DocumentTag.objects.filter(
                    code__in=[item['tag'] for item in controls]).values_list('code', 'libelle', 'obligatoire')}
                for item in controls:
                    label,required = labels.get(item['tag'], (item['label'],None))
                    item['label'] = label or item['label']
                    item['required'] = required is True
                return {'version': digest(before), 'generation': row.id_generation_id,
                        'controls': controls, 'docx': packed(before)}
            unchanged_selection = False
            if changes and isinstance(original_values, dict) and generation == row.id_generation_id:
                available = {item['key']: item['value'] for item in inventory(before, row.controles)}
                unchanged_selection = all(key in available and key in original_values
                    and available[key] == original_values[key] for key in changes)
            if transform is None and (generation != row.id_generation_id or
                    (version != digest(before) and not unchanged_selection)):
                raise TrackingReviewError('La fiche a changé depuis son ouverture. Vos saisies sont conservées ; fermez puis rouvrez l’aperçu pour comparer.')
            after, fields = transform(before, row) if transform is not None else apply_edits(before, changes, row.controles)
            # Même journal que le worker : reprise possible après une interruption NAS/BDD.
            intent = {**storage.checkpoint(document.emplacement, pk, before, after), 'kind': 'update',
                      'target': target, 'fields_before': row.controles, 'fields_after': fields}
            with transaction.atomic():
                current = FicheSuivi.objects.select_for_update().get(pk=pk)
                if current.etat_cycle != 'actif' or current.operation_en_cours:
                    raise TrackingReviewError('Une autre opération est en cours.')
                current.operation_en_cours = intent
                # Rendre le journal éligible à la reprise et invalider toute ancienne réservation.
                current.statut = FicheSuivi.Statut.EN_ATTENTE
                current.reserve_jusqua = current.reservation_token = None
                current.revision_demandee += 1
                current.prochaine_tentative = timezone.now()
                current.save(update_fields=['operation_en_cours', 'statut', 'reserve_jusqua', 'reservation_token',
                                            'revision_demandee', 'prochaine_tentative', 'date_modification'])
            write_verified(held, after)
            FicheSuivi.objects.filter(pk=pk).update(controles=fields, empreinte_fichier=digest(after),
                operation_en_cours={}, date_modification=timezone.now())
            return {'ok': True}
