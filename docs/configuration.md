# Configuration

Trois niveaux, tous facultatifs :

| Fichier | Contenu | Versionné ? |
|---|---|---|
| `~/.config/dynastasie/secrets.env` | clés d'API des sources | non (hors dépôt) |
| `config/user.toml` | fuseau horaire, modes, seuils et poids du score, piliers | non (ignoré par git et par Docker) |
| table `profil_contenu` | textes personnels : plan de carrière, phases d'entraînement… | non (dans la base) |

## secrets.env

```bash
mkdir -p ~/.config/dynastasie
cp secrets.env.example ~/.config/dynastasie/secrets.env
chmod 600 ~/.config/dynastasie/secrets.env
```

Chemin personnalisable avec `DYNASTASIS_ENV_FILE`. Convention : la variable est `SECTION_CLE` en majuscules. Ordre de résolution : variables d'environnement, puis ce fichier.

### Intervals.icu (sport, HRV, sommeil, pas)

1. Créez un compte sur [intervals.icu](https://intervals.icu) et connectez votre montre ou Strava.
2. *Settings → Developer Settings* : générez une clé d'API ; l'identifiant d'athlète (`i123456`) est dans l'URL de vos réglages.
3. Renseignez `INTERVALS_ICU_ATHLETE_ID` et `INTERVALS_ICU_API_KEY`, puis `python main.py vigueur`.

Après une absence : `python main.py vigueur --full --lookback 365`.

### Strava (records personnels)

1. Créez une application sur <https://www.strava.com/settings/api> (domaine de rappel : `127.0.0.1`, le port 8080 doit être libre pendant l'autorisation).
2. Renseignez `STRAVA_CLIENT_ID` et `STRAVA_CLIENT_SECRET`.
3. `python main.py strava-auth` ouvre l'autorisation (scope `activity:read_all`) et enregistre les jetons, ensuite renouvelés automatiquement.

### Temps d'écran Android (ADB)

Activez le *Débogage sans fil* ([documentation Android](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi)), renseignez `SAMSUNG_ADB_HOST` (adresse IP du téléphone) et `SAMSUNG_ADB_PORT` (5555 par défaut), puis `python main.py logos`. `adb` doit être installé. L'image Docker par défaut ne l'inclut **pas** : construisez la variante `adb` avec `DYNASTASIS_TARGET=adb docker compose up -d --build` (ou `docker build --target adb .`). Sans `adb`, `main.py logos` l'indique et propose la saisie manuelle.

**Réseau changeant (téléphone sans IP fixe)** : jumelez le téléphone une fois (*Débogage sans fil → Associer*), puis laissez `SAMSUNG_ADB_HOST` vide et mettez `SAMSUNG_ADB_MDNS=1` : le téléphone est retrouvé par mDNS sur le réseau courant (l'IP n'est qu'un repli). Le mDNS n'atteint pas un conteneur en réseau pont : lancez alors la synchro depuis l'hôte (`scripts/sync_conteneur.sh` le fait) et mettez `DYNASTASIS_SYNC_SKIP=logos` dans `.env` pour que le conteneur n'essaie pas. **Téléphone qui n'annonce pas son service mDNS** (constaté sur un Samsung A54 : le service n'apparaît qu'à la réactivation du débogage sans fil) : si `SAMSUNG_ADB_HOST` est renseigné (IP ou nom d'hôte résolu par la box), le port aléatoire (30000-50000) est cherché par balayage de cet hôte seul, puis `adb connect`. Une IP périmée fait échouer ce repli : préférez une réservation DHCP ou un nom d'hôte. Un échec ADB est signalé (`[ÉCHEC ADB]`, statut « Erreur ») ; les chiffres du cache ne sont plus présentés comme une réussite.

**Sans téléphone** : `python main.py logos --manual` demande le temps d'écran total et les applications principales.

Les applications comptées comme « distractives » sont les lignes de la table `apps_distrayantes` (colonne `package`) ; éditez-la dans la page *Système → SQL*.

### Second brain

L'onglet *Journal → Second brain* affiche l'agenda des sept prochains jours et les tâches de `sb`, en lecture : elles se gèrent dans `sb`. `scripts/exporter_second_brain.py`, lancé sur l'hôte toutes les 5 minutes par le timer `dynastasie-second-brain` (`scripts/systemd/install.sh`), copie la base de `sb`, interroge l'API de `sb` sur cette copie et écrit `data/second_brain.json`. Le démon `sb daemon` n'est pas interrompu et aucun port n'est ouvert au réseau. Options : `--sb-home`, `--sortie` ; `SECOND_BRAIN_EXPORT` change le fichier lu par l'application.

### Finances

Aucun secret. Déposez vos exports CSV/XLSX dans `data/inbox/<banque>/` (une analyse par banque : voir l'en-tête de `src/collectors/finance_collector.py`), avec un `soldes.yaml` par source, plus `data/budget.yaml` (budget théorique) et `data/categories.yaml` (catégorisation) ; `data/` est ignoré par git. Puis `python main.py finance`. Sans ces fichiers, l'onglet Finance de la page Forge reste utilisable en saisie manuelle.

## user.toml

```bash
cp config/user.toml.example config/user.toml
```

Chemin personnalisable avec `DYNASTASIS_CONFIG`. Le fichier est lu au démarrage de l'application (redémarrez après modification) ; les seuils sont recopiés dans la base à chaque `init-db`/démarrage, car les vues SQL du score les utilisent. Toute clé absente garde sa valeur par défaut ; une clé inconnue ou invalide arrête le démarrage avec un message explicite.

| Section | Rôle |
|---|---|
| `[general] timezone` | fuseau IANA (`Europe/Paris`, `America/Montreal`…) : « aujourd'hui », chrono focus |
| `[interface] widget_url` | widget externe (iframe) en bas du Journal ; vide = aucun |
| `[piliers] actifs` | pages affichées et axes du radar |
| `[engagement]` | critère optionnel : `actif`, `libelle` (nom affiché), `libelle_jours` |
| `[modes.<code>]` | rythmes de vie : `label`, `focus_jour_min`, `focus_semaine_min`, `tag_pro`, `couleur` |
| `[seuils.jour]`, `[seuils.semaine]` | seuils des 6 critères quotidiens et des 10 critères hebdomadaires |
| `[poids]` | poids de chaque critère dans le score hebdomadaire ; `0` le désactive |

### Modes

Un mode décrit un rythme (études, entreprise, vacances…) avec ses propres objectifs de focus. La clé de la section (`ecole`, `entreprise`) est le **code stocké en base** : ne la renommez plus une fois des semaines enregistrées ; le libellé affiché (`label`) se change librement. Le premier mode s'applique aux semaines sans séquence. `tag_pro = true` propose le sous-tag « Forge — Entreprise » dans ce mode. Si vous retirez un mode utilisé par d'anciennes semaines, elles retombent sur les seuils par défaut (`focus_defaut_min`).

### Critère « engagement »

Une pratique régulière à suivre à part (bénévolat, club, association, service…). Validé quand le focus taggé « Forge — *libellé* » atteint `engagement_min` **ou** que le nombre de jours d'engagement saisis dans l'audit hebdomadaire atteint `engagement_jours`. Avec `actif = false`, il disparaît du score, du formulaire d'audit et des tags.

### Score pondéré

`score = 100 × Σ(critère validé × poids) / Σ(poids)`. Avec les poids par défaut (tous à 1), chaque critère vaut 10 points. Mettre un poids à `0` retire le critère et renormalise le score. Les scores sont recalculés à la volée : changer un seuil modifie **rétroactivement** tout l'historique affiché (les scores stockés par la cascade sont rafraîchis à la prochaine saisie).

## Contenu de profil

Les textes personnels vivent dans la base (table `profil_contenu`), jamais dans le code. Les écrans affichent un état vide tant qu'une clé n'est pas renseignée.

```bash
python main.py profile export mon_profil.json
python main.py profile import mon_profil.json
```
### Documents markdown

Les notes et rapports personnels vivent aussi dans la base (table `documents`), pas dans le dépôt :

```bash
python main.py documents import ~/mes_notes     # récursif, idempotent (clé = chemin relatif)
python main.py documents list
python main.py documents export ~/restauration   # réécrit les fichiers (--ecraser pour remplacer)
```

La catégorie d'un document est son premier sous-dossier (ou `--categorie`), son titre le premier `# titre`.


| Clé | Contenu |
|---|---|
| `logos.cursus_titre` | titre de l'onglet Cursus |
| `logos.plan_carriere` | plan (titre, sections, blocs `bullets`/`paragraphs`/`cards`/`table`, citation) |
| `vigueur.macro_cycle` | liste de phases `{Phase, Début, Fin, Focus}` |
| `vigueur.objectif_course` / `vigueur.vo2max_actuel` | objectif affiché / VO2max de repli |
| `forge.objectif_pro_titre` | titre de l'objectif suivi en mode pro |
| `audit.forge_pro_labels`, `audit.alignement_*` | libellés du formulaire d'audit |

`python main.py seed-demo` donne un exemple complet de chaque clé (voir `src/core/demo.py`).

## coach.yaml

Règles du coach d'entraînement, facultatif : modèle `config/coach.yaml.example`, fichier personnel
`config/coach.yaml` (ignoré par git, chemin modifiable par `DYNASTASIS_COACH`). Voir [coach.md](coach.md).

## Cadran de bureau (Linux)

Le dessin dans une petite fenêtre ronde, toujours au premier plan. Il faut l'API (port 8000), `DYNASTASIS_API_TOKEN` dans `secrets.env`, et GTK 3 avec WebKit2GTK 4.1 (Ubuntu : `python3-gi`, `gir1.2-webkit2-4.1`).

```bash
/usr/bin/python3 scripts/cadran.py --installer   # une fois : active « Détacher » sur l'accueil et l'entrée de menu
/usr/bin/python3 scripts/cadran.py               # ou le lancer directement
```

Clic : déployer. Clic sur la figure : passer du focus aux piliers. Glisser : déplacer (la position est retenue). « Fermer », en bas du cadran déployé, ou clic droit : le fermer. Il prend l'habillage (Manuscrit ou Ops) et le mode (clair ou sombre) de l'application, en 5 secondes au plus. `--desinstaller` retire le lien et l'entrée de menu. Sans installation, « Détacher » affiche « aucune application disponible ». Autres adresses : ajouter `--api` et `--app` à `--installer`.
