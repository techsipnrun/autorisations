"""Services ranges par domaine, anciens imports conserves pour compatibilite."""
from pathlib import Path

# Les anciens noms (services.tracking_worker, etc.) restent importables sans
# charger tous les services au demarrage ni dupliquer leurs modules/etats.
__path__.append(str(Path(__file__).with_name('_compat')))
