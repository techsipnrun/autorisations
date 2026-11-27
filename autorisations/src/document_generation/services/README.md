# Organisation des services

Les implementations sont regroupees par responsabilite :

| Dossier | Responsabilite |
| --- | --- |
| `sources/` | Catalogue AGIDA, providers et valeurs connues |
| `templates/` | Lecture, analyse, conditions et verification des modeles |
| `rendering/` | Rendu DOCX, apercus Word/PDF et marqueurs d'apercu |
| `generation/` | Contexte, preparation, validation et enregistrement |
| `files/` | Nommage, NAS, historique, numerotation et integration des actes |
| `tracking/` | Fiches de suivi : controles SDT, file, synchronisation et cycles |

Exemples d'imports a utiliser dans le nouveau code :

```python
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES
from document_generation.services.templates.verification import TemplateVerificationService
from document_generation.services.tracking.worker import TrackingWorker
```

Les anciens imports restent compatibles :
`document_generation.services.tracking_worker` est un alias du module
`document_generation.services.tracking.worker`, et non une copie de ses objets.
Les relais sont regroupes dans `_compat/`, ajoute au chemin de recherche du
package par `services/__init__.py`. Ils chargent leur cible uniquement lorsqu'un
ancien import est utilise. Cette identite preserve aussi les patchs des tests.
Ne pas ajouter de logique metier dans `_compat/`.

Les noms des loggers existants sont volontairement conserves. Aucun changement
de modele, SQL, format de fichier ou comportement metier n'accompagne ce rangement.
