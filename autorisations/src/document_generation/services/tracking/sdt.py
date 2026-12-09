"""Moteur SDT sans accès BDD/NAS. État indépendant pour chaque occurrence."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
import re
from zipfile import ZipFile, BadZipFile

from lxml import etree

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NS = {'w': W}
TAG = re.compile(r'^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$')
DATE_FORMATS = {'dd/MM/yy': '%d/%m/%y', 'dd/MM/yyyy': '%d/%m/%Y'}
SIGNATURE_TAGS = {'signature.instructeur', 'signature.valideur'}
SIGNATURE_DATE_TAGS = {'date.signature_instructeur', 'date.signature_valideur'}


class TrackingSdtError(ValueError):
    pass


def q(name):
    return f'{{{W}}}{name}'


def enabled(element):
    return element is not None and element.get(q('val'), 'true') not in ('false', '0', 'off')


def content_text(content):
    return ''.join(node.text or '' if node.tag == q('t') else '\t' if node.tag == q('tab') else '\n'
                   for node in content.iter() if node.tag in (q('t'), q('tab'), q('br'), q('cr')))


def document_parts(archive):
    return [name for name in archive.namelist() if name == 'word/document.xml'
            or re.fullmatch(r'word/(?:header\d+|footer\d+|footnotes|endnotes)\.xml', name)]


def read_package(data):
    try:
        archive = ZipFile(BytesIO(data))
        names = archive.namelist()
        if len(names) != len(set(names)) or 'word/document.xml' not in names:
            raise TrackingSdtError('DOCX absent ou parties dupliquées.')
        if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
            raise TrackingSdtError('DOCX trop volumineux pour le prototype (50 Mio décompressés).')
        if archive.testzip():
            raise TrackingSdtError('DOCX endommagé.')
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        trees = {}
        for name in document_parts(archive):
            tree = etree.fromstring(archive.read(name), parser)
            if tree.getroottree().docinfo.doctype:
                raise TrackingSdtError('Déclaration DTD interdite dans le DOCX.')
            trees[name] = tree
        return archive, trees
    except (BadZipFile, etree.XMLSyntaxError, KeyError) as exc:
        raise TrackingSdtError('DOCX ou XML illisible.') from exc


@dataclass
class SdtPlan:
    data: bytes
    fields: dict
    events: list


def normal_date(text, properties):
    if not text:
        return ''
    fmt = properties.find('w:date/w:dateFormat', NS)
    pattern = fmt.get(q('val')) if fmt is not None else None
    if pattern not in DATE_FORMATS:
        raise TrackingSdtError('Format de date non pris en charge.')
    parsed = datetime.strptime(text, DATE_FORMATS[pattern]).date()
    stored = properties.find('w:date', NS).get(q('fullDate'))
    if stored:
        full = date.fromisoformat(stored[:10])
        if full.strftime(DATE_FORMATS[pattern]) == text:
            parsed = full
    return parsed.isoformat()


def is_group_control(control, properties=None):
    properties = control.find('w:sdtPr', NS) if properties is None else properties
    return (properties is not None and properties.find('w:group', NS) is not None
            and properties.find('w:dataBinding', NS) is None
            and control.find('w:sdtContent', NS) is not None)


def unsupported_content(control, properties):
    content = control.find('w:sdtContent', NS)
    if content is None or any(not is_group_control(parent)
                              for parent in control.xpath('ancestor::w:sdt', namespaces=NS)):
        return True
    tag = properties.find('w:tag', NS)
    if tag is not None and tag.get(q('val')) in SIGNATURE_TAGS:
        # Images reservees aux signatures ; aucune saisie textuelle sur ces controles.
        return (properties.find('w:picture', NS) is None
                or properties.find('w:dataBinding', NS) is not None
                or len(content.findall('.//w:drawing', NS)) != 1)
    allowed = {'sdtContent', 'tc', 'tcPr', 'p', 'pPr', 'r', 'rPr', 't', 'br', 'cr', 'tab',
               'proofErr', 'bookmarkStart', 'bookmarkEnd'}
    if len(content.findall('.//w:p', NS)) > 1 or len(content.findall('.//w:tc', NS)) > 1:
        return True
    if any(etree.QName(node).localname not in allowed for node in content.iter()
           if not any(ancestor.tag in (q('pPr'), q('rPr'), q('tcPr')) for ancestor in node.iterancestors())):
        return True
    return properties.find('w:dataBinding', NS) is not None or any(
        properties.find(f'w:{kind}', NS) is not None
        for kind in ('picture', 'checkbox', 'group', 'docPartObj', 'docPartList'))


def black_text(control):
    """Force le noir sans modifier les autres proprietes typographiques."""
    changed = False
    for run in control.findall('.//w:sdtContent//w:r', NS):
        if run.find('w:t', NS) is None:
            continue
        properties = run.find('w:rPr', NS)
        if properties is None:
            properties = etree.Element(q('rPr'))
            run.insert(0, properties)
        color = properties.find('w:color', NS)
        if color is None:
            color = etree.SubElement(properties, q('color'))
        if dict(color.attrib) != {q('val'): '000000'}:
            color.attrib.clear()  # Retire aussi themeColor/themeTint/themeShade.
            color.set(q('val'), '000000')
            changed = True
    return changed


def write_text(control, value, *, force_black=True):
    content = control.find('w:sdtContent', NS)
    texts = content.findall('.//w:t', NS)
    if texts:
        segments = re.split(r'(\n|\t)', value.replace('\r\n', '\n').replace('\r', '\n'))
        texts[0].text = segments[0]
        texts[0].set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
        for node in texts[1:]:
            node.text = ''
        for node in list(content.iter()):
            if node.tag in (q('br'), q('cr'), q('tab')):
                node.getparent().remove(node)
        anchor = texts[0]
        for segment in segments[1:]:
            node = etree.Element(q('br' if segment == '\n' else 'tab' if segment == '\t' else 't'))
            if segment not in ('\n', '\t'):
                node.text = segment
                node.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
            anchor.addnext(node)
            anchor = node
        if force_black:
            black_text(control)
    else:
        if control.getparent().tag == q('p'):
            run = etree.SubElement(content, q('r'))
        else:
            container = content.find('w:tc', NS)
            if container is None:
                container = content
            paragraph = container.find('w:p', NS)
            if paragraph is None:
                paragraph = etree.SubElement(container, q('p'))
            run = etree.SubElement(paragraph, q('r'))
        etree.SubElement(run, q('t')).text = value
        write_text(control, value, force_black=force_black)


def placeholder_label(archive, properties, previous, date_control):
    if previous and previous.get('placeholder_text'):
        return previous['placeholder_text']
    reference = properties.find('w:placeholder/w:docPart', NS)
    if reference is not None and 'word/glossary/document.xml' in archive.namelist():
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        glossary = etree.fromstring(archive.read('word/glossary/document.xml'), parser)
        for part in glossary.findall('.//w:docPart', NS):
            name = part.find('w:docPartPr/w:name', NS)
            body = part.find('w:docPartBody', NS)
            if name is not None and body is not None and name.get(q('val')) == reference.get(q('val')):
                label = content_text(body).strip()
                if label:
                    return label
    if date_control is not None:
        fmt = date_control.find('w:dateFormat', NS)
        return 'JJ/MM/AA' if fmt is not None and fmt.get(q('val')) == 'dd/MM/yy' else 'JJ/MM/AAAA'
    return 'Cliquez ou appuyez ici pour entrer du texte.'


def plan_update(data, values, fields=None, *, manual_tags=()):
    """values contient uniquement les sources résolues sans erreur, jamais leurs erreurs converties en vide."""
    state = deepcopy(fields or {})
    events, seen, modified = [], set(), set()
    archive, trees = read_package(data)
    with archive:
        for part, tree in trees.items():
            controls = tree.findall('.//w:sdt', NS)
            ids = [s.find('w:sdtPr/w:id', NS) for s in controls]
            ids = [node.get(q('val')) for node in ids if node is not None]
            for control in controls:
                properties = control.find('w:sdtPr', NS)
                if is_group_control(control, properties):
                    continue  # Enveloppe Word conservee, jamais alimentee comme un tag.
                tag_node = properties.find('w:tag', NS) if properties is not None else None
                id_node = properties.find('w:id', NS) if properties is not None else None
                tag = tag_node.get(q('val'), '') if tag_node is not None else ''
                identity = id_node.get(q('val')) if id_node is not None else None
                key = f'{part}#{identity}'
                event = {'occurrence': key, 'tag': tag}
                if not identity or ids.count(identity) != 1 or not TAG.fullmatch(tag):
                    events.append({**event, 'status': 'invalid_identity'})
                    continue
                seen.add(key)
                previous = state.get(key)
                if previous and previous['tag'] != tag:
                    events.append({**event, 'status': 'renamed_control'})
                    continue
                if tag in manual_tags:
                    if unsupported_content(control, properties):
                        events.append({**event, 'status': 'unsupported_content'})
                        continue
                    state[key] = {**(previous or {}), 'tag': tag, 'manual': True}
                    events.append({**event, 'status': 'manual_preserved'})
                    continue
                if tag not in values:
                    events.append({**event, 'status': 'source_unavailable'})
                    continue
                content = control.find('w:sdtContent', NS)
                if unsupported_content(control, properties):
                    events.append({**event, 'status': 'unsupported_content'})
                    continue
                placeholder = enabled(properties.find('w:showingPlcHdr', NS))
                text = '' if placeholder else content_text(content)
                date_control = properties.find('w:date', NS)
                combo = properties.find('w:comboBox', NS)
                if combo is None:
                    combo = properties.find('w:dropDownList', NS)
                value = values[tag]
                try:
                    if date_control is not None:
                        current = normal_date(text, properties)
                        incoming = '' if value is None else value.date().isoformat() if isinstance(value, datetime) else value.isoformat() if isinstance(value, date) else date.fromisoformat(value).isoformat()
                        fmt_node = date_control.find('w:dateFormat', NS)
                        pattern = fmt_node.get(q('val')) if fmt_node is not None else None
                        if pattern not in DATE_FORMATS:
                            raise TrackingSdtError('Format de date non pris en charge.')
                        rendered = date.fromisoformat(incoming).strftime(DATE_FORMATS[pattern]) if incoming else ''
                    elif isinstance(value, bool):
                        current = text.casefold() if text.casefold() in ('oui', 'non') else text
                        incoming = rendered = 'oui' if value else 'non'
                    else:
                        current = text
                        incoming = rendered = '' if value is None else str(value)
                    selected = None
                    if combo is not None and rendered:
                        selected = next((item for item in combo.findall('w:listItem', NS)
                            if item.get(q('displayText'), item.get(q('value'), '')).casefold() == rendered.casefold()), None)
                        if selected is None:
                            raise TrackingSdtError('Valeur absente des choix Word.')
                        rendered = selected.get(q('displayText'), selected.get(q('value'), rendered))
                except (ValueError, TypeError):
                    events.append({**event, 'status': 'invalid_value'})
                    continue
                if ((previous and previous.get('manual'))
                        or (previous and current != previous.get('last_injected'))
                        or (not previous and bool(current))):
                    state[key] = {**(previous or {'tag': tag}), 'manual': True}
                    events.append({**event, 'status': 'manual_preserved'})
                    continue
                label = content_text(content) if placeholder else placeholder_label(archive, properties, previous, date_control)
                state[key] = {'tag': tag, 'manual': False, 'last_injected': incoming, 'placeholder_text': label}
                if not incoming:
                    if not placeholder:
                        write_text(control, label)
                        etree.SubElement(properties, q('showingPlcHdr'))
                        if date_control is not None:
                            date_control.attrib.pop(q('fullDate'), None)
                        if combo is not None:
                            combo.attrib.pop(q('lastValue'), None)
                        modified.add(part)
                    events.append({**event, 'status': 'unchanged' if placeholder else 'injected'})
                    continue
                if current == incoming:

                    if previous and incoming and black_text(control):
                        modified.add(part)
                    events.append({**event, 'status': 'unchanged'})
                    continue
                write_text(control, rendered)
                marker = properties.find('w:showingPlcHdr', NS)
                if marker is not None:
                    properties.remove(marker)
                if date_control is not None:
                    if incoming:
                        date_control.set(q('fullDate'), incoming + 'T00:00:00Z')
                    else:
                        date_control.attrib.pop(q('fullDate'), None)
                if combo is not None:
                    combo.attrib.pop(q('lastValue'), None)
                    if selected is not None:
                        combo.set(q('lastValue'), selected.get(q('value'), rendered))
                modified.add(part)
                events.append({**event, 'status': 'injected'})
        events.extend({'occurrence': key, 'tag': old['tag'], 'status': 'missing_control'}
                      for key, old in state.items() if key not in seen)
        if not modified:
            return SdtPlan(data, state, events)
        output = BytesIO()
        with ZipFile(output, 'w') as destination:
            for info in archive.infolist():
                content = etree.tostring(trees[info.filename], xml_declaration=True, encoding='UTF-8', standalone=True) if info.filename in modified else archive.read(info.filename)
                destination.writestr(info, content)
        result = output.getvalue()
        checked, _ = read_package(result)
        checked.close()
        return SdtPlan(result, state, events)
