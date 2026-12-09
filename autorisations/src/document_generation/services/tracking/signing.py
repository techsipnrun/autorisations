"""Signature visuelle DOCX : image et date atomiques, trace dans controles JSON."""
from copy import deepcopy
from io import BytesIO
import posixpath
from uuid import uuid4
from zipfile import ZipFile

from django.core.exceptions import PermissionDenied
from django.utils import timezone
from lxml import etree
from PIL import Image

from autorisations.models.models_utilisateurs import Instructeur, DossierInstructeur, DossierValideur
from . import sdt
from .editing import edit_document
from .storage import TrackingReviewError, digest

ROLES = {'instructeur': DossierInstructeur, 'valideur': DossierValideur}
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
WP = 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'


def raccourci_sppn(dossier):
    demarche = getattr(dossier, 'id_demarche', None)
    groupe = getattr(dossier, 'id_groupeinstructeur', None)
    if (' '.join((getattr(demarche, 'type', '') or '').split()).casefold() != 'mission scientifique'
            or ' '.join((getattr(groupe, 'nom', '') or '').split()).casefold() != 'mission scientifique'):
        return False
    etape = getattr(dossier, 'id_etape_dossier', None)
    if getattr(etape, 'etape', '') not in ('En attente de signature', 'Acte à envoyer', 'À publier au RAA'):
        return False
    from autorisations.models.models_instruction import DossierAction
    actions = DossierAction.objects.filter(id_dossier=dossier, id_action__action__in=[
        'Prêt à la signature', 'Validé avant signature', 'Passage en instruction',
        'Repassage en instruction', 'Envoyé pour validation'
    ]).order_by('-date', '-pk').values_list('id_action__action', flat=True)
    signature = False
    for action in actions:
        if action == 'Prêt à la signature':
            signature = True
        elif action == 'Validé avant signature':
            return False
        else:
            break
    return signature


def signer_for(dossier, user, role):
    if role not in ROLES or not user or not user.is_authenticated:
        raise PermissionDenied
    signer = Instructeur.objects.filter(email__iexact=(user.email or '').strip()).first()
    assigned = bool(signer and ROLES[role].objects.filter(id_dossier=dossier, id_instructeur=signer).exists())
    if not assigned and signer and role == 'valideur' and raccourci_sppn(dossier):
        assigned = DossierInstructeur.objects.filter(id_dossier=dossier, id_instructeur=signer).exists()
    if not assigned:
        raise PermissionDenied('Seule une personne affectée à ce rôle sur le dossier peut signer.')
    return signer


def signed_roles(fields):
    return {entry.get('signature_role') for entry in fields.values()
            if isinstance(entry, dict) and entry.get('signed_at')}


def picture_signature_roles(data):
    """Detecte les images reelles, y compris celles inserees directement dans Word."""
    archive, trees = sdt.read_package(data)
    roles = set()
    with archive:
        for tree in trees.values():
            for control in tree.findall('.//w:sdt', sdt.NS):
                props = control.find('w:sdtPr', sdt.NS)
                if props is None:
                    continue
                tag = props.find('w:tag', sdt.NS)
                if (tag is None or tag.get(sdt.q('val')) not in sdt.SIGNATURE_TAGS
                        or props.find('w:picture', sdt.NS) is None
                        or sdt.enabled(props.find('w:showingPlcHdr', sdt.NS))):
                    continue
                if control.find('.//{' + A + '}blip') is not None:
                    roles.add(tag.get(sdt.q('val')).split('.')[1])
    return roles


def signature_context(fiche, user, present_roles=()):
    result = []
    for role, label in [('instructeur', 'instructeur'), ('valideur', 'valideur')]:
        try:
            signer_for(fiche.id_dossier, user, role)
            allowed = True
        except PermissionDenied:
            allowed = False
        record = next((entry for entry in fiche.controles.values() if isinstance(entry, dict)
            and entry.get('signature_role') == role and entry.get('signed_at')), None)
        if record:
            result.append({'role': role, 'signe': True, 'nom': record.get('signed_by_name', ''), 'label': label, 'peut_signer': allowed})
            continue
        if role in present_roles:
            result.append({'role': role, 'signe': True, 'nom': 'ajoutée dans Word', 'label': label, 'peut_signer': False})
            continue
        if not allowed:
            continue
        result.append({'role': role, 'signe': False, 'label': label, 'peut_signer': True})
    return result


def apply_signature(data, png, role, fields, *, user_id, instructeur_id, name, instant):
    if role not in ROLES:
        raise TrackingReviewError('Rôle de signature invalide.')
    picture_tag, date_tag = 'signature.' + role, 'date.signature_' + role
    archive, trees = sdt.read_package(data)
    with archive:
        found = {picture_tag: [], date_tag: []}
        for part, tree in trees.items():
            for control in tree.findall('.//w:sdt', sdt.NS):
                tag = control.find('w:sdtPr/w:tag', sdt.NS)
                if tag is not None and tag.get(sdt.q('val')) in found:
                    found[tag.get(sdt.q('val'))].append((part, control))
        if any(len(entries) != 1 for entries in found.values()):
            raise TrackingReviewError('Le modèle doit contenir exactement une image et une date pour ce rôle de signature.')
        for entries in found.values():
            part, control = entries[0]
            props = control.find('w:sdtPr', sdt.NS)
            identity = props.find('w:id', sdt.NS)
            lock = props.find('w:lock', sdt.NS)
            if (identity is None or lock is None or lock.get(sdt.q('val')) != 'sdtLocked'
                    or sdt.unsupported_content(control, props)):
                raise TrackingReviewError('Un contrôle de signature est absent, verrouillé ou incompatible.')
            if len(trees[part].xpath('//w:sdt/w:sdtPr/w:id[@w:val=$identity]', namespaces=sdt.NS,
                                    identity=identity.get(sdt.q('val')))) != 1:
                raise TrackingReviewError('Identifiant Word dupliqué.')
        part, picture = found[picture_tag][0]
        props = picture.find('w:sdtPr', sdt.NS)
        if not sdt.enabled(props.find('w:showingPlcHdr', sdt.NS)):
            raise TrackingReviewError('Le contrôle image contient déjà une image. Aucune signature existante n’est remplacée.')
        drawing = picture.find('.//w:drawing', sdt.NS)
        blips = drawing.findall('.//{' + A + '}blip')
        extents = drawing.findall('.//{' + WP + '}extent')
        if len(blips) != 1 or len(extents) != 1:
            raise TrackingReviewError('Dimensions ou image du contrôle Word incompatibles.')
        extent = extents[0]
        try:
            cx, cy = int(extent.get('cx')), int(extent.get('cy'))
            if cx <= 0 or cy <= 0:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise TrackingReviewError('Dimensions du contrôle image invalides.') from exc
        with Image.open(BytesIO(png)) as image:
            width, height = image.size
        scale = min(cx / width, cy / height)
        width, height = str(max(1, round(width * scale))), str(max(1, round(height * scale)))
        extent.set('cx', width); extent.set('cy', height)
        for node in drawing.findall('.//{' + A + '}xfrm/{' + A + '}ext'):
            node.set('cx', width); node.set('cy', height)
        # La signature utilise sa propre relation et son propre fichier : les autres
        # images (logo, autre signature) ne sont jamais remplacees par effet de bord.
        relpath = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        relations = etree.fromstring(archive.read(relpath), parser) if relpath in archive.namelist() else etree.Element('{' + REL + '}Relationships')
        uid = uuid4().hex
        media = 'word/media/signature_' + uid + '.png'
        rid = 'rIdSignature' + uid
        etree.SubElement(relations, '{' + REL + '}Relationship', Id=rid,
            Type=R + '/image', Target=posixpath.relpath(media, posixpath.dirname(part)))
        blips[0].set('{' + R + '}embed', rid)
        blips[0].attrib.pop('{' + R + '}link', None)
        for crop in drawing.findall('.//{' + A + '}srcRect'):
            crop.getparent().remove(crop)
        for marker in props.findall('w:showingPlcHdr', sdt.NS):
            props.remove(marker)
        date_part, date_control = found[date_tag][0]
        date_props = date_control.find('w:sdtPr', sdt.NS)
        date_node = date_props.find('w:date', sdt.NS)
        today = timezone.localtime(instant).date()
        fmt = '%d/%m/%y'
        if date_node is not None:
            format_node = date_node.find('w:dateFormat', sdt.NS)
            fmt = sdt.DATE_FORMATS.get(format_node.get(sdt.q('val')) if format_node is not None else '')
            if fmt is None:
                raise TrackingReviewError('Format de date Word incompatible.')
            date_node.set(sdt.q('fullDate'), today.isoformat() + 'T00:00:00Z')
        sdt.write_text(date_control, today.strftime(fmt), force_black=False)
        for marker in date_props.findall('w:showingPlcHdr', sdt.NS):
            date_props.remove(marker)
        state = deepcopy(fields)
        trace = {'signature_role': role, 'signed_at': instant.isoformat(), 'signed_by_user_id': user_id,
            'signed_by_instructeur_id': instructeur_id, 'signed_by_name': name, 'signature_sha256': digest(png)}
        for tag, entries in found.items():
            control_part, control = entries[0]
            key = control_part + '#' + control.find('w:sdtPr/w:id', sdt.NS).get(sdt.q('val'))
            state[key] = {**state.get(key, {}), 'tag': tag, 'manual': True, **trace}
        types = etree.fromstring(archive.read('[Content_Types].xml'), parser)
        if not types.xpath('ct:Default[translate(@Extension,"PNG","png")="png"]', namespaces={'ct': CT}):
            etree.SubElement(types, '{' + CT + '}Default', Extension='png', ContentType='image/png')
        serialize = lambda tree: etree.tostring(tree, xml_declaration=True, encoding='UTF-8', standalone=True)
        replaced = {part: serialize(trees[part]), date_part: serialize(trees[date_part]),
            relpath: serialize(relations), '[Content_Types].xml': serialize(types), media: png}
        result = BytesIO()
        with ZipFile(result, 'w') as destination:
            for info in archive.infolist():
                destination.writestr(info, replaced.pop(info.filename, archive.read(info.filename)))
            for path, content in replaced.items():
                destination.writestr(path, content)
        return result.getvalue(), state


def clear_signatures(data, fields):
    """Retirer les quatre valeurs de signature, sans toucher aux autres saisies."""
    archive, trees = sdt.read_package(data)
    tags = sdt.SIGNATURE_TAGS | sdt.SIGNATURE_DATE_TAGS
    state = {key: deepcopy(value) for key, value in fields.items() if value.get('tag') not in tags}
    replaced, relations = {}, {}
    serialize = lambda tree: etree.tostring(tree, xml_declaration=True, encoding='UTF-8', standalone=True)
    transparent = BytesIO()
    Image.new('RGBA', (2, 2), (0, 0, 0, 0)).save(transparent, format='PNG')
    with archive:
        for part, tree in trees.items():
            for control in tree.findall('.//w:sdt', sdt.NS):
                props = control.find('w:sdtPr', sdt.NS)
                tag_node = props.find('w:tag', sdt.NS) if props is not None else None
                tag = tag_node.get(sdt.q('val')) if tag_node is not None else None
                if tag not in tags:
                    continue
                if tag in sdt.SIGNATURE_TAGS:
                    if not sdt.enabled(props.find('w:showingPlcHdr', sdt.NS)):
                        blips = control.findall('.//{' + A + '}blip')
                        if len(blips) != 1:
                            raise TrackingReviewError('Image de signature incompatible avec sa remise à zéro.')
                        relpath = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
                        if relpath not in relations:
                            relations[relpath] = etree.fromstring(archive.read(relpath))
                        uid = uuid4().hex
                        media, rid = 'word/media/signature_vide_' + uid + '.png', 'rIdSignatureVide' + uid
                        etree.SubElement(relations[relpath], '{' + REL + '}Relationship', Id=rid,
                            Type=R + '/image', Target=posixpath.relpath(media, posixpath.dirname(part)))
                        blips[0].set('{' + R + '}embed', rid)
                        blips[0].attrib.pop('{' + R + '}link', None)
                        replaced[media] = transparent.getvalue()
                else:
                    sdt.write_text(control, '', force_black=False)
                    date_node = props.find('w:date', sdt.NS)
                    if date_node is not None:
                        date_node.attrib.pop(sdt.q('fullDate'), None)
                if props.find('w:showingPlcHdr', sdt.NS) is None:
                    etree.SubElement(props, sdt.q('showingPlcHdr'))
                replaced[part] = serialize(tree)
        replaced.update({path: serialize(tree) for path, tree in relations.items()})
        types = etree.fromstring(archive.read('[Content_Types].xml'))
        if not types.xpath('ct:Default[translate(@Extension,"PNG","png")="png"]', namespaces={'ct': CT}):
            etree.SubElement(types, '{' + CT + '}Default', Extension='png', ContentType='image/png')
            replaced['[Content_Types].xml'] = serialize(types)
        result = BytesIO()
        with ZipFile(result, 'w') as destination:
            for info in archive.infolist():
                destination.writestr(info, replaced.pop(info.filename, archive.read(info.filename)))
            for path, content in replaced.items():
                destination.writestr(path, content)
        return result.getvalue(), state


def sign_document(pk, user, role, storage=None):
    def transform(before, row):
        # Verification sous le verrou de cycle, juste avant preparation du fichier.
        signer = signer_for(row.id_dossier, user, role)
        if not signer.signature_png:
            raise TrackingReviewError('Ajoutez votre signature PNG dans votre Profil avant de signer.')
        agent = signer.id_agent_autorisations
        name = ' '.join(filter(None, [agent.prenom, agent.nom])) if agent else signer.email
        return apply_signature(before, bytes(signer.signature_png), role, row.controles,
            user_id=user.pk, instructeur_id=signer.pk, name=name, instant=timezone.now())
    return edit_document(pk, storage=storage, transform=transform)
