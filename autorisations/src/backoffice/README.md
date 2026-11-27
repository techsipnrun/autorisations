# Journaux du back-office

`logs/backoffice.log` contient uniquement les avertissements et erreurs
(WARNING, ERROR, CRITICAL). Il est disponible dans
`/gestion_logs/?type=BACKOFFICE`. Aucun succes ni chargement normal n'est trace.

Le middleware `BackOfficeLoggingMiddleware` associe a chaque requete sa rubrique
du menu, son chemin et l'utilisateur disponible (nom de connexion et identifiant).
Les filtres utilisent un ContextVar pour isoler les requetes concurrentes.
Les POST et les parametres de requete ne sont pas journalises. Les reponses
en erreur sont tracees avec leur statut et leur message JSON `erreur`/`error`
s'il existe ; les exceptions non gerees conservent leur traceback.
Une erreur deja tracee ne produit pas une deuxieme ligne generique de meme
niveau pour la reponse HTTP.

Dans les nouveaux modules, utiliser `logging.getLogger(__name__)`. Les modules
du package `backoffice` heritent du routage. Pendant une requete du back-office,
les erreurs des loggers applicatifs deja configures sont egalement recopiees
dans ce journal avec le meme contexte. Leurs journaux habituels sont conserves.
Pour un nouvel onglet avec une nouvelle famille d'URLs, ajouter son libelle dans
`backoffice.logging.rubrique`. Un fragment `#...` n'est pas transmis au serveur :
la rubrique est identifiee depuis la route de l'API appelee.

Le fichier est cree au demarrage de Django. Redemarrer Django apres deploiement
de cette configuration. Aucun script SQL n'est necessaire. Les erreurs uniquement
JavaScript dans le navigateur ne sont pas remontees par ce mecanisme serveur.
