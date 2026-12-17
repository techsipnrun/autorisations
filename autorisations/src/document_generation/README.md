## Organisation du code

Les services sont regroupes par responsabilite dans `sources/`, `templates/`,
`rendering/`, `generation/`, `files/` et `tracking/`.
Voir [le guide des services](services/README.md) pour les chemins et imports.
Les anciens imports restent compatibles via `services/_compat/`.

### Tag formulaire Date ou periode

Apres installation SQL 0039, 0040 puis des droits 0099, creer manuellement le tag
`form.dates_du_projet` dans le catalogue Tags. Choisir « Information du formulaire ».
Le seul resultat formulaire disponible est « Date ou periode » : par demarche,
selectionner un champ Date/Date et heure et eventuellement un second champ de fin.
Choisir ensuite "Date ou periode de l'activite" dans Information du formulaire.
Toutes les demarches sont affichees par defaut. Les deux menus multichoix
regroupent les champs par demarche, avec cases a cocher et filtre Date / Date et heure.
Les menus sont repliables ; les dates de fin sans debut associe sont desactivees.
Plusieurs champs de debut et de fin sont possibles par demarche : le minimum
des dates de debut et le maximum des dates de fin renseignes sont retenus.
Les reponses vides sont ignorees ; si les deux bornes sont le meme jour, une
seule date est affichee. Les anciens snapshots a champ unique restent lisibles. Le filtre de demarches
conserve les correspondances deja selectionnees. Aucun tag n'est cree par le script SQL.

Dans Word, utiliser un controle de contenu **Texte**, pas un controle Date,
car le resultat peut contenir une periode. Exemples : `12/06/26` ou
`12/06/26 - 14/06/26`. Meme jour : une seule date. Seule une date renseignee :
une date. Sans correspondance de demarche ou sans reponse : vide. La derniere
reponse de chaque champ est retenue ; une reponse effacee n'est pas remplacee
par une ancienne. Les heures avec fuseau sont converties dans celui de
l'application, les heures naives sont considerees locales, puis les heures
ne sont pas affichees. Une fin anterieure au debut ou une valeur invalide est
signalee sans injection vide ni ecrasement du Word.

Les correspondances sont figees dans `template_snapshot.sources` a la creation
de chaque fiche, comme les sources AGIDA. Une modification du catalogue ne
reconfigure donc pas les fiches existantes : les nouvelles fiches utiliseront
les nouvelles correspondances. Les saisies manuelles Word restent prioritaires.

### Informations AGIDA supplementaires

Le catalogue commun des balises et des tags propose :

- `beneficiaire.identite` : raison sociale, puis organisation, puis NOM Prenom ;
  vide si aucune information n'est renseignee.
- `dossier.nom_parlant` : uniquement `nom_dossier_plus_parlant`, sans repli.
- `demarche.delai_minimal_instruction` : `delais_jours_instruction` de la
  demarche du dossier ; valeur entiere, nulle si absente (0 reste 0).

Les descriptions des deux menus proviennent du meme catalogue. Toutes les
informations AGIDA sont compatibles avec les tags, sauf `document.numero`,
qui necessite une reservation propre a une generation manuelle. Cette exception
est declaree par `AgidaProperty.tag_compatible` et verifiee cote serveur.
Une modification de la demarche met les fiches existantes concernees en attente.

`dossier.valide_avant_signature` renvoie True (affiche Oui) ou None (vide),
jamais False. La source verifie l'etape courante et la derniere action parmi
validation avant signature, passage/repassage en instruction et demande de
validation. Les etapes ulterieures reconnues sont la relecture qualite,
l'attente de signature, l'acte a envoyer, la publication RAA et les etapes
d'archivage. Un raccourci vers ces etapes sans validation du parcours courant
ne suffit pas. Une validation avant demande d'avis ne compte pas.

Les informations CESC sont communes aux balises et tags :
`date.dernier_avis_cesc`, `avis.cesc` et `avis.reponse_cesc`.
Elles ne prennent en compte que les avis envoyes, lies directement au dossier
ou via DossierAvis. L'expert doit etre externe et son contact doit porter le
nom complet du Conseil economique social et culturel ou le sigle CESC dans sa
raison sociale ou son organisation (accents, casse et ponctuation neutralises).
La date CESC est la derniere `date_demande_avis` disponible ; la colonne
`date_transmission_cs`, specifique au CS, n'est pas utilisee pour le CESC.
Sans date disponible, les informations de date CS et CESC sont vides.
La reponse CESC est celle du dernier avis avec reponse reconnue, trie par date
de reponse, a defaut de demande, puis identifiant. Un avis sans reponse ne masque
pas une reponse exploitable plus ancienne. Sans avis CESC, le booleen vaut Non,
et la date et la reponse restent vides. Aucun script SQL n'est necessaire.

# Configuration des obligations et du catalogue AGIDA

Les valeurs connues AGIDA/formulaire sont résolues à chaque requête. Les dates
de type `DATE` restent typées : ISO dans les champs HTML et français à l'affichage.
Les brouillons version 2 distinguent, par balise, une valeur héritée (`auto`) et
une correction (`manual`). À chaque arrivée, une valeur héritée ou vide reprend
la source actuelle ; une correction non vide est conservée. Rétablir la valeur
par défaut remet la balise en mode automatique. Les valeurs `False` et `0` ne
sont pas considérées comme vides. L'indicateur est conservé dans la session et
le stockage local du navigateur, sans modifier les données sources du dossier.
Pour les anciens brouillons sans provenance, les valeurs non vides des blocs
édités sont conservées par prudence ; cette origine ne peut pas être reconstituée
avec certitude. Aucun changement de schéma BDD n'est nécessaire.

Après exécution manuelle de `0030_obligation_par_template.sql`, le caractère
obligatoire se règle dans la fiche du template, sur chaque balise, avec la case
**Obligatoire dans ce template**. Le choix est enregistré immédiatement.
Une même information AGIDA peut être obligatoire dans un modèle et facultative
dans un autre. La définition globale et les valeurs d'un autre template ne sont
pas modifiées. Les réanalyses conservent ces règles pour les codes toujours présents.
Un nouveau code est facultatif par défaut ; `document.numero` reste obligatoire.

Le script reprend les obligations globales existantes dans les associations,
y compris les balises identifiées dans les rapports partiels. L'ancienne colonne
`generation.balise.required` est conservée pour compatibilité et n'est plus une
configuration utilisée par la génération. Les copies en mémoire des balises
reçoivent la règle du template avant toute validation, formulaire ou aperçu.

Pour ajouter une nouvelle **information AGIDA** :

1. Écrire une fonction dans `services/sources/providers.py`, recevant un
   `ResolutionSource`. Elle lit uniquement les données du dossier concerné,
   retourne `None` si la valeur est absente et signale les identités ambiguës.
   Les lectures réutilisables peuvent être mises en cache sur ce `ResolutionSource`,
   jamais globalement entre dossiers.
2. Importer cette fonction dans `services/sources/catalogue_sources.py` et ajouter une
   seule entrée dans `AGIDA_PROPERTIES`, avec un identifiant technique stable,
   un libellé, une description des règles de repli, une catégorie et la fonction.
   Les catégories actuelles sont Année, Date, Dossier, Document et Pétitionnaire.
   `AVAILABLE_PROPERTIES`, les libellés, les aides et les catégories sont dérivés
   automatiquement : ne pas les modifier séparément. `KNOWN_PROVIDERS` reste
   réservé aux anciennes sources implicites ; inutile de l'étendre pour ce parcours.
3. Tester les valeurs présentes, absentes, les replis et les éventuelles ambiguïtés,
   ainsi que l'isolation entre dossiers. Vérifier le test de complétude du catalogue.
4. Redémarrer/recharger l'application, créer la balise dans le back-office,
   choisir **Connue AGIDA** et la nouvelle information, puis actualiser l'analyse
   du template. Régler son obligation dans chaque template.

Exemple de définition (la fonction doit être implémentée et importée) :

```python
'dossier.reference_externe': AgidaProperty(
    'Référence externe du dossier',
    'Référence externe enregistrée dans AGIDA ; vide si absente.',
    'Dossier', dossier_reference_externe,
),
```

L'ajout d'une information basée sur des champs existants ne nécessite pas de SQL.
Une information AGIDA ne peut être attribuée qu'à une seule définition de balise,
réutilisable par plusieurs templates. Ne pas renommer son identifiant technique
sans migrer les configurations qui le référencent.

# Accès depuis le dossier

Pour préparer une base de production, suivre exclusivement
[l'ordre de déploiement SQL](../../../sql/generation_doc/README.md).
Les anciens scripts de données de démonstration ont été supprimés : les
templates et les balises sont désormais configurés manuellement par environnement.
La préparation SQL ne lève pas les restrictions dev du code applicatif.

Sur la fiche d'un template, le tableau des balises présente leur source, type,
caractère obligatoire et leur réutilisation dans les autres templates. Le lien
dépliable **Partagée avec X autres templates** liste les fiches concernées et
rappelle qu'un sens métier différent exige un autre code dans le Word.
La fiche d'édition d'une balise AGIDA partagée indique l'impact sur les templates
qui l'utilisent. Les usages reposent sur la dernière analyse des Word.

Après exécution manuelle de `sql/generation_doc/0021_perimetre_balises.sql`, seules
les balises **AGIDA** sont partagées. Les balises **Formulaire** et **Saisie
instructeur** doivent être configurées pour chaque template, avec un template
de rattachement obligatoire. Un code identique peut alors désigner des sources
et règles différentes dans deux templates. L'analyse d'un Word ignore les
définitions locales des autres templates ; une balise non configurée pour ce
template reste inconnue. Un conflit de code avec AGIDA globale est refusé,
sans priorité implicite. Les définitions locales déjà partagées sont dupliquées
par la migration, sources comprises ; les définitions sans usage sont conservées
désactivées jusqu'à rattachement. Les anciens snapshots restent intacts.

## Templates sans code technique

Exécuter manuellement en **BDD dev**, après 0019,
`sql/generation_doc/0020_suppression_code_template.sql`. Le champ Code du template
est supprimé du modèle Django, du back-office et de l'admin. Les relations et
URLs utilisent toujours l'ID ; la génération définitive utilise le nom de
fichier configuré. Le téléchargement DOCX de test utilise le nom du template.
Les nouveaux snapshots enregistrent l'ID et le nom ; les anciens snapshots
JSON restent inchangés pour préserver l'historique. Les **codes des balises**
restent indispensables et ne sont pas modifiés.

## Fichiers d'actes générés à réparer (dev)

Le menu **Générer** indique le nombre de fichiers générés numérotés d'actes
introuvables pour ce dossier. La nature de la réservation fait foi ; les avis
d'instance, fichiers sans réservation et documents rédigés manuellement ne sont
pas comptés. Le contrôle lit le NAS sans modifier les fichiers ou la BDD.

Avant **Faire valider le projet d'acte**, **Faire valider le projet d'avis CS**
(qui sélectionne un projet d'acte) et **Raccourci SPPN — Acte prêt à la signature**,
les formulaires restent désactivés si un fichier est absent ou si la vérification
est impossible. Le lien **Réparer les fichiers générés** ouvre directement
l'historique. Réassocier le fichier ou supprimer sa génération de l'historique
permet de lever le blocage ; le numéro réservé reste consommé. Les actes
numérotés restent affichés même au-delà des 50 générations récentes, afin de
pouvoir réparer un ancien fichier bloquant.

Un NAS inaccessible affiche « Vérification impossible », jamais un faux nombre
de fichiers manquants. Une nouvelle vérification est faite côté serveur avant
les mutations du circuit, même si le formulaire avait été débloqué à l'écran.
Les autres changements d'étape et la production restent inchangés.

À la sélection d'un fichier généré numéroté dans Work, la nature est comparée
à celle de sa réservation dès que fichier et nature ont été sélectionnés. Une
incompatibilité bloque la confirmation, y compris côté serveur. Un fichier
compatible affiche provenance et numéro et masque le choix d'un numéro partagé.
Les fichiers non reconnus ou sans réservation conservent le parcours manuel.

À la confirmation des trois parcours ci-dessus, le même Document reçoit nature,
format et statut du circuit, en conservant le numéro réservé. L'écriture est
contrôlée et transactionnelle, sans appeler le compteur ni `Document.save()`
lors du changement de nature. Aucun Word n'est modifié ou déplacé. Le lien au
dossier et l'historique de génération sont conservés. Une incohérence de numéro,
un numéro déjà utilisé par un autre projet/acte au même emplacement ou un document en diffusion
bloquent cette intégration ; aucun nouveau numéro n'est attribué en remplacement.

Après exécution manuelle en BDD dev de
`sql/generation_doc/0018_versions_numerotees_fichiers_generes.sql`, plusieurs
versions de nature **Fichier généré** peuvent porter le même numéro dans un
même emplacement. En revanche, un seul acte de cette nature et de ce numéro
peut être déclaré dans le circuit à cet emplacement. Après exécution manuelle
de `sql/generation_doc/0019_remplacement_projet_genere.sql`, sélectionner une
autre version propose une case de confirmation nommant le projet précédent.
Sans cette confirmation, le changement d'étape est refusé côté serveur.

Le projet précédent doit être généré, appartenir au même dossier et avoir un
statut vide après retour en instruction. Les projets encore dans le circuit,
diffusés/publiés, manuels, partagés ou utilisés comme référence d'un autre acte
ne sont pas remplacés automatiquement. La nouvelle version reprend nature,
statut et numéro dans le circuit ; l'ancienne redevient **Fichier généré**, avec
le même numéro et sans statut. Les deux fichiers et liens d'historique restent
conservés. La date, l'utilisateur et les deux versions sont journalisés dans
`circuit_events` sur les deux générations, sans modifier les snapshots. Tout
échec annule les écritures de ce remplacement. L'historique indique quelle
version remplace l'autre.

Le partage entre emplacements différents est autorisé : le dossier destinataire
choisit le numéro via **Récupérer un existant**, et le dossier source conserve
son numéro initial. L'ordre d'entrée dans le circuit des deux dossiers ne bloque
pas ce partage. Dans tous les cas, le numéro provient de la réservation validée
en BDD, sans saisie libre ni appel au compteur lors de l'intégration.

Le retour en instruction conserve désormais les actes liés à une génération et
leur numéro, et réinitialise le statut des documents non envoyés. Ces Documents
sont exclus de la suppression historique des projets manuels. Les générations
numérotées dont le fichier est absent ressortent en orange dans l'historique,
avec le numéro et la mention **À réparer**.

## Numéro réservé ou récupéré et nom du fichier

La page ne demande plus de validation intermédiaire : les boutons **Générer le
fichier** et **Actualiser l’aperçu** s'activent lorsque les contrôles du formulaire
sont satisfaits (champs requis, types, listes et numéro attribué si nécessaire).
Chaque action reconstruit et valide entièrement le contexte côté serveur avant
de générer le DOCX ou le PDF. Les contrôles du navigateur ne remplacent pas cette
validation métier.

Le brouillon conserve les saisies et le nom personnalisé tant que la configuration
du nom du template reste identique. Si elle change dans le back-office, une
actualisation reprend le nouveau nom configuré et conserve les autres saisies.

Les saisies du brouillon sont propres à la session de l'utilisateur et à l'URL
du dossier/template (les variantes de paramètres d'URL ont leurs brouillons
distincts). Elles sont conservées après soumission, pour cinq URLs au maximum.
Avec le moteur Django par défaut, ces sessions sont stockées en BDD dans
`django_session`, séparément des snapshots définitifs de génération.
Le numéro n'est jamais repris automatiquement à une nouvelle ouverture ou une
actualisation. Seul le retour immédiat d'un aperçu ou d'une erreur conserve la
sélection pour poursuivre la préparation. Une génération réussie la retire ;
réutiliser le numéro exige ensuite **Récupérer un existant**. La réservation
reste enregistrée en BDD pour la traçabilité et n'est pas réattribuée.

Exécuter manuellement **en BDD dev**, après 0016,
`sql/generation_doc/0017_numeros_documents.sql` avant de tester cette fonctionnalité
ou la création classique d'un acte en dev. Ce script n'est jamais exécuté par l'application.

La nature facultative du template détermine la série de numérotation. Le Document
créé conserve toujours la nature **Fichier généré** et reçoit uniquement le numéro
choisi. Aucun circuit de signature n'est déclenché.

Dans **Informations déjà connues**, **Générer le numéro** demande confirmation
puis réserve un numéro côté serveur. Ouvrir la page ne réserve rien.
**Récupérer le numéro** propose les numéros de la même nature pour le dossier
et les dossiers de son ensemble lié auxquels l'utilisateur a accès. Il réutilise
le numéro sélectionné sans incrémenter le compteur. Une nature à numérotation
manuelle permet la récupération, mais pas la réservation automatique.

Pour les actes, les créations classiques en dev et les réservations partagent
un compteur PostgreSQL verrouillé par nature et année. Le format existant est
conservé ; un compteur sans antécédent commence à 1000. Pour **Avis Instance**,
le numéro réservé est l'identifiant entier issu de la séquence existante des avis.
Une réservation abandonnée reste consommée. Le fonctionnement de production
n'est pas modifié.

La balise système `{{ document.numero }}` est protégée : elle ne peut pas être
renseignée avec le crayon ni remplacée par une valeur envoyée par le navigateur.
La réservation est liée au dossier, au template, à sa nature et à l'utilisateur.
La génération contrôle ces liens et conserve la référence dans son historique.

Le back-office propose la chip **Numéro du document** pour le nom du fichier.
La page de génération affiche le nom et permet de le modifier pour la préparation
en cours. Une variable sans numéro reste en attente ; il faut générer ou récupérer
le numéro avant de produire le fichier. Le serveur recalcule et valide le nom.
Plusieurs versions peuvent partager le numéro ; les collisions de fichiers
continuent à ajouter `_2`, `_3`, etc. sans changer ce numéro.

Dans **Back-office → Documents → Templates**, **Ajouter un template** ouvre
le formulaire de création (URL `#documents/templates/nouveau`). Il reprend
les champs et chips de l'édition : nom, chemin du Word existant sous
`Templates/`, démarches, activation, destination et nom du fichier généré.
La **Nature (facultative)** peut rester sur `---`. Enregistrer crée le template
et lance son analyse ; les erreurs du Word sont affichées dans son rapport.
Annuler revient au catalogue sans créer de ligne. Aucun nouveau script SQL
n'est nécessaire après 0016 et aucun fichier Word n'est téléversé par ce formulaire.

La nature du template est facultative après exécution manuelle en BDD dev de
`sql/generation_doc/0016_template_nature_facultative.sql`. Le choix `---` du
back-office permet de la laisser vide ; cela ne rend pas la configuration
incomplète. La nature du Document produit reste « Fichier généré ».

## Fichiers de l'historique : vérification et correction

Exécuter manuellement en **BDD dev** `sql/generation_doc/0015_corrections_fichiers_generes.sql`
après 0014. Aucune exécution automatique. Le script ajoute le journal JSON
`file_corrections`, sans modifier les snapshots du contexte et du template.

Après affichage de la page, une requête vérifie les fichiers de l'historique,
en regroupant les lectures par destination NAS : coche verte si trouvé,
croix rouge si absent, état gris si le NAS ou le chemin ne peut être vérifié.
Le téléchargement se fait via l'icône à côté du nom du fichier.

Pour un fichier absent uniquement :
- **Retrouver le fichier** ouvre un dialogue proposant les `.docx` de l'ancien
  emplacement et de la destination actuelle du template. Le serveur contrôle
  de nouveau l'absence de l'ancien fichier, le dossier, le nom et les droits.
  Aucun fichier n'est déplacé ou modifié. Un document utilisé ailleurs dans
  AGIDA ne peut pas être réassocié via cette interface.
- **Supprimer de l'historique** demande confirmation puis supprime la génération
  et son rattachement au dossier, ainsi que le Document s'il n'a aucune autre
  utilisation. Aucun fichier NAS n'est supprimé. Une vérification impossible
  interdit cette action pour ne pas confondre une panne NAS et un fichier absent.

Une réassociation conserve ancien/nouveau nom et chemin, auteur, date et
empreinte SHA-256 du fichier choisi. Le contexte et les empreintes de génération
restent inchangés. Si le contenu diffère du Word initial, un message le signale.
Toutes les mutations sont des POST protégés par CSRF, limités au dossier autorisé
et à l'environnement dev. Elles n'alimentent pas une nouvelle génération.

## Catalogue configurable des balises

Le type **Liste répétable (texte)** (`LIST`) permet de saisir plusieurs textes avec
ajout et suppression de lignes. Exécuter manuellement le script dev
`sql/generation_doc/0013_balise_liste_repetable.sql` avant de l'utiliser.
Ce script ne crée aucune balise. Pour la boucle ajoutée à
`Templates/TEST/test_generation.docx`, créer dans le back-office : code `projet.noms`,
origine Saisie instructeur, type Liste répétable (texte), libellé Noms et libellé
d'un élément Nom. L'option Obligatoire impose au moins un texte renseigné ; sinon
la liste peut être vide. Les lignes blanches sont ignorées. Limites : 100 lignes,
500 caractères par ligne. Le contexte contient une liste Python de chaînes,
ou `[]` si elle est vide, utilisable par `{%p for nom in projet.noms %}`.
L'alias local `nom` n'est pas une balise à créer au catalogue.
Les listes de blocs à plusieurs champs ne sont pas gérées dans cette première version.

Après exécution manuelle en BDD dev de `sql/generation_doc/0012_configuration_balises.sql`,
Documents → Balises permet de créer et modifier les définitions du catalogue.
La fiche règle libellé, origine, type, obligatoire, aide pour la saisie instructeur et
activation. Le code est fixe après création afin de ne pas casser les Word existants.

Trois origines sont proposées : information AGIDA choisie dans une liste contrôlée,
champ de formulaire identifié par démarche et champ, ou saisie instructeur.

Pour une source de formulaire, le back-office contrôle la compatibilité du type
de champ avec celui de la balise avant l'enregistrement. Une date avec heure ne
peut pas alimenter une balise `DATE` (date seule) : utiliser `TEXT` pour conserver
la réponse complète, ou choisir un champ de date seule. Les incompatibilités
des configurations existantes sont également signalées lors de l'analyse du modèle.

Les champs de génération suivent les conditions `if` du Word : `and`, `or`,
`not`, branches `elif`/`else`, imbrications et comparaisons simples. Une balise
utilisée hors condition reste visible ; plusieurs utilisations conditionnelles
sont réunies par un « ou ». La règle s'applique aussi aux questions qui pilotent
une condition imbriquée. Les saisies sont conservées dans le navigateur lors du
masquage. Un champ masqué ne participe ni aux obligations, ni à la validation de
son type, ni aux marqueurs manquants de l'aperçu. Le serveur recalcule ces règles
depuis le modèle analysé et les valeurs typées, sans faire confiance au masquage HTML.
Les expressions non prises en charge (filtres, variables locales de boucle,
comparaisons de dates/listes) conservent leurs champs visibles et produisent un
avertissement dans l'analyse du modèle. Aucun changement BDD n'est nécessaire.
Le mode CONNUE / A_RENSEIGNER est déduit de l'origine. Une même balise peut utiliser
un champ différent dans chaque démarche ; une seule source est autorisée par
démarche. Aucune expression Python, SQL ou accès arbitraire aux attributs n'est
interprété. Les champs sont reliés par identifiant, pas par leur libellé.

Les types de cette version sont TEXT, TEXTAREA, INTEGER, DECIMAL, DATE et BOOLEAN.
Les réponses sont converties dans le type déclaré ; une valeur incohérente donne
une erreur explicite. Zéro et False restent des valeurs renseignées. Une réponse
absente est demandée à l'instructeur si la balise est obligatoire ; sinon elle peut rester vide.
Le réglage `allow_blank` n'est plus proposé : la colonne est conservée pour
compatibilité et synchronisée à l'inverse de `required` lors des enregistrements,
mais le moteur utilise uniquement `required`, y compris pour les anciennes fiches.
Le catalogue permet de filtrer les balises actives et inactives. Commune est une
source de formulaire et n'est plus proposée dans le menu des informations AGIDA.
Depuis « Configurer cette balise », le retour mène au template d'origine.
Le moteur continue de prendre en charge les anciens providers et les Word existants.

Le rapport d'analyse propose « Configurer cette balise » pour un code inconnu.
Après enregistrement, les rapports des templates utilisant ce code sont invalidés
puis réanalysés. Si une lecture NAS échoue, la balise reste enregistrée et une
alerte signale le template à revérifier. `TemplateBalise` n'est jamais éditée à la main.
L'écran conserve sa fiche dans une URL `#documents/balises/<id>`.

Les routes sont réservées aux administrateurs en dev, avec POST protégé par CSRF.
Les tests utilisent des bases et NAS simulés ; aucun script SQL n'a été exécuté.

La sélection d'une démarche ou d'un template affiche la même modale de chargement
que les actions du formulaire, même avant le premier template sélectionné. Les
menus se placent côte à côte si leur largeur le permet, puis sur deux lignes sur
écran étroit. Les messages de génération occupent la largeur sous les deux boutons.

Le Word `Templates/TEST/test_generation.docx` a été enrichi avec une condition
sur `dossier.commune`, une boucle sur trois textes fixes et des textes en couleur.
Son original a été conservé dans une sauvegarde `.bak` sur le NAS dev.
Créer manuellement la balise `dossier.commune`, source Formulaire, et lui associer
le champ Commune de la démarche de test dans le back-office. Les
contrôles Jinja et les variables locales d'une boucle ne sont pas des entrées
du catalogue ; une nouvelle donnée dynamique doit, elle, y être déclarée.

En dev, l'icône « Générer un fichier » de l'en-tête du dossier ouvre
`/document-generation/dossier/<numero>/`. La navbar, la timeline latérale et la
mini-timeline sont conservées. Le breadcrumb ajoute « Génération de fichier ».

La démarche du dossier est présélectionnée. Le choix d'une autre démarche sert
uniquement à filtrer les modèles ; il ne modifie pas le dossier. Le menu propose
les modèles actifs, à configuration complète et dont le dernier rapport d'analyse
est valide, associés à cette démarche ou globaux. Après sélection, le Word est
relu et analysé avant d'afficher le formulaire commun et l'aperçu PDF.

Un changement de démarche ou de template demande confirmation si des saisies
sont en cours. Les droits sur le dossier s'appliquent à la page et à l'aperçu.
Aucun SQL supplémentaire n'est requis ; aucun enregistrement Document n'est créé.
L'ancienne URL de test avec `/template/<id>/` reste disponible en dev.

## Générer le fichier sur le NAS dev

Après validation du contexte, « Générer le fichier » rend le Word et l'enregistre
selon la destination et le nom configurés dans le back-office. Le message de
confirmation indique le nom réel et le dossier NAS. Le service `services.output`
est strictement limité à `.env.dev`, refuse les racines communes avec la production,
les remontées de dossier et les liens de redirection. Il crée les sous-dossiers
manquants puis ouvre le fichier en mode exclusif `xb` : les collisions donnent
`_2`, `_3`, etc., y compris lors de générations simultanées. Un échec supprime
uniquement le fichier partiel créé par cette tentative. Le template source reste
inchangé. Aucune ligne Document ni historique n'est créé en BDD à cette étape.

« Actualiser l’aperçu » se trouve en haut à droite du panneau PDF et soumet le
même formulaire. Les trois actions affichent une modale plein écran avec un GIF,
bloquent les interactions et transmettent la position de scroll pour la restaurer
au retour, y compris en cas d'erreur. Le résultat de génération est affiché sous
« Générer le fichier ». Les collisions reconnaissent aussi le statut SMB
`STATUS_OBJECT_NAME_COLLISION`/`EEXIST` : `SMBOSError` n'est pas une sous-classe
de `FileExistsError`. Les refus d'accès ne sont pas traités comme des doublons.
L'aperçu reste temporaire et sa purge n'est pas modifiée.
Les tests NAS sont simulés : aucune écriture NAS réelle n'est faite par les tests.

# Contexte normalisé — étape 2

Depuis du code Django en dev, avec une instance `Dossier` enregistrée :

```python
from document_generation.services.context import DocumentContextBuilder

context = DocumentContextBuilder().build(dossier)
# {"dossier": {"numero": 30769307, "nom": "..."},
#  "beneficiaire": {"nom": "DUPONT", "prenom": "Jean", "nom_complet": "Jean DUPONT"}}

# Résolution ciblée : aucune lecture des contacts ici.
context = DocumentContextBuilder().build(dossier, codes=["dossier.numero", "dossier.nom"])
```

Le service ne charge pas lui-même le dossier et ne réalise aucune écriture.
Le nom du dossier provient de `nom_dossier`. Les textes sont débarrassés des
espaces périphériques, sans imposer de casse ; un texte absent ou vide vaut
`None`. Le numéro reste un entier. Le nom complet combine le prénom puis le nom,
en conservant la partie présente si l'autre manque. Aucun nom de société n'est
substitué à l'identité personnelle ; les balises de personne morale viendront
séparément si nécessaire.

Le bénéficiaire est lu via les associations existantes, une seule fois par appel
à `build`, uniquement si nécessaire. Un même contact lié plusieurs fois reste un
seul bénéficiaire grâce à `distinct()`. Plusieurs contacts distincts provoquent
`BeneficiaireAmbiguError`. Aucun bénéficiaire donne des valeurs `None`.
Les erreurs techniques ne sont pas transformées en valeurs absentes.

Pour ajouter une balise connue : écrire une fonction dans `services/sources/providers.py`,
l'enregistrer dans `KNOWN_PROVIDERS` et ajouter son entrée au catalogue via l'admin
ou un script SQL dev. Aucune expression Python ni chemin ORM n'est lu de la BDD.
Un code sans provider lève `BaliseNonResolueError`. Le builder ne consulte pas le
catalogue : il résout tous les codes du registre, ou la sélection explicite reçue.
L'exploitation de `actif`, `mode`, `required`, `allow_blank` et du type du catalogue
pour préparer une génération sera une étape distincte.

Créer manuellement les cinq entrées du catalogue dans le back-office avec
leurs sources AGIDA correspondantes ; aucun import de catalogue n'est fourni.

Vérifications isolées, sans BDD réelle ni NAS :

```powershell
# Depuis autorisations/src
python -m tests tests.unit.admin.test_generation_context tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping
```

# Analyse Word — étape 3

`docxtpl==0.20.2` est déclaré dans `requirements.txt`. Le seul template de test
est désormais `Templates/TEST/test_generation.docx` sur le NAS dev ; une copie source est
conservée dans `test_templates/test_generation.docx`. Il s'agit d'un Word de test,
pas d'un document produit par le moteur de génération.

1. Créer manuellement `quantite_prelevement`, source Saisie instructeur, ainsi
   que les balises connues utilisées par le Word avec leurs sources AGIDA.
2. Créer un template dans l'admin, avec une nature existante et le chemin relatif
   `TEST/test_generation.docx`, sans préfixer par `Templates/`.
3. Revenir à la liste des templates (pas à la fiche du template), cocher la case
   à gauche du template, choisir **Vérifier le modèle (lecture seule)** dans le
   menu **Action** (désormais « Vérifier le modèle et synchroniser ses balises »), puis cliquer sur **Envoyer**. Le rapport apparaît en haut de
   la page après l'exécution.

Résultat attendu :

```text
beneficiaire.nom_complet    A_RENSEIGNER (à configurer localement)
dossier.numero             CONNUE
quantite_prelevement        A_RENSEIGNER
toto.foo                   INCONNUE
```

Les anciennes sources AGIDA expérimentales `dossier.commune`,
`beneficiaire.nom_complet` et `beneficiaire.prenom` ont été retirées.
Leur présence dans un Word de test ne crée plus de correspondance automatique :
configurer une balise locale Formulaire ou Saisie instructeur si nécessaire.

Le rapport est volontairement invalide à cause de `toto.foo`. Retirer cette
balise du Word sur le NAS permet de vérifier le cas valide. L'analyseur seul reste
en lecture seule. Depuis l'étape 4, le service de vérification persiste le rapport
et synchronise les balises ; aucun rendu ni conversion PDF.

Depuis du code Django dev :

```python
from document_generation.services.analyzer import TemplateAnalyzer

report = TemplateAnalyzer().analyze(template)
resultat = report.as_dict()  # valide, balises [{code, statut}], erreurs
```

L'analyse ouvre le Word en lecture seule sous `NAS_ROOT` lu explicitement dans
`.env.dev`, puis appelle `get_undeclared_template_variables()`. L'AST Jinja de cet
appel permet de compléter les racines (`dossier`) avec les codes complets
(`dossier.numero`), après la normalisation XML de docxtpl. Corps, tableaux,
en-têtes et pieds de page sont couverts, y compris les balises réparties entre
plusieurs runs Word. Les propriétés du document, commentaires et notes ne font
pas partie du périmètre de cette première analyse.

Les accès statiques, conditions et filtres Jinja standards sont pris en charge.
Les boucles sur séquences littérales sont prises en charge ; les boucles sur
collections dynamiques, macros, affectations, appels, inclusions et accès indexés dynamiques
sont explicitement refusés ; leur prise en charge viendra si le
besoin apparaît. Les balises absentes du catalogue ou inactives et les balises
connues sans provider rendent le rapport invalide. L'analyse vérifie la structure
DOCX et la syntaxe, pas la mise en page ni le comportement d'un futur rendu.

Tests isolés :

```powershell
python -m tests tests.unit.admin.test_generation_analyzer tests.unit.admin.test_generation_context tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping
```

# Back-office et synchronisation — étape 4

Avant de démarrer le code de cette étape, exécuter manuellement en BDD dev
`sql/generation_doc/0006_template_balise_et_verification.sql`. Il ajoute
`generation.template_balise`, les droits applicatifs et les champs de rapport
et d'horodatage du template. Aucune exécution SQL automatique au démarrage.

Dans **Back Office → Documents → Templates**, tous les modèles sont désormais
analysés automatiquement à l'ouverture de la rubrique. Ouvrir une fiche pour
consulter le rapport. Celui-ci affiche l'état de la syntaxe, les nombres
de balises par catégorie, les codes détectés et les erreurs. Le rapport et la date
restent conservés en base après rechargement. La date n'est plus affichée dans
la fiche. La fiche présente les métadonnées ;
leur modification est accessible avec le bouton crayon du bloc « Informations
du modèle », ainsi que dans Django Admin.

La vérification est un POST avec protection CSRF, réservé aux superutilisateurs
en dev. Les routes sont inaccessibles et le menu masqué hors dev.

`TemplateVerificationService` verrouille la fiche et effectue la mise à jour
dans une transaction :

- Une analyse complète remplace automatiquement les associations par les codes
  réellement présents, sans doublon ; les anciens codes disparus sont supprimés.
- Chaque code connu est relié à `Balise`. Un code inconnu est également conservé
  avec `id_balise=NULL` et rend le rapport invalide. Une nouvelle vérification
  rattache le code au catalogue après sa création.
- Un Word sans aucune balise produit une liste vide et efface les anciens liens.
- Si le fichier est illisible, la syntaxe erronée ou l'analyse incomplète, les
  derniers liens complets sont conservés ; le nouveau rapport invalide indique
  que la liste n'a pas été actualisée.
- `TemplateBalise` n'a aucun écran d'ajout, modification ou suppression manuels.
  L'action Django Admin utilise le même service que le back-office.

Le service est la seule orchestration d'écriture ; `TemplateAnalyzer` reste
utilisable séparément sans synchronisation. Ni versionnage ni génération de
document n'est ajouté à cette étape.

Tests isolés, sans BDD réelle ni NAS :

```powershell
python -m tests tests.unit.back_office.test_documents tests.unit.admin.test_generation_analyzer tests.unit.admin.test_generation_context tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping
```

# Validation du contexte — étape 5

`GenerationContextValidator` reçoit la liste des définitions `Balise` utilisées,
le contexte imbriqué des providers, et éventuellement les valeurs instructeur
dans un dictionnaire indexé par code complet. Il ne charge pas le catalogue,
ne résout pas les providers et n'effectue aucune écriture. Son résultat est :

```python
{
    "resolved": {"dossier": {"numero": 30769307}},
    "missing": [
        {"code": "quantite_prelevement", "libelle": "Quantité prélevée",
         "type": "DECIMAL", "required": True, "allow_blank": False,
         "help_text": "", "reason": "saisie_requise"}
    ],
    "errors": [],
}
```

`missing` contient les informations obligatoires à demander, avec les métadonnées
utiles au futur formulaire. `errors` contient des objets `{code, message}` pour
les saisies interdites ou configurations invalides. Le contexte `resolved` ne
contient que les balises sélectionnées dont la valeur est acceptée. Un contexte
est prêt pour la suite uniquement si `missing` **et** `errors` sont vides.

| Cas | Résultat |
| --- | --- |
| CONNUE, valeur présente (y compris `0` ou `False`) | Résolue |
| CONNUE, vide, `required=True` | À demander (`connue_vide`) |
| A_RENSEIGNER, absente et `required=True` | À demander (`saisie_requise`) |
| Facultative, absente ou vide | Acceptée, valeur `None` si absente |
| Saisie explicite vide et obligatoire | Erreur ; reste à demander |

Une valeur vide est `None`, une chaîne vide ou composée d'espaces, ou une
collection vide. Une clé absente diffère d'une valeur explicitement saisie vide.
Les valeurs connues vides et facultatives ne provoquent pas de demande de saisie.
Les textes acceptés sont débarrassés de leurs espaces périphériques ; les types
Python restent conservés. Aucun contrôle de type, de choix de liste ou de format
de date n'est encore implémenté.

Les saisies peuvent compléter une valeur connue vide, mais ne remplacent pas une
valeur connue présente. Une saisie hors sélection, une balise inactive, un mode
inconnu ou une structure de contexte incorrecte produit une erreur. Le catalogue
sélectionné doit avoir été vérifié : les codes inconnus sont détectés en amont par
`TemplateAnalyzer`, et un provider manquant reste une erreur du resolver.

Exemple, sans accès BDD (les objets `Balise` servent ici de définitions en mémoire) :

```python
from autorisations.models.models_generation import Balise
from document_generation.services.context import DocumentContextBuilder
from document_generation.services.validation import GenerationContextValidator

balises = [
    Balise(code="dossier.numero", mode="CONNUE", required=True, allow_blank=False),
    Balise(code="quantite_prelevement", libelle="Quantité prélevée",
           mode="A_RENSEIGNER", type="DECIMAL", required=True, allow_blank=False),
]
context = DocumentContextBuilder().build(dossier, codes=["dossier.numero"])
validator = GenerationContextValidator()
result = validator.validate(balises, context)  # quantité dans missing
result = validator.validate(balises, context, manual_values={"quantite_prelevement": 0})
# missing et errors vides ; le zéro est conservé dans resolved.
```

Aucune modification SQL n'est nécessaire : `required` et `allow_blank` existent
déjà. Aucun formulaire ni rendu de document n'est ajouté.

Le back-office Templates utilise maintenant des styles dédiés cohérents avec
les formulaires d'avis : recherche, filtre actif/inactif, statut de validation
dans la liste, fiche adaptative, rapport avec compteurs et badges, bouton avec
état de chargement et actualisation du statut dans la liste après vérification.

Tests :

```powershell
python -m tests tests.unit.admin.test_generation_validation tests.unit.back_office.test_documents tests.unit.admin.test_generation_analyzer tests.unit.admin.test_generation_context tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping
python -m tests tests.interface.back_office.test_documents
```

# Classement NAS et édition des templates

Le NAS dev contient maintenant sous `Templates/` les dossiers de démarches,
sans niveaux d'année, notamment :

```text
Templates/
  TEST/test_generation.docx
  Activites_agricoles/
  Activites_commerciales/
  Aretes/
  Documents_planification_urbanisme/
  Manifestations_publiques/
  Manifestations_sportives/
  Missions_scientifiques/
    Coeur_de_parc/
    Especes_protegees/
  PDV_et_son/
  Survol_hélicoptere/
  Travaux/
    Aire_adhesion/
    Non_soumis_urbanisme/
    Soumis_urbanisme/
  Autre/
  Declaration_manifestations/
  Manoeuvres_militaires/
```

Un futur `fiche_de_suivi.docx` pourra rester directement à la racine de
`Templates/` ; il n'est pas créé. L'organisation physique ne remplace pas les
associations aux démarches en BDD et ne les modifie pas automatiquement.

Le test a été déplacé physiquement dans `TEST/`, sans modification du contenu.
Mettre à jour son chemin dans la fiche via le crayon.

Le crayon en haut à droite d'« Informations du modèle » active l'édition : nom,
nature, chemin relatif, activation et sélection de zéro, une ou plusieurs
démarches. **Annuler** abandonne la saisie ; **Enregistrer** utilise une requête
POST protégée par CSRF, réservée aux administrateurs en dev. Les erreurs sont
affichées dans le formulaire. Une modification invalide le rapport et sa date ;
les derniers liens de balises restent conservés jusqu'à la prochaine analyse
complète. Aucun Word n'est déplacé par la modification de son chemin dans la fiche.

La vérification s'effectue désormais automatiquement à l'ouverture de la rubrique.
Les cartes de la liste occupent la largeur de leur contenu, avec adaptation
aux écrans étroits.

# Analyse automatique et modèles de test complémentaires

Chaque entrée dans la rubrique **Documents → Templates**, y compris après avoir
visité une autre rubrique, déclenche automatiquement un POST protégé par CSRF
sur `back-office/documents/templates/verifier/`. Tous les templates, actifs et
inactifs, sont vérifiés puis affichés. L'ouverture d'une fiche, la recherche et
le retour à la liste ne relancent pas l'analyse. La sauvegarde des métadonnées
relance aussi l'analyse du modèle modifié avant de renvoyer sa fiche.

Le bouton de vérification, l'horodatage et les anciennes notices explicatives
ont été retirés de la fiche. Les dates restent conservées en base pour le suivi.
Les compteurs CONNUES / A RENSEIGNER / INCONNUE utilisent les mêmes couleurs que
les badges du tableau : vert, jaune et rouge.

Trois Word supplémentaires sont disponibles sur le NAS dev sous `Templates/TEST/`
et leurs copies de référence dans `test_templates/` :

- `test_syntaxe_invalide.docx` : un bloc `if` non refermé, rapport invalide avec
  erreur Jinja attendue.
- `test_if.docx` : condition sur `beneficiaire.nom_complet`, puis balise
  `dossier.numero` ; rapport valide lorsque ces balises sont configurées.
- `test_for.docx` : boucle sur deux libellés littéraux et `dossier.numero` ;
  rapport valide, les variables locales de boucle ne sont pas des balises.

Créer manuellement leurs fiches depuis le back-office en dev.
Aucun Word n'est rendu par le moteur et aucun PDF n'est créé.

# Étape 6 — page de travail et formulaire dynamique

La route dédiée est disponible uniquement en dev :

```text
/document-generation/dossier/30769307/template/<id_template>/
```

Elle est nommée `document_generation:generer_document`. Aucun bouton n'est ajouté
aux écrans d'instruction à cette étape. L'utilisateur doit être connecté et
concerné par le dossier selon la règle existante d'AGIDA, ou superutilisateur.
Le modèle doit être actif et global, ou associé à la démarche du dossier.

Le GET analyse le Word courant en lecture seule (sans modifier TemplateBalise),
charge les définitions du catalogue et résout uniquement les balises connues de
ce Word. Une erreur de syntaxe, une balise inconnue/inactive ou un provider absent
bloque la préparation avec un message. Les informations déjà connues sont
affichées avec leur libellé et leur code.

`DynamicDocumentForm` construit un champ par balise à compléter : les CONNUES
obligatoires vides dont le vide est interdit, et les A_RENSEIGNER, y compris les
facultatives. Il utilise les noms HTML `balise_<id>` et une correspondance
`balise_map` vers les définitions du catalogue. Les six types pris en charge sont
TEXT, TEXTAREA, BOOLEAN, DATE, INTEGER et DECIMAL. SELECT/MULTISELECT produisent
une erreur explicite de configuration jusqu'à une prochaine étape.

Les booléens utilisent un choix Oui/Non/Choisir pour distinguer `False` d'une
absence de réponse. Les dates attendent le format HTML `YYYY-MM-DD` ; les nombres
sont convertis en `int` ou `Decimal`. Aucune métadonnée `default_value` n'est
ajoutée à la BDD à ce stade ; aucun défaut ne masque une saisie obligatoire.

Un champ facultatif laissé vide peut être omis des valeurs manuelles. Une balise
obligatoire doit être présente et renseignée dans le POST, quelle que soit
l'ancienne valeur de `allow_blank`. Les espaces seuls sont considérés comme vides.

Au POST, les données du dossier et le Word sont relus. Django valide les champs,
puis le validateur métier contrôle les saisies avec le contexte connu. Le service
fusionne les structures imbriquées, puis repasse le contexte final dans le
validateur. Aucun champ envoyé hors du formulaire ne peut remplacer une valeur
connue. Les utilitaires `set_nested_value` et `merge_contexts` rejettent les
collisions et les écrasements silencieux, y compris pour `0` et `False`.

Si les listes `missing` et `errors` sont vides, la page affiche **Contexte complet**,
**Le document est prêt à être généré**, et un bloc JSON de contrôle en dev. Le
contexte Python conserve les dates, booléens et Decimal ; leur affichage JSON
utilise `DjangoJSONEncoder`. Aucune donnée n'est sauvegardée, aucun DOCX n'est
rendu et aucun PDF n'est créé. La réponse est privée et non mise en cache.

## Test manuel du parcours

1. Le modèle `Templates/TEST/test_formulaire.docx` est déposé sur le NAS dev.
2. Créer manuellement les balises `projet.quantite_prelevement` (Décimal,
   obligatoire) et `projet.commentaire` (Texte multiligne, facultatif), source
   Saisie instructeur, puis la fiche du template. Relever son identifiant.
3. Ouvrir `/document-generation/dossier/<numero_existant>/template/<id_retourne>/`.
4. Vérifier les informations connues et les deux champs : quantité obligatoire,
   commentaire facultatif.
5. Soumettre une valeur invalide ou manquante : une erreur doit apparaître.
6. Soumettre `0` ou une quantité décimale, et éventuellement un commentaire :
   la page indique que le contexte est complet, avec `projet` imbriqué dans le JSON.

Tests isolés (aucun accès réel BDD/NAS) :

```powershell
python -m tests tests.unit.admin.test_generation_workflow tests.unit.admin.test_generation_validation tests.unit.admin.test_generation_context tests.unit.admin.test_generation_analyzer tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping tests.unit.back_office.test_documents
```

# Étape 7 — premier DOCX de test en mémoire

La page de l'étape 6 conserve le même URL. Après un POST de validation réussi,
le bouton **Générer un DOCX de test** apparaît dans le formulaire. Il envoie les
champs courants avec `action=generate_docx` : le serveur recharge les données et
le modèle, valide à nouveau les champs et le contexte métier, puis rend le Word.
Le contexte JSON affiché n'est jamais utilisé comme source de confiance.

`template_path.py` centralise la résolution depuis `.env.dev` : fichier `.docx`
existant sous `NAS_ROOT/Templates/`, chemin relatif contrôlé et lecture seule.
Le partage SMB autorise les autres accès au fichier, notamment son ouverture
dans Word ; notre accès reste strictement `rb`. Le template est lu une fois
par préparation. Les octets analysés sont transmis au renderer, ce qui empêche
de rendre un autre contenu si le fichier est modifié entre analyse et rendu.

`DocxRenderer.render_to_memory(source, context)` accepte ce snapshot binaire
(ou un chemin local/UNC pour un appel isolé avec une source déjà contrôlée).
Il utilise docxtpl, un environnement Jinja sandboxé avec `StrictUndefined` et
l'échappement XML, puis sauvegarde dans un `BytesIO` remis en position zéro.
Une balise absente du contexte provoque une erreur de rendu plutôt qu'un vide
silencieux. Le template original n'est jamais sauvegardé.

Le contexte garde ses types natifs pour les conditions et les boucles. Au moment
de l'affichage Word uniquement : dates/datetimes en `jj/mm/aaaa`, booléens en
`Oui`/`Non`, `None` en texte vide. Les nombres gardent leur précision et le texte
multiligne produit des sauts de ligne Word. Les caractères `&`, `<`, `>` sont
échappés. Les dates restent donc des objets Python dans le validateur, et les
booléens restent de vrais booléens dans les conditions Jinja.

Les boucles peuvent parcourir une liste littérale ou une collection du contexte,
par exemple `projet.especes`. Dans ce dernier cas, la collection doit être une
balise du catalogue résolue par un provider ; ses alias (`espece`, `loop`) ne
sont pas des balises globales. Aucun provider métier fictif d'espèces n'est
ajouté. Le renderer est testé avec une liste de dictionnaires et des conditions
vraies/fausses. Les formulaires ne proposent toujours pas de saisie de listes.

Le navigateur reçoit une `FileResponse` en pièce jointe :

```text
Projet_<nom_template_normalise>_<numero_dossier>.docx
```

Le buffer reste ouvert jusqu'à la fin de la réponse, puis Django le ferme.
Aucun fichier temporaire local, écriture NAS, `Document` AGIDA ni historique de
génération n'est créé. Aucun PDF ou appel LibreOffice. La réponse est privée et
non mise en cache. Aucun nouveau script SQL n'est nécessaire pour cette étape.

## Test avec test_generation

Utiliser la fiche correspondant à `TEST/test_generation.docx` dans l'URL de
travail, valider les informations puis télécharger le DOCX. Ce Word contient
encore, lors de la vérification de développement, `toto.foo`, volontairement
inconnue : le parcours applicatif doit rester bloqué tant que cette ligne n'est
pas retirée du modèle par son auteur ou que le catalogue n'est pas corrigé.
Le test isolé du renderer a utilisé une valeur fictive explicite pour ce code,
sans modifier le fichier ni le catalogue ; il ne contourne pas les contrôles de
la page applicative. Le hash du Word NAS était identique avant/après le test.

## Règles de rédaction Word et erreurs

Saisir chaque balise `{{ ... }}` et chaque bloc `{% ... %}` d'un seul bloc, sans
changement de style au milieu. Le moteur tolère les balises réparties entre
plusieurs runs dans les cas testés, mais cette pratique reste à éviter.
Les styles de paragraphes, tableaux, dimensions de page, en-têtes et pieds de
page sont vérifiés automatiquement sur un Word de test. Cela ne remplace pas
un contrôle visuel dans Word pour un arrêté réel complexe.

Un fichier absent/illisible, une erreur de rendu ou de sauvegarde mémoire
produit un message métier sur la page. Les erreurs de rendu sont journalisées
avec exception, numéro de dossier, identifiant du template et utilisateur.
Les saisies valides restent disponibles pour corriger le modèle et réessayer.

Tests isolés :

```powershell
python -m tests tests.unit.admin.test_docx_renderer tests.unit.admin.test_generation_workflow tests.unit.admin.test_generation_analyzer tests.unit.admin.test_generation_context tests.unit.admin.test_generation_validation tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping tests.unit.back_office.test_documents
```

# Étape 8 — aperçu PDF à la demande

Sur la page de génération, **Actualiser l’aperçu PDF** soumet les champs courants.
Le serveur reconstruit et revalide le contexte avant toute conversion. La page
revient avec les valeurs saisies et, après succès, le PDF dans une iframe à
droite. Le bouton est désactivé pendant le POST, avec un message de progression.
La validation seule et le téléchargement DOCX restent deux actions distinctes.
Un GET ou une modification de champ ne lance jamais LibreOffice.

Le renderer produit le DOCX en mémoire comme à l'étape 7. Le service de preview
écrit ce buffer dans un répertoire de travail local uniquement pour LibreOffice :

```text
<répertoire temporaire système>/agida_document_generation/
  user_<id_utilisateur>/
    dossier_<id_interne_dossier>/
      template_<id_template>/
        preview.pdf
  .locks/
```

Il s'agit de `/tmp` sur Linux et du dossier temporaire Windows, jamais du NAS.
Les identifiants internes sont des entiers positifs. Aucun nom de fichier ou
chemin fourni par l'utilisateur n'est utilisé. Le paramètre Django optionnel
`DOCUMENT_PREVIEW_ROOT` doit rester sous le répertoire temporaire système.

Chaque conversion utilise un sous-répertoire de travail et un profil LibreOffice
isolé. Le processus est lancé sans shell, en mode headless, avec un délai borné.
Le code vérifie le retour, l'existence, la taille et l'en-tête `%PDF-` du résultat.
Le PDF courant n'est remplacé qu'après succès, par remplacement atomique. Le DOCX,
le profil et les intermédiaires sont supprimés après succès ou échec. Après une
conversion réussie, seul `preview.pdf` reste dans le dossier du contexte.

En cas de formulaire invalide, template cassé, LibreOffice absent, timeout ou
erreur de conversion, l'ancien PDF reste disponible et un message est affiché.
Les erreurs de conversion sont journalisées avec dossier, template et utilisateur.
Le timeout interrompt l'arbre de processus sous Windows ou le groupe sous Linux.
Un verrou système par contexte sérialise conversion, lecture et nettoyage entre
workers ; une opération concurrente reçoit un message invitant à réessayer.
Les petits fichiers `.locks` sont conservés pour éviter de recréer deux verrous
indépendants pour le même contexte.

## LibreOffice

Le service cherche `libreoffice` ou `soffice` dans PATH et, sous Windows, le
`soffice.com` de `Program Files/LibreOffice/program`. Il peut être configuré avec
`LIBREOFFICE_BINARY` dans les paramètres Django ou l'environnement dev.
Le délai par défaut est **60 secondes**, adapté au démarrage à froid mesuré
localement. `DOCUMENT_PREVIEW_TIMEOUT` dans les paramètres Django ou l'environnement
permet de le modifier. Aucun paramétrage ni installation de production n'est fait.

## Accès HTTP

Le PDF est servi par Django, jamais par une exposition directe du répertoire
temporaire :

```text
/document-generation/preview/<numero_dossier>/<id_template>/?v=<version>
```

La vue exige une connexion et les mêmes droits sur le dossier/template que la
page de travail. Le chemin est reconstruit à partir de `request.user.pk` : aucun
paramètre ne permet de choisir un autre utilisateur. Sans PDF propre à cet
utilisateur, la réponse est 404. Les routes restent réservées au dev.
La réponse est privée, non mise en cache et autorise une iframe de la même origine.
Un paramètre de version renouvelle l'URL à chaque affichage de la page.
Le contenu est lu en mémoire pour ne pas garder le fichier verrouillé par Windows
pendant que le navigateur affiche le PDF.

Deux onglets du même utilisateur, pour le même dossier/template, partagent le
dernier aperçu ; aucun token d'onglet n'est ajouté. N'importe quel worker de la
même VM retrouve le fichier via son chemin déterministe.

## Corrections des informations connues

Le crayon du bloc « Informations déjà connues » permet de corriger les valeurs
pour le document en cours uniquement. Les champs suivent le type et les règles
de la balise ; les corrections sont conservées lors des POST de validation,
d'aperçu et de téléchargement. Aucun dossier ni catalogue n'est modifié.
« Enregistrer » applique les corrections au document en cours, sans écriture BDD.
« Annuler » restaure les dernières valeurs acceptées dans ce bloc.
Un nouveau chargement GET repart également des données du dossier.

Les saisies en cours sont protégées par une confirmation avant de quitter la page.
Le lien Templates affiche « Voulez-vous vraiment abandonner la génération en cours ? ».
Pour l'actualisation et la fermeture de l'onglet, le navigateur impose son propre
message. La validation, la génération DOCX et l'actualisation de l'aperçu restent
possibles sans confirmation d'abandon.

La destination et le nom de la génération sur NAS sont configurables
dans Back-office → Documents → Templates → Informations du modèle, après
exécution manuelle du script `sql/generation_doc/0010_destination_nom_fichier.sql`.
Exemples : `{dossier.emplacement}/Work/` et `DIR-I-{num_doss}.docx`.
Les deux champs sont obligatoires à l'enregistrement dans le back-office.
Les anciennes fiches dont la configuration est vide ou invalide sont signalées
« Configuration incomplète », indépendamment de la validité du Word.
Les variables se sélectionnent via des chips : « Emplacement du dossier / »
(`{dossier.emplacement}`, destination uniquement) et « Numéro du dossier »
(`{dossier.numero}`). L'ancien alias `{num_doss}` reste compatible et est normalisé
à l'enregistrement. Une même variable n'est autorisée qu'une fois par champ.
L'extension `.docx` est affichée par défaut et séparée du nom dans l'éditeur.
Le nom de fichier propose également « Année en cours » (`{date.annee}`),
« NOM-Prénom ou Raison sociale bénéficiaire » (`{beneficiaire.identite}`) et
« JJ-MM-AA » (`{date.jour}`). Les infobulles de date utilisent la date locale
configurée dans Django. La raison sociale complète est prioritaire ; si elle
est vide, le nom en majuscules et le prénom sont utilisés. Les espaces des
valeurs sont remplacés par des tirets, y compris les espaces insécables.
Le service `services.filename.resolve_filename` prépare cette résolution pour
la sortie NAS ; il n'écrit lui-même aucun fichier et ne crée aucun Document.
L'emplacement du dossier inclut son séparateur final : on peut écrire
`{dossier.emplacement}Work/`. Les anciens patrons avec un `/` explicite après
la variable restent acceptés. La configuration incomplète colore les champs
concernés et la bordure du bloc en rouge ; la mention de bas de bloc est en italique.
L'infobulle de destination affiche la racine NAS de l'environnement configuré,
sans accès au NAS et sans rendre le module accessible en production.
La résolution et l'écriture sont réalisées par `DocumentOutputService` après
validation complète du contexte. `RecordGenerationService` enregistre ensuite
le document et son historique (voir étape 9 ci-dessous).
En cas de doublon, un suffixe automatique `_2`, `_3`, etc. sera ajouté avant
l'extension. Aucun réglage distinct de collision ou de sous-dossier n'est prévu.

## Nettoyage

Depuis `autorisations/src`, en dev :

```powershell
python manage.py clean_document_previews
python manage.py clean_document_previews --max-age-hours 2
```

La commande supprime les dossiers de contexte inactifs depuis plus de deux heures,
avec contrôle du chemin et sans suivre de liens symboliques. Les contextes en
cours de conversion sont ignorés. Les conteneurs dossier/utilisateur vides sont
également retirés. Aucun SQL, NAS, profil LibreOffice utilisateur ou autre dossier
temporaire n'est nettoyé.

Pour automatiser sur la VM dev, programmer cette commande toutes les 30 minutes
dans cron ou un timer systemd. Exemple à adapter et à installer manuellement :

```cron
*/30 * * * * cd /chemin/projet/autorisations/src && DJANGO_ENV=dev /chemin/venv/bin/python manage.py clean_document_previews --max-age-hours 2
```

Aucune tâche système n'est installée automatiquement. Sous Windows, la même
commande peut être programmée dans le Planificateur de tâches avec le Python du
venv et le répertoire de travail `autorisations/src`.

## Vérifications

Les tests couvrent le remplacement du PDF, la suppression des DOCX intermédiaires,
la conservation de l'ancien aperçu après échec, le timeout et l'arrêt des processus,
l'absence de LibreOffice, le nettoyage, les accès non connectés et l'isolation des
utilisateurs. Le test de conversion réelle est activé explicitement :

```powershell
python -m tests tests.unit.admin.test_pdf_preview tests.unit.admin.test_generation_workflow tests.unit.admin.test_docx_renderer tests.unit.admin.test_generation_analyzer tests.unit.admin.test_generation_context tests.unit.admin.test_generation_validation tests.unit.admin.test_generation_catalogue tests.unit.admin.test_admin_schema_grouping tests.unit.back_office.test_documents
$env:AGIDA_TEST_LIBREOFFICE = '1'
python -m tests tests.integration.test_pdf_preview_libreoffice
```

Le parcours d'interface (iframe, valeurs conservées, action POST et désactivation
du bouton) est également testé dans Chrome à 540 et 1600 pixels :

```powershell
python -m tests tests.interface.test_generation_preview
```

## Étape 9 — Enregistrement et historique des générations

Exécuter **manuellement en BDD dev** `sql/generation_doc/0014_historique_generations.sql`
après les scripts précédents. Il vérifie la nature existante **Fichier généré**
(active, `est_acte=false`), ajoute le format `docx` si absent, crée la table
`generation.document_generation`, ses index et les droits du rôle applicatif dev.
Aucune migration Django et aucune exécution SQL automatique.

Le bouton « Générer le fichier » écrit le Word sur le NAS dev puis crée, dans
une transaction, `Document`, `DossierDocument` et `DocumentGeneration`.
Le nom réellement attribué est conservé, suffixe `_2`, `_3`, etc. compris.
`Document.emplacement` reste relatif à la racine NAS, avec un `/` final ;
`Document.titre` contient le nom complet, extension comprise.
La nature du Document est **Fichier généré**, quelle que soit la nature de
configuration du template. Un numéro explicitement réservé ou récupéré est
recopié ; la génération ne réserve pas elle-même de numéro et ne déclenche aucun
circuit de signature. Les documents déjà générés avant cette étape ne sont pas repris.

L'historique conserve le contexte final injecté (corrections connues et saisies
manuelles), l'auteur, la date, la référence du template et un snapshot de son
ID, nom, chemin et configuration. Les empreintes SHA-256 identifient exactement
le Word source analysé et le fichier rendu. Le snapshot est du JSON : dates en
ISO et décimaux en chaînes, booléens et listes préservés. Il ne constitue pas une
copie archivée du template Word. Il contient des données personnelles et n'est
pas exposé en clair dans le tableau d'historique.

En cas d'échec BDD, la transaction est annulée et seul le nouveau fichier créé
est supprimé. Si cette compensation échoue, le message signale qu'un fichier
peut subsister et les logs permettent de le retrouver. NAS et PostgreSQL ne
partagent pas de transaction distribuée : un arrêt brutal entre les deux reste
une limite de ce mécanisme.

Sous le formulaire, même sans template sélectionné, le tableau affiche les
50 dernières générations du dossier, toutes démarches et tous templates
confondus : date, nom historique du template, fichier, auteur et téléchargement.
Le téléchargement vérifie les droits sur le dossier, l'appartenance de la
génération et le confinement du fichier au NAS dev. Un template désactivé ou
supprimé n'empêche pas d'accéder aux fichiers historiques.

Les validations, aperçus PDF et téléchargements DOCX de test historiques ne
créent aucune ligne. L'actualisation après génération reste un GET et ne crée
pas de doublon. Les aperçus restent locaux et temporaires ; la purge est inchangée.

Tests isolés, sans BDD/NAS réels :
```powershell
python -m tests tests.unit.admin.test_generation_record tests.unit.admin.test_generation_workflow tests.unit.admin.test_generation_output tests.unit.admin.test_generation_dossier
```

### Aperçu Word automatique et export PDF

Le panneau « Aperçu Word », seul aperçu affiché dans la colonne de droite, utilise docx-preview 0.4.1 et JSZip
3.10.2, distribués localement dans `static/document_generation/vendor/` avec
leurs licences. Les bibliothèques sont chargées au premier aperçu valide seulement.
Le POST `action=preview_docx` réutilise la validation et le rendu DOCX en mémoire,
avec les saisies courantes et les contrôles d’accès habituels. Il ne convertit
pas de PDF, n’écrit aucun fichier NAS et ne crée ni historique ni brouillon de
session, même pour un document numéroté. Les réponses sont privées et non mises en cache.

Le rendu est automatique, sans bouton : après 650 ms sans changement pertinent
des saisies, même si le formulaire est incomplet. La signature des valeurs
évite les requêtes identiques ; il n’y a aucun polling. Une nouvelle saisie annule
la requête obsolète et les rendus sont exécutés en série. Une réponse dépassée
ne remplace jamais l’aperçu courant. Le GIF et l’état de chargement sont limités
au panneau Word ; les autres actions restent utilisables. Le nom de fichier seul
n’entraîne pas un nouveau rendu car il ne change pas le contenu du document.

Un contexte partiel, exclusivement destiné à cet aperçu, conserve les saisies
correctement typées et les données connues. Les valeurs absentes ou invalides
restent vides (`None`, ou `[]` pour les listes) ; `0` et `False` restent des valeurs
valides. La réponse JSON contient le DOCX encodé en base64 et les balises à
compléter/corriger, affichées sous l’aperçu dans « Balises à renseigner » avec
leur seul libellé utilisateur. La bordure du panneau devient orange lorsqu’il
reste des balises dans cette liste. Le numéro système reste issu d’une
réservation vérifiée, jamais d’un texte saisi librement. Les droits d’accès,
les erreurs de configuration du template et la validation stricte de la génération
définitive/PDF sont inchangés. Un template exécutant une opération incompatible
avec une valeur vide peut toujours produire une erreur de rendu : aucune valeur
métier fictive n’est inventée pour la contourner.

Dans l’aperçu uniquement, une interpolation simple d’une balise manquante
(`{{ dossier.commune }}` par exemple) affiche `[Commune à renseigner]` en rouge
sur fond rose pâle. L’annotation se fait sur une copie en mémoire du template,
après normalisation des runs Word ; les textes voisins gardent leur style.
Seul le nom du champ est en gras dans les repères (interpolation, condition ou
boucle) ; les crochets et la mention « à renseigner… » restent en caractères normaux.
Si une condition `if/elif/else` dépend d’une balise manquante, le bloc entier
est remplacé dans l’aperçu par `[Commune à renseigner pour afficher du contenu]`.
Une boucle dont la collection manque affiche `[Liste des bénéficiaires à renseigner]`,
avec le libellé configuré pour la balise. Aucune branche ni ligne fictive n’est
générée. Les blocs imbriqués dans une zone déjà indéterminée ne multiplient pas
les repères. Les paragraphes et les lignes de tableaux structurels docxtpl sont
pris en compte. Lorsque les données sont disponibles, les blocs retrouvent
leur fonctionnement normal. Les variables locales de boucle ne sont pas annotées
comme des balises globales. La liste sous l’aperçu reste disponible pour les
cas sans repère visible. Le Word définitif n’utilise jamais ces annotations ;
l’export PDF de l’aperçu, lui, reproduit naturellement les repères visibles.

L’affichage se fait dans une iframe isolée sans scripts ni ressources réseau,
avec les images et polices embarquées. Les fragments HTML altChunk sont
désactivés. Le temps de rendu n’est pas affiché. Un échec
conserve le dernier aperçu Word valide. Un avertissement en italique rappelle
que le rendu est indicatif et peut différer de la mise en page du fichier. Le rendu HTML peut différer du PDF,
notamment pour les sauts de page automatiques ; il ne remplace pas une relecture.

La barre d’outils affiche la page courante et le total du rendu docx-preview,
avec navigation précédente/suivante ou saisie du numéro de page. Le compteur
suit le défilement dans l’aperçu. Le zoom va de 25 à 200 % ; l’ajustement à la
largeur est actif au chargement et suit les redimensionnements tant qu’un zoom
manuel n’est pas choisi. Ces commandes ne modifient ni le Word ni le PDF.
Le pourcentage de zoom peut aussi être saisi directement (25 à 200 %).
La barre sombre regroupe les commandes compactes et un menu à trois points
(ajuster la largeur, ajuster la page). Rotation et impression disposent uniquement
de leurs icônes dans la barre. Les pages restent blanches sur fond gris clair. La rotation
se fait par quarts de tour avec adaptation de l’espace occupé par chaque page.
L’impression porte sur le rendu HTML, sans barre d’outils et dans l’orientation
d’origine, indépendamment du zoom et de la rotation de consultation.
Une règle `@page { margin: 0 }` évite l’ajout des en-têtes/pieds de page du
navigateur (dont l’URL) avec les réglages par défaut de Chrome. Les marges propres
au Word sont conservées dans les pages. Des réglages d’impression personnalisés
peuvent nécessiter de décocher « En-têtes et pieds de page » dans le navigateur.

Le menu propose également « Vue sur 2 pages », réversible, avec lecture par
paires et ajustement à la largeur des deux pages. Le téléchargement PDF, à
gauche de l’impression, exporte le rendu docx-preview affiché, sans utiliser
l’aperçu LibreOffice ni faire de requête serveur. html2canvas 1.4.1 et jsPDF
4.2.1 sont distribués localement avec leurs licences et chargés uniquement au
premier export. Chaque page est capturée séparément, en orientation d’origine,
sans zoom ni vue en double page, puis ajoutée comme image au PDF : le texte
n’est donc pas sélectionnable. Un seul canvas est conservé à la fois, limité
à huit millions de pixels. L’export ne modifie pas l’aperçu consulté ; les
actualisations automatiques attendent sa fin. Le chargement reste local au bloc.

Tests : `tests.unit.admin.test_generation_workflow` et
`tests.interface.test_docx_preview` (rendu réel d’un DOCX de test dans Chrome,
sans accès BDD/NAS).

### Sécurité de la transmission de l’acte signé

La confirmation de transmission regroupe dans une même transaction SQL les
documents (acte et rapport CA), leurs statuts, les liens de génération, les
rôles signataire/envoyeur, le journal d’action et l’étape du dossier. Une erreur
avant validation annule ces écritures ensemble. Le dossier est verrouillé et
l’état du projet est revérifié pour éviter une double confirmation concurrente.
La notification est déclenchée après le commit ; son échec ne doit pas annuler
une transmission déjà enregistrée.

Les PDF sont copiés avant cette transaction, avec création exclusive : un fichier
existant n’est jamais écrasé. Si une copie ou l’enregistrement échoue, les Word
dans Work restent en place. Les copies PDF, éventuellement partielles, sont
conservées et les chemins sont journalisés ; une nouvelle tentative utilise un
nom disponible. On ne supprime pas automatiquement ces fichiers, notamment
lorsqu’une rupture de connexion rend le résultat du commit incertain. Dans ce
cas, recharger le dossier permet de vérifier son état avant une nouvelle tentative.

Cette protection concerne la transmission signée ; elle ne constitue pas un
audit transactionnel de tous les autres changements d’étape. Elle ne remplace
pas les sauvegardes PostgreSQL et NAS, avec rétention et tests de restauration.
Ces sauvegardes d’infrastructure ne sont pas configurées par ce module.

Tests de pannes isolés (aucune écriture BDD/NAS réelle) :
```powershell
python -m tests tests.unit.instruction.test_signature_transaction tests.unit.admin.test_signed_act
```


### Préparation anticipée d’un acte manuel (pilote DEV)

Le bloc « Préparer un projet d’acte » se trouve au-dessus des identités
sur le formulaire du dossier, seulement en DEV et à l’étape En instruction.
La route `instruction/<numero>/preparer-acte/` contrôle la connexion, l’accès
au dossier et l’étape courante. Sans le script 0026 et les droits 0099, une
indisponibilité explicite est affichée, sans requête de mutation ni repli vers
une nouvelle numérotation lors de la confirmation.

Les templates proposés sont actifs, valides et complets, avec la nature cible
choisie, pour la démarche du dossier (templates globaux inclus). Un seul modèle
éligible est présélectionné ; plusieurs modèles laissent le choix ouvert.
Sans modèle éligible, la rédaction manuelle est proposée directement.

La table `generation.preparation_acte_manuel` est indépendante des templates
et conserve une seule ligne ACTIVE par dossier. Une UUID rend le POST idempotent,
et le verrou du dossier sérialise avec les réservations et sorties d’instruction.
Le numéro est produit par `generation.prochain_numero_acte`, comme la génération
Word. Le récupérer ne sollicite pas le compteur : les sources doivent appartenir
au dossier ou aux dossiers liés accessibles, et à la même nature. Les anciennes
préparations UTILISE sont aussi proposées pour les séries automatiques, même si
le circuit manuel a supprimé l’ancienne référence Document en revenant en instruction.
Une nature à référence libre ne peut pas générer de numéro automatique :
elle permet la récupération d’un acte déjà déclaré, ou le circuit manuel habituel.

L’annulation conserve la ligne ABANDONNE et ne recycle pas le compteur.
À la sortie d’instruction, la préparation devient UTILISE si un Document a été
associé, ABANDONNE sinon. Cette clôture est dans la transaction du changement
d’étape. Elle ne réapparaît pas à un retour en instruction. Le lien Document
est SET NULL en PostgreSQL lors d’une suppression du projet manuel ; le numéro
historique reste conservé. Les FK ORM sont DO_NOTHING sur ce modèle non géré :
le collecteur Django ne doit pas consulter une table DEV absente en production.
Les contraintes du script SQL assurent l’intégrité en DEV.

Les trois formulaires de déclaration de projet (validation acte, validation avant
avis CS et raccourci SPPN prêt à signer) affichent la nature et le numéro préparés.
Le partage ancien est masqué. Le serveur recontrôle la préparation, sa nature et
la source récupérée ; il reprend le numéro avant le premier Document.save,
sans numéro intermédiaire. Sans préparation, les circuits existants restent actifs.
Aucun Word n’est créé, renommé ou modifié par ce bloc : le numéro est à
reporter manuellement dans le contenu et le nom du fichier.

Vérification isolée, sans BDD/NAS réels :
```powershell
python -m tests tests.unit.instruction.test_manual_act_preparation tests.interface.test_manual_act_preparation
```

## Prototype de fiche de suivi SDT — DEV uniquement

`prototype_fiche_suivi` est un banc d’essai sans requête BDD, sans timer et sans
branchement sur les dossiers métier. Il réutilise la lecture des templates et
les protections de racine NAS existantes. Chaque essai crée son répertoire
`Templates/prototype_fiche_suivi_<UUID>/`. Le modèle source n’est jamais modifié.
Copies, sauvegardes et journaux sont conservés pour inspection.

Depuis `autorisations/src`, en DEV :

```powershell
python manage.py prototype_fiche_suivi --action scenarios
```

Cette commande teste trois valeurs fictives (réception au 23/11/2026,
compléments oui, CS non), l’idempotence et le verrou exclusif SMB. Deux
sous-processus sont volontairement arrêtés avec le code 73 : pendant
l’écriture, puis après l’écriture avant confirmation. Le processus principal
contrôle la récupération. Le scénario `partial` laisse volontairement une
copie incomplète avec sa sauvegarde valide. Les autres contrôles affichent
`source_unavailable` : aucune donnée de dossier réel n’est recherchée.

Test interactif avec Word, en reprenant le UUID et le chemin renvoyés :

```powershell
python manage.py prototype_fiche_suivi --action prepare
python manage.py prototype_fiche_suivi --action inject --run UUID_RENVOYE
python manage.py prototype_fiche_suivi --action check --run UUID_RENVOYE
python manage.py prototype_fiche_suivi --action inject --run UUID_RENVOYE --date 2026-11-24 --complements non --cs oui
python manage.py prototype_fiche_suivi --action recover --run UUID_RENVOYE
```

Word ouvert : `check` et `inject` doivent renvoyer `deferred_locked`, sans
écriture. Word fermé : `check` doit renvoyer `exclusive_lock_available`.
Une valeur modifiée ou vidée manuellement dans Word, enregistrée puis fermée,
reste préservée aux injections suivantes. Chaque occurrence est indépendante.

Chaque opération contient `backup.docx`, `prepared.docx`, `intent.json`, puis
`result.json` si le résultat est connu. Sauvegarde et intention sont écrites
et relues avant la modification du Word. Le même handle exclusif (`r+b`,
`share_access=None`) est gardé de la lecture jusqu’au flush et à la vérification.
Le prototype n’utilise pas `~$` comme preuve de disponibilité et ne libère pas
son verrou pour remplacer ensuite le fichier.

La récupération ne réécrit jamais le document. Elle reconnaît les empreintes
avant/après (`not_applied` ou `applied`). Toute autre empreinte, même sur un
DOCX incomplet, donne `needs_review` et bloque les injections suivantes.
Aucune restauration ambiguë n’est automatisée. L’écriture en place n’est pas
atomique : un arrêt peut laisser un DOCX incomplet. Les tests d’arrêt de
processus ne simulent pas une panne réseau, électrique ou physique du NAS.

Le moteur `tracking_sdt.py` n’a aucun accès NAS/BDD. Il suit chaque occurrence
par partie XML + identifiant Word et mémorise son tag. Les tags répétés sont
autorisés ; les identifiants dupliqués dans une partie sont signalés. Contrôles
absents ou renommés : aucune recréation. Dates `dd/MM/yy` et `dd/MM/yyyy` :
comparaison ISO et mise à jour du texte et de `fullDate`. Booléens : choix Word
oui/non. Placeholders : distingués des saisies. Contenus complexes (imbrication,
plusieurs paragraphes, révisions, liaisons XML, images…) : préservés et signalés.

Tests isolés, sans accès BDD/NAS :

```powershell
python -m tests tests.unit.admin.test_tracking_sdt tests.unit.admin.test_tracking_prototype
```

Ce prototype n’active pas encore les tables métier, les sources de dossier,
la création à réception, le timer, le back office ou le bloc sous `nav_top`.

## Fiche de suivi : persistance et configuration

Exécuter manuellement `sql/generation_doc/0031_fiche_suivi_configuration.sql`
en DEV avant de démarrer cette version du code. Le même script est destiné à
la PROD au déploiement, après validation de l’ensemble de la fonctionnalité.
Prérequis : scripts de génération jusqu’à 0030 et équipes/groupes (0050).
Les modèles restent `managed=False` : `manage.py migrate` ne les crée pas.

Le script ajoute `usage` et `sources_suivi` à `DocumentTemplate`, crée la nature
non acte « Fiche de suivi » et un template initial **inactif**, pointant sur
`Templates/fiche_de_suivi_controles.docx`. Il ne remplace pas un template déjà
configuré et ne crée aucune fiche de dossier ni aucun fichier NAS. Une
réexécution conserve les personnalisations. Si la nature existe comme acte ou
inactive, le script s’arrête pour correction, sans la modifier silencieusement.

Une seule table nouvelle, `generation.fiche_suivi`, suit chaque dossier :
template choisi, référence à la génération initiale (nullable avant création),
statut, révisions demandée/traitée, réservation avec jeton et échéance,
tentatives, échéance de reprise, erreur, état JSON des occurrences,
snapshot du modèle et intention d’écriture. Le chemin reste dans `Document`
via `DocumentGeneration`, sans duplication. Les modèles utilisés sont protégés
contre la suppression ; le diagnostic des fiches est en lecture seule dans
l’admin Django. Le script 0099 inclut désormais les droits sur cette table ;
les deux GRANT ciblés sont également indiqués à la fin de 0031.

Dans Back office → Documents → Templates, sélectionner « Tous les templates »
ou « Inactifs » pour retrouver la fiche initiale. Actualiser son analyse puis
ouvrir le crayon des informations du modèle. Le champ **Utilisation** distingue
génération classique et fiche synchronisée. Les sources se choisissent par tag
dans les menus **Informations des contrôles Word**, avec les catégories AGIDA
existantes. L’analyse affiche le nombre d’occurrences, les sources et les
incompatibilités, sans traiter les SDT comme des expressions docxtpl.

Les associations utilisent directement les informations contrôlées de
`catalogue_sources.py` ; aucun doublon de balise AGIDA globale n’est créé.
`TemplateBalise` reste l’inventaire des tags détectés. Les tags SDT peuvent être
différents des codes des sources : par exemple `dossier.date_reception` →
`date.reception_dossier`. Les sélecteurs de date et Oui/Non sont contrôlés par
rapport au type de leur source. Les données encore inconnues au stade de
réception ne rendent pas la configuration du modèle invalide.

Les douze associations initiales sont dans `tracking_configuration.DEFAULT_SOURCES`
et dans le script SQL. Notamment :

- `dossier.date_passage_instruction` → premier passage en instruction (« Date de l’AR »).
- `dossier.date_reponse_avis_cs` → `date.reponse_cs`, date du même avis que « Réponse du CS ».
- `dossier.date_avis_cs`, lorsqu’il est utilisé, reste destiné à `date.dernier_avis_cs` (envoi au CS).
- `dossier.equipe` → service ou secteur du groupe instructeur.

La date de réponse du CS n’utilise jamais une date d’envoi en repli. Les erreurs
de résolution sont signalées séparément : elles ne deviennent pas des valeurs
vides à injecter. Un modèle spécifique à la démarche est prioritaire sur un
modèle global ; plusieurs modèles actifs de même priorité provoquent une
erreur explicite. Le snapshot copié à la création fige les associations et
l’inventaire ; une réanalyse du modèle ne migre pas les fiches existantes.

Les templates de fiche sont exclus de la génération classique, y compris en
accès direct à son URL. Cette étape ne crée aucun timer, n’enfile aucun dossier
et n’ajoute pas encore le bloc de consultation sous `nav_top`.

Tests de cette configuration :

```powershell
python -m tests tests.unit.admin.test_tracking_configuration tests.interface.back_office.test_tracking_template
```

### Traitement automatique des fiches en DEV

Sur la page d'instruction, un contrôle toutes les 60 secondes est actif tant
que l'onglet est visible et que la fiche courante est un DOCX actualisable.
Il n'est pas installé pour un PDF. Le serveur revérifie le format, l'état du
cycle, l'archivage et le paramètre d'activation à chaque appel, puis lance le
traitement seulement si le délai d'une minute et l'échéance de reprise sont
atteints. Aucun traitement NAS n'est exécuté directement dans l'appel HTTP.

#### Socle des cycles signés (0034)

Après 0034, appliquer également `0035_fiche_suivi_deposant.sql` avant démarrage
du nouveau code. Le déposant initial est mémorisé lors de la confirmation du
PDF. Seuls ce déposant et un superutilisateur peuvent remplacer la fiche depuis
le bloc d'instruction (contrôle serveur, formulaire CSRF, validation PDF).
Les anciens dépôts sans auteur connu sont remplaçables par un superutilisateur
uniquement ; aucun auteur n'est déduit arbitrairement de l'historique.

Le nom du PDF publié est `Fiche_de_suivi_NUMERO.pdf`. Le remplacement déplace
d'abord le précédent PDF dans Work avec un suffixe disponible, puis publie le
nouveau à la racine. Le document courant garde sa référence BDD et le déposant
initial reste inchangé, même si le remplaçant est un superutilisateur. Le journal
permet de reprendre avec le même fichier après une interruption, sans archiver
une seconde fois le nouveau PDF. Aucun fichier existant n'est écrasé.

Appliquer `sql/generation_doc/0034_fiche_suivi_cycles.sql` après 0033 et avant
démarrage de ce code. Le module `tracking_cycle.py` prépare le dépôt et la
réouverture, conserve un journal avant les opérations NAS et utilise le même
verrou PostgreSQL que le worker. Un cycle en dépôt, signé ou en réouverture
n'est plus synchronisé. Le worker relit ce verrouillage après acquisition,
afin de neutraliser les anciennes réservations.

Le PDF courant est destiné à la racine du dossier ; son ancien exemplaire sera
déplacé vers Work lors d'une réouverture. Le déplacement sans remplacement
refuse les collisions et les fichiers verrouillés. Sa reprise compare les
empreintes source/destination ; un état ambigu bloque. Le journal reste présent
tant que la transaction métier n'est pas confirmée. Une annulation peut ramener
le PDF à sa place, sans effacer le journal si ce retour échoue.

Les confirmations doivent se faire dans la transaction métier de la vue :
`confirm_signature` après passage à « Acte à envoyer », `confirm_reopening`
après retour local à « En instruction ». Les préparations NAS précèdent cette
transaction et, pour une réouverture, l'appel DN. La remise à zéro retire les
anciennes références BDD et programme un DOCX neuf, sans supprimer les fichiers.
Un retour intermédiaire après avis/compléments conserve son cycle. Les noms
DOCX et les PDF déplacés prennent un suffixe disponible `_2`, `_3`, etc.

Le formulaire de dépôt de l'acte signé impose la fiche PDF lorsque la
fonctionnalité est active. Le serveur vérifie l'extension, la taille (25 Mio),
la structure et les pages du PDF avec `pypdf` ; les documents chiffrés sont
refusés. Installer les dépendances de `requirements.txt` au déploiement.
Le PDF préparé est publié à la racine avant la transaction de confirmation
de l'acte. Un échec conserve le journal : soumettre à nouveau le même PDF
reprend l'opération sans nouvelle copie à la racine. Un PDF différent est
refusé tant que ce dépôt reste en attente de résolution.

Le retour en instruction d'un cycle terminé prépare le déplacement avant DN.
Un refus métier explicite annule la transaction et remet le PDF à sa place.
Une erreur dont l'issue DN est incertaine conserve le journal pour une reprise,
sans prétendre annuler l'opération distante. Les traitements locaux du retour
et le nettoyage de la fiche sont confirmés dans une même transaction.
Les tests ne remplacent pas le test SMB réel d'un déplacement de PDF ouvert.

`FICHE_SUIVI_ENABLED=true` est l'interrupteur de la fonctionnalité complète.
Sans cette activation, les événements et consultations ne lancent aucun
traitement, le bloc d'instruction et les fiches dans l'historique sont masqués,
et les accès aux fichiers des fiches sont refusés. La configuration du modèle
reste disponible en back-office avec un rappel rouge sur sa fiche.
Redémarrer les processus Django après modification du paramètre. Cette
désactivation ne supprime ni les fichiers ni les données de suivi existants.

**Mode retenu : consultation du dossier, sans timer.** Avec
`FICHE_SUIVI_ENABLED=true`, une page HTML de dossier ouverte par un utilisateur
connecté déclenche une vérification après sa réponse. Si la dernière réussite
remonte à plus d'une minute, la fiche DOCX active est mise en attente puis traitée par un
thread selon le mécanisme déjà utilisé par la synchronisation AGIDA. Le NAS
n'est pas lu dans la requête web. Une réservation PostgreSQL avant lancement
évite les traitements simultanés. Les événements métier continuent à alimenter
la file. Une tentative différée attend une prochaine consultation et respecte
son échéance. Une fiche à vérifier n'est pas débloquée automatiquement.

Seuls les dossiers DN (`instruction.dossier`) dont l'étape n'est pas marquée
`est_archivage` sont concernés ; un DN lié à DM reste éligible. Un DM orphelin
(`DossierManifSportive`) n'est jamais sélectionné. Une fiche absente peut être
programmée à l'ouverture si un modèle actif et valide s'applique. Les documents
des dossiers archivés restent consultables mais ne sont plus traités par la file.
En cas d'arrêt du processus web, la réservation expirée pourra être reprise à
la prochaine visite. Sans visite et sans ordonnanceur, il n'y a pas de reprise
autonome garantie. Aucun timer systemd n'est nécessaire dans ce mode.

**Droits au déploiement DEV et PROD :** après les migrations de schéma, exécuter
obligatoirement `sql/generation_doc/0099_droits_role_django.sql` avec le propriétaire
des objets ou un administrateur, avant de démarrer Django. Renseigner `role_django`
avec `BDD_USER` de la cible : `autorisations` en DEV, `autorisations_prod` en PROD.
Le script refuse le placeholder et vérifie les droits sur les tables et séquences,
y compris `fiche_suivi`. Les droits accordés en DEV ne se propagent pas en PROD.

Appliquer manuellement, dans cet ordre, les scripts SQL `0031`, `0032`, puis
`0033_fiche_suivi_empreinte_sources.sql` de `sql/generation_doc`, avec les droits
indiqués. Le code reste inactif tant que `FICHE_SUIVI_ENABLED=true` n'est pas
fourni à Django. Cette phase est strictement limitée à `DJANGO_ENV=dev`.

La réception complète programme la création. Les changements de dossier,
d'actions, d'affectations, d'avis et des références utilisées programment une
synchronisation **après validation de la transaction**. Ils n'ouvrent pas Word.
Le worker réserve uniquement les fiches arrivées à échéance, par lots de 25,
avec réservation de 15 minutes, token et verrou PostgreSQL par fiche.

Premier essai limité à un dossier (flag activé seulement dans le processus
utilisé ; ne pas installer les timers avant validation) :

```text
python manage.py synchroniser_fiches_suivi --rattrapage --dossier 34865338
python manage.py synchroniser_fiches_suivi --execute --demander --dossier 34865338 --limit 1
python manage.py synchroniser_fiches_suivi --dossier 34865338
```

Sans `--execute`, la commande n'écrit ni en BDD ni sur le NAS. La simulation
de rattrapage résout les sources ; la simulation normale liste les états.
La première création associe le fichier à `Document`, `DossierDocument` et
`DocumentGeneration`, dans `Work`, sans numéro d'acte. Un fichier déjà présent
sans journal de création correspondant n'est jamais écrasé ni adopté.

Les mises à jour conservent le verrou SMB exclusif pendant la lecture,
l'injection et la vérification. Word ouvert provoque un report automatique
(3, 6, 12 puis 15 minutes). Les autres erreurs sont réessayées avec un délai
croissant plafonné à une heure. Sauvegarde et préparation immuables dans
le journal PostgreSQL précèdent toute écriture. Les versions avant/après sont
encodées dans ce journal et libérées à la confirmation ; aucun dossier
`.agida_suivi` n'est créé dans Work. Une publication utilise un fichier temporaire
sur le même partage, renommé sans écrasement puis nettoyé. Les anciens journaux
référençant des fichiers NAS restent lisibles pour leur reprise.
Une interruption avec empreinte avant/après reconnue permet la reprise.
Une version inconnue, un contrôle manquant ou un fichier disparu passent en
`a_verifier`, sans restauration ni régénération automatique. Les modifications
manuelles, y compris les valeurs vidées, restent prioritaires par occurrence.

Après examen humain, `--execute --reprendre --dossier NUMERO` reprogramme une
fiche sans effacer ses preuves : une ambiguïté encore présente bloquera à nouveau.
Le journal conserve les versions nécessaires tant que l'opération n'est pas
confirmée, puis les libère. Une évolution du modèle ne remplace pas les snapshots
des fiches déjà créées.

Tests du worker et de la reprise :

```text
python -m tests tests.unit.admin.test_tracking_worker tests.unit.admin.test_tracking_sdt tests.unit.admin.test_tracking_prototype
```
# Passage global de la file des fiches de suivi

En plus du controle du dossier consulte, une page HTML AGIDA chargee par un
utilisateur connecte peut lancer un passage global en arriere-plan si le dernier
passage termine date de plus d'une heure. Ce mecanisme depend de
`FICHE_SUIVI_ENABLED` et conserve la restriction DEV actuelle.

L'etat unique `generation.fiche_suivi_synchronisation` conserve la derniere
execution terminee, une reservation temporaire et la derniere erreur. La
reservation est renouvelee pendant le traitement ; apres une interruption,
une nouvelle visite peut reprendre une reservation expiree (30 minutes).
Chaque fiche garde aussi sa reservation propre, partagee avec le traitement
sur consultation. Une fiche n'est essayee qu'une fois par passage.

Ce passage traite uniquement les fiches deja en attente et arrivees a echeance,
non archivees, en cycle actif, avec un DOCX (ou en attente de creation initiale).
Les fiches signees, PDF et a verifier sont exclues. Les echecs de verrouillage
conservent leur delai de nouvelle tentative et n'empechent pas le passage sur
les autres fiches. Il ne compare pas toutes les sources des fiches synchronisees.
Sans visite, aucun passage global n'est lance.

Avant de demarrer ce code, executer `0036_fiche_suivi_synchronisation.sql`, puis
`0099_droits_role_django.sql` avec le role de l'environnement. Aucun service
systemd n'est necessaire.

# Journal de generation

`logs/generation.log` regroupe les traces INFO, WARNING et ERROR du package
`document_generation` (fiches de suivi incluses), ainsi que des vues
`backoffice.views.documents` et `backoffice.views.balises`. Il est accessible
dans `/gestion_logs/?type=GENERATION`. Chaque ligne indique le module emetteur.
Pour les nouveaux modules de generation, utiliser `logging.getLogger(__name__)`
dans ce package : le routage est automatiquement herite. Les modules futurs
ajoutes dans un autre package doivent etre rattaches au meme handler dans
`LOGGING`. Ne pas journaliser le contenu des documents ni les valeurs saisies.

# Catalogue partage des tags Word

Le back-office `/#documents/tags` gere les noms des controles de contenu Word,
leurs libelles et leur source AGIDA ou formulaire. Un code identifie une definition partagee.
Une information AGIDA ne peut etre utilisee que par un seul tag du catalogue.
Elle reste egalement utilisable par une balise docxtpl. Le seul resultat formulaire
actuellement disponible pour les tags est Date ou periode. Leur nom est immuable dans le catalogue : pour le changer, creer le
nouveau tag et modifier le controle dans Word.

Sur un modele, les controles apparaissent dans « Tags du modele », sous les
informations generales et l'analyse. L'analyse lit `generation.document_tag` et
reconstruit `sources_suivi` uniquement pour les tags detectes. Ce JSON est une
copie technique ; il ne constitue plus un catalogue editable par modele.
Les occurrences multiples conservent leur suivi independant.

Modifier ou supprimer une definition reanalyse ses modeles utilisateurs.
Les fiches existantes conservent leurs sources dans leur `template_snapshot` :
la modification du catalogue concerne les prochaines creations. Aucun fichier
Word existant n'est reecrit par la gestion du catalogue.

Installer les scripts jusqu'a `0039_tags_formulaire_dates.sql` puis les droits 0099 avant ce code. Les
libelles « Controles de contenu Word » et « Balises {{ }} — docxtpl » ne changent
pas les valeurs techniques `fiche_suivi` et `classique`, ni le cycle metier actuel
des fiches de suivi. Le back-office reste reserve aux administrateurs en DEV.

### Tag formulaire Localisation du projet

Apres SQL 0041 (apres 0040), choisir Information du formulaire puis Localisation
du projet. Un seul champ par demarche, parmi Adresse, Commune, Departement,
Region et Pays ; les cartes sont exclues. La derniere reponse est reprise telle
quelle (sans formatage). Une reponse vide/effacee ou une demarche sans
correspondance donne une valeur vide. Utiliser un controle Word Texte.
Le tag reste a creer manuellement ; les fiches existantes conservent leur snapshot.

### Tag formulaire Secteurs intersectes

Apres SQL 0042 (apres 0041), choisir Secteurs intersectes : plusieurs champs Carte possibles
par demarche. Les secteurs de chaque carte sont reunis sans doublons. Le dernier DossierChamp.geometrie est utilise, sans revenir a une
ancienne geometrie si le champ a ete vide. Shapely intersecte ce GeoJSON avec
instruction/static/instruction/carto/perimetre_secteur.geojson (meme couche que
les interfaces existantes). Les contacts aux limites comptent. Geometries
invalides : tentative make_valid, puis valeur vide si echec. Les secteurs sont reunis dans l'ordre de leur premiere rencontre, sans doublons. Absence de GeoJSON, de correspondance,
d'intersection ou echec du calcul : vide. Les echecs de calcul sont journalises
dans generation.log. Utiliser un controle Word Texte ; aucun tag n'est cree par SQL.

### Information AGIDA : Format de la decision

`dossier.format_decision` (categorie Dossier) reprend `Demarche.format_decision`
de la demarche du dossier : Autorisation, Avis simple, Avis conforme, ou vide
si non renseigne. Disponible pour les balises et les tags, avec une description
dans leur aide contextuelle. Utiliser le type Texte. Necessite SQL
`sql/0051_demarches_format_decision.sql` avant de demarrer le code correspondant.
Aucun tag ou balise n'est cree automatiquement.

### Information AGIDA : Nom raccourci de la demarche

`demarche.nom_raccourci` (categorie Demarche) reprend le champ `Demarche.type`
de la demarche du dossier. Vide si non renseigne, sans repli sur le titre complet.
Disponible pour les balises et les tags, type Texte, avec aide contextuelle.
Aucune migration SQL ni creation automatique de tag/balise.

### Information AGIDA : Date limite d'instruction

`dossier.date_limite_instruction` (Dossier, type Date) = premier passage en
pre-instruction + Demarche.delais_jours_instruction + somme des pauses pour
complements. Pause : demande de complements jusqu'au passage/repassage en
instruction ; une pause ouverte court jusqu'a la date locale du jour.
Calcul en jours calendaires, sans double comptage des demandes pendant une meme
pause. Vide sans passage initial ou sans delai ; zero jour reste un delai valide.
Balises et tags partagent ce calcul. Pour JJ/MM/AA, choisir dans Word un controle
Date au format dd/MM/yy. Aucune migration SQL ni creation automatique de tag.

### Fiche de suivi supprimee du NAS

La consultation lance un controle asynchrone d'existence du fichier, puis les
controles periodiques du DOCX actif. Fichier absent : bloc orange, apercu masque,
recreation volontaire avec confirmation pour les utilisateurs autorises sur le
dossier. NAS inaccessible/acces refuse : message distinct, aucune recreation.
La recreation reverifie l'absence sous le verrou de synchronisation et repart du
modele et des donnees actuels, sans les modifications manuelles perdues. Elle est
refusee pour les PDF signes, les dossiers archives et les journaux non resolus.
Aucun fichier existant n'est ecrase ; aucune recreation silencieuse.

### Balise de saisie instructeur a choix multiples

Executer `0043_balises_choix_multiples.sql` en DEV puis PROD avant le code,
puis 0099 en dernier. Le champ JSONB `generation.balise.choix` conserve les
libelles dans l'ordre configure. Aucune balise n'est creee automatiquement.
Dans le back-office : origine Saisie instructeur, type Liste a choix multiples,
un choix par ligne (1 a 100, distincts, 200 caracteres chacun).
Dans le formulaire : cases a cocher dans un menu qui reste ouvert. La selection
est conservee dans le brouillon dossier/template. Dans Word, `{{ ma_balise }}`
affiche les libelles separes par ", ", dans l'ordre du catalogue, sans doublons.
Les valeurs hors catalogue sont refusees. Les conditions et le caractere
obligatoire du lien template-balise restent applicables. Retirer/renommer un
choix invalide les anciennes selections correspondantes : les corriger a la
prochaine ouverture du formulaire.
# Export PDF de la fiche de suivi

Prerequis : appliquer `sql/generation_doc/0046_tags_obligatoires_exports_pdf.sql`
apres 0045, puis 0099 avec BDD_USER. Les tables restent gerees par les scripts SQL.

Dans Back-office > Documents > Tags, la case « Obligatoire pour l’export PDF »
enregistre TRUE ; decochee, elle enregistre NULL. Aucun tag n’est rendu obligatoire
automatiquement. Seuls les tags presents ou attendus dans le modele de la fiche
sont controles. Chaque occurrence doit etre remplie : indications Word, dates
invalides, espaces et images indicatives ne comptent pas.

L’icone PDF apparait au survol du bloc Fiche de suivi (ou au clavier). Son titre
liste les libelles manquants. Le serveur reverifie les obligations lors de la
confirmation, apres synchronisation ciblee et avant publication. Le dialogue
annonce les PDF encore presents dans Work dont le nom correspond a cette fiche,
y compris les exports de test anterieurs a la tracabilite BDD.

L’export reserve une ligne partagee entre tous les utilisateurs, puis demarre
un traitement de fond. La page interroge son etat ; la trace BDD persiste apres
rechargement, mais les messages de resultat ne sont pas rejoues sur une nouvelle
page. Un export encore en cours reste suivi. Le processus ne conserve pas de
verrou NAS pendant la conversion.
Un changement du Word ou de sa generation pendant le traitement interdit la
publication d’un PDF obsolete. Les changements sur les tags obligatoires sont
egalement reverifies. Aucune saisie ni aucun fichier existant ne sont ecrases.
Les PDF exportes restent dans Work et n’entrent pas dans l’historique des actes
manuels ni dans le cycle du PDF signe final.

La conversion reutilise `PdfPreviewService.convert_docx_to_pdf` : copie locale,
profil LibreOffice isole, mode sans interface, timeout et verification du PDF.
Le binaire peut etre renseigne par `LIBREOFFICE_BINARY`. Le moteur fonctionne
sous Windows et Linux avec LibreOffice et les polices du modele installes.
Les conditions d’activation DEV de la fiche de suivi restent en vigueur.

Les reservations encore actives apres dix minutes sont cloturees : si le PDF
publie correspond a l’empreinte journalisee, l’export est confirme ; sinon une
erreur invite a verifier Work avant de relancer. Les travaux en attente sont
repris lors de la consultation ou par une tache planifiee :

```console
python manage.py exporter_fiches_suivi_pdf
```


### Activation en production

Les modules de documents, numérotation, préparation manuelle et conversion PDF sont disponibles en DEV et PROD. Le NAS est lu dans `.env.<DJANGO_ENV>` ; les racines DEV et PROD doivent rester distinctes. Aucun repli vers le NAS DEV en production. La fiche de suivi reste commandée par `FICHE_SUIVI_ENABLED` (false par défaut).

Avant activation : appliquer les scripts SQL de schéma puis 0099 avec le compte applicatif cible, installer LibreOffice et les polices, vérifier les droits NAS, lancer les vérifications Django et collectstatic, puis redémarrer Gunicorn. Les commandes de prototype et de maintenance DEV conservent leurs restrictions.
