"""Analyse SDT dans le catalogue de templates existant, sans rendu docxtpl."""
from dataclasses import dataclass, field

from document_generation.services.templates.analyzer import AnalysisReport
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES
from document_generation.services.templates.template_path import read_template_bytes, TemplatePathError
from document_generation.services.tracking.configuration import source_type
from document_generation.services.tracking.sdt import read_package, NS, q, TAG, DATE_FORMATS, TrackingSdtError, unsupported_content, SIGNATURE_TAGS, SIGNATURE_DATE_TAGS, is_group_control


@dataclass
class TrackingReport(AnalysisReport):
    moteur: str = 'sdt'
    controles: list = field(default_factory=list)


def analyze_tracking(template, data=None, *, sources=None):
    report = TrackingReport()
    try:
        archive, trees = read_package(read_template_bytes(template) if data is None else data)
    except (TrackingSdtError, TemplatePathError) as exc:
        report.erreurs.append(str(exc))
        return report
    groups = {}
    with archive:
        for part, tree in trees.items():
            controls = tree.findall('.//w:sdt', NS)
            identities = tree.xpath('//w:sdt/w:sdtPr/w:id/@w:val', namespaces=NS)
            for control in controls:
                props = control.find('w:sdtPr', NS)
                if is_group_control(control, props):
                    continue
                def value(name):
                    node = props.find(f'w:{name}', NS) if props is not None else None
                    return node.get(q('val'), '') if node is not None else ''
                tag, identity, lock = value('tag'), value('id'), value('lock')
                date = props.find('w:date', NS) if props is not None else None
                choices = props.xpath('./w:comboBox/w:listItem/@w:displayText | ./w:dropDownList/w:listItem/@w:displayText', namespaces=NS) if props is not None else []
                kind = 'DATE' if date is not None else 'BOOLEAN' if choices and {c.casefold() for c in choices} == {'oui', 'non'} else 'TEXT'
                if props is not None and props.find('w:picture', NS) is not None:
                    kind = 'IMAGE'
                occurrence = {'partie': part, 'id': identity, 'tag': tag, 'type': kind, 'verrou': lock}
                report.controles.append(occurrence)
                if not TAG.fullmatch(tag):
                    report.erreurs.append(f'Contrôle sans tag valide dans {part}, identifiant {identity or "absent"}.')
                    continue
                entry = groups.setdefault(tag, {'code': tag, 'statut': 'CONNUE', 'erreurs': [], 'occurrences': []})
                entry['occurrences'].append(occurrence)
                if not identity or identities.count(identity) != 1:
                    entry['erreurs'].append('Identifiant Word absent ou dupliqué dans la même partie XML.')
                if lock != 'sdtLocked':
                    entry['erreurs'].append('Le contrôle doit être non supprimable et son contenu modifiable.')
                if unsupported_content(control, props):
                    entry['erreurs'].append('Contenu complexe non pris en charge : le contrôle sera préservé.')
                if date is not None:
                    fmt = date.find('w:dateFormat', NS)
                    if fmt is None or fmt.get(q('val')) not in DATE_FORMATS:
                        entry['erreurs'].append('Choisissez un format de date Word dd/MM/yy ou dd/MM/yyyy.')
                mappings = template.sources_suivi if sources is None else sources
                source = mappings.get(tag) if isinstance(mappings, dict) else None
                if tag in SIGNATURE_TAGS | SIGNATURE_DATE_TAGS:
                    if source != {'origine': 'MANUELLE'}:
                        entry['erreurs'].append('Dans le catalogue des tags, choisissez Saisie manuelle.')
                        entry['statut'] = 'INCONNUE'
                    if tag in SIGNATURE_TAGS and kind != 'IMAGE':
                        entry['erreurs'].append('La signature nécessite un contrôle de contenu Image Word.')
                    if tag in SIGNATURE_DATE_TAGS and kind not in ('DATE', 'TEXT'):
                        entry['erreurs'].append('La date de signature nécessite un contrôle Texte ou Date Word.')
                    if source != {'origine': 'MANUELLE'}:
                        continue
                entry['source_propriete'] = 'formulaire.' + source.get('traitement', '') if isinstance(source, dict) else source
                if source == {'origine': 'MANUELLE'}:
                    entry['source_propriete'] = None
                    entry['origine'] = 'MANUELLE'
                    entry['source_libelle'] = 'Saisie manuelle'
                    continue
                if isinstance(source, dict):
                    entry['origine'] = 'FORMULAIRE'
                    from document_generation.services.sources.form_sources import validate_mapping
                    from django.core.exceptions import ValidationError
                    entry['source_libelle'] = {'localisation':'Localisation du projet', 'secteurs_intersectes':'Secteurs intersectés'}.get(source.get('traitement'), 'Date ou période du formulaire')
                    try:
                        validate_mapping(source)
                    except ValidationError as exc:
                        entry['erreurs'].extend(exc.messages)
                    if kind != 'TEXT':
                        entry['erreurs'].append('Cette information du formulaire nécessite un contrôle Word Texte, pas un contrôle Date ou Oui/Non.')
                    continue
                if source not in AGIDA_PROPERTIES:
                    entry['statut'] = 'INCONNUE'
                    entry['erreurs'].append('Configurez ce tag dans le catalogue des tags du modèle.')
                else:
                    info = AGIDA_PROPERTIES[source]
                    entry['source_libelle'] = info.label
                    if not info.tag_compatible:
                        entry['erreurs'].append('Cette information est réservée aux balises de génération manuelle et ne peut pas alimenter un tag synchronisé.')
                    if kind in ('DATE', 'BOOLEAN') and source_type(source) != kind:
                        entry['erreurs'].append(f'La source {info.label} est incompatible avec le contrôle Word de type {kind}.')
        report.balises = list(groups.values())
        for entry in report.balises:
            entry['erreurs'] = list(dict.fromkeys(entry['erreurs']))
            report.erreurs.extend(f"{entry['code']} : {error}" for error in entry['erreurs'])
        unused = (set(template.sources_suivi or {}) - set(groups)) if sources is None else set()
        if unused:
            report.avertissements.append('Associations sans contrôle dans cette version : ' + ', '.join(sorted(unused)) + '.')
        if not report.controles:
            report.erreurs.append('Aucun contrôle de contenu Word détecté.')
        report.syntaxe_valide = True
        report.analyse_complete = True
    return report
