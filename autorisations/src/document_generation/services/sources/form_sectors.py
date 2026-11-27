"""Secteurs intersectes par le GeoJSON du champ Carte choisi."""
import logging
from django.core.exceptions import ValidationError
from shapely import make_valid, force_2d
from autorisations.models.models_instruction import DossierChamp
from instruction.utils.carto_utils import _geojson_to_shapely
from instruction.utils.files_utils import load_geojson
from .form_dates import field_ids
from .form_dates import validate_mapping as validate_dates

logger = logging.getLogger(__name__)
DESCRIPTION = ('Calcule les intersections du GeoJSON du champ Carte avec les secteurs du Parc '
    '(Nord, Sud, Ouest, Est). Plusieurs champs Carte possibles par démarche ; les secteurs sont réunis sans doublons. '
    'Renvoie par exemple Secteur nord, Secteur sud. Sans GeoJSON, sans intersection '
    'ou en cas d’échec du calcul : valeur vide. Un contact avec une limite compte comme intersection.')
SECTORS = ('nord', 'sud', 'ouest', 'est')


def validate_mapping(config):
    if not isinstance(config, dict) or config.get('traitement') != 'secteurs_intersectes':
        raise ValidationError('Configuration de secteurs invalide.')
    validate_dates({**config, 'traitement':'date_periode'})
    if any(field_ids(row['fin_id']) for row in config['correspondances']):
        raise ValidationError('Les cartes doivent être sélectionnées dans la liste des champs Carte.')


def valid_geometry(geojson):
    geom = _geojson_to_shapely(geojson)
    if geom is None or geom.is_empty:
        return None
    geom = force_2d(geom)
    return geom if geom.is_valid else make_valid(geom)


def intersected_sectors(geojson):
    if not geojson:
        return None
    try:
        geom = valid_geometry(geojson)
        if geom is None or geom.is_empty:
            return None
        layer = load_geojson('instruction/static/instruction/carto/perimetre_secteur.geojson')
        if not layer or not layer.get('features'):
            raise ValueError('Couche des secteurs indisponible.')
        hits = set()
        found = set()
        for feature in layer['features']:
            sector = str(feature.get('properties', {}).get('secteur', '')).strip().casefold()
            if sector not in SECTORS:
                continue
            sector_geom = valid_geometry(feature.get('geometry'))
            if sector_geom is None or sector_geom.is_empty:
                raise ValueError('Geometrie de secteur absente.')
            found.add(sector)
            if geom.intersects(sector_geom):
                hits.add(sector)
        if found != set(SECTORS):
            raise ValueError('Couche des secteurs incomplete.')
        return ', '.join('Secteur ' + sector for sector in SECTORS if sector in hits) or None
    except Exception:
        logger.warning('Calcul des secteurs intersectes impossible ; valeur vide.', exc_info=True)
        return None


def resolve_sectors(dossier, config):
    validate_mapping(config)
    mapping = next((m for m in config['correspondances'] if m['demarche_id'] == dossier.id_demarche_id), None)
    if mapping is None:
        return None
    ids = field_ids(mapping['debut_id'])
    rows = DossierChamp.objects.filter(id_dossier=dossier,
        id_champ_id__in=ids).order_by('id_champ_id', '-date_saisie', '-pk').values_list('id_champ_id', 'geometrie')
    latest = {}
    for field_id, geojson in rows:
        if field_id not in latest:
            latest[field_id] = geojson
    sectors = {}
    for field_id in ids:
        result = intersected_sectors(latest.get(field_id))
        if result:
            for sector in result.split(', '):
                sectors.setdefault(sector, None)
    return ', '.join(sectors) or None
