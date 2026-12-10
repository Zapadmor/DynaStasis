# DynaStasis

**Un tableau de bord hebdomadaire personnel, local et sans compte.** Il rassemble sport, focus, habitudes, temps d'écran, finances, objectifs et projets dans une base SQLite, et en tire un score hebdomadaire configurable.

Streamlit + SQLite, tout reste sur votre machine. Chaque source de données (Intervals.icu, Strava, ADB, exports bancaires) est **facultative** : on peut tout saisir à la main.

![Journal de bord (données fictives)](docs/img/dashboard.png)

![Passage de l'habillage Manuscrit à Ops, puis retour](docs/img/themes.gif)

Navigation, focus et cadran de bureau en images : [l'interface](docs/interface.md).

> Captures générées à partir de la base de démonstration : toutes les données sont fictives.

---

## Démarrage rapide (moins de 10 minutes)

Aucune clé, aucun compte : la commande `seed-demo` fabrique une base de démonstration.

### Avec Docker

```bash
git clone https://github.com/Zapadmor/DynaStasis.git
cd DynaStasis
docker compose -f docker-compose.demo.yml up --build
```

Ouvrez <http://localhost:8502>. La base de démo est créée au démarrage et jetée avec le conteneur.

### Image publiée (sans cloner)

Les images sont publiées sur GitHub Container Registry (`latest` suit `main`, les versions portent le tag `vX.Y.Z`, la variante avec `adb` le suffixe `-adb`) :

```bash
docker run --rm -p 8502:8501 -e DYNASTASIS_DB=/tmp/demo/dynastasie-demo.db \
  ghcr.io/zapadmor/dynastasis-app:latest \
  sh -c "python main.py seed-demo && streamlit run src/app/ui_main.py --server.headless true"
```

### En local (Python 3.12)

```bash
git clone https://github.com/Zapadmor/DynaStasis.git
cd DynaStasis
python3 -m venv env && source env/bin/activate
pip install -r requirements.txt
python main.py seed-demo          # crée data/demo/dynastasie-demo.db
DYNASTASIS_DB=data/demo/dynastasie-demo.db python main.py app
```

Ouvrez <http://localhost:8501>. `seed-demo` peut être relancé à volonté : il recrée la base de démo, sans jamais toucher à une base réelle (voir [installation](docs/installation.md)).

---

## Utiliser vos propres données

```bash
python main.py init-db            # crée db/dynastasie.db (base vide)
python main.py app                # l'interface fonctionne sans aucune source
```

1. **Saisie manuelle** : chrono focus (mot « Focus », sur le dessin), audit hebdomadaire (page Résonnance), objectifs et projets (page Forge), temps d'écran (`python main.py logos --manual`).
2. **Personnalisation** : `cp config/user.toml.example config/user.toml` (fuseau horaire, seuils et poids du score, libellés des modes, piliers actifs) — voir [configuration](docs/configuration.md).
3. **Sources automatiques** (au choix) : copiez `secrets.env.example` vers `~/.config/dynastasie/secrets.env`.

| Source | Ce qu'elle apporte | Secrets (`secrets.env`) | Obtenir la clé |
|---|---|---|---|
| Intervals.icu | charge (CTL/ATL/TSB), HRV, sommeil, pas, activités | `INTERVALS_ICU_ATHLETE_ID`, `INTERVALS_ICU_API_KEY` | [Réglages → Developer Settings](https://intervals.icu/settings) |
| Strava | records personnels | `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` (puis `python main.py strava-auth`) | [Créer une application API](https://www.strava.com/settings/api) |
| Téléphone Android (ADB) | temps d'écran par application | `SAMSUNG_ADB_HOST`, `SAMSUNG_ADB_PORT` | [Débogage sans fil Android](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi) |
| second-brain (`sb`) | tâches et agenda, en lecture (Journal → *Second brain*) | aucun (`scripts/exporter_second_brain.py` sur l'hôte) | voir [configuration](docs/configuration.md#second-brain) |
| Exports bancaires | patrimoine, transactions, budget | aucun (fichiers dans `data/inbox/`) | exports CSV/XLSX de votre banque |

Le détail est dans [docs/configuration.md](docs/configuration.md).

---

## Commandes

| Commande | Effet |
|---|---|
| `python main.py app` | lance l'interface (défaut) |
| `python main.py seed-demo [--db chemin]` | crée la base de démonstration |
| `python main.py init-db` | crée / migre la base |
| `python main.py sync [--only a,b] [--timeout N]` | synchronise chaque source configurée (Intervals.icu, Strava, ADB, finance), isolées ; code de retour 1 si l'une échoue |
| `python main.py vigueur [--full --lookback N] [--only intervals\|strava]` | synchronise Intervals.icu et Strava |
| `python main.py logos [--manual]` | temps d'écran (ADB ou saisie manuelle) |
| `python main.py finance` | résumé financier depuis `data/inbox/` |
| `python main.py strava-auth` | autorisation OAuth Strava |
| `python main.py profile export\|import fichier.json` | sauvegarde / restauration du contenu de profil |
| `python main.py documents import\|export dossier` / `documents list` | documents markdown (notes, rapports) stockés dans la base, hors git |

### Modifier la base depuis un navigateur

L'onglet *Système → SQL* est en lecture seule (`SELECT` uniquement). Pour parcourir et modifier les données avec une interface web, utiliser [`sqlite_web`](https://github.com/coleifer/sqlite-web) (déjà dans `requirements.txt`), **application arrêtée** (un seul écrivain à la fois sur `db/`, voir [installation](docs/installation.md)) :

```bash
python3 scripts/backup_db.py            # sauvegarde vérifiée avant toute modification
source env/bin/activate
sqlite_web db/dynastasie.db             # puis ouvrir http://localhost:8080
```

Options utiles : `-p 8081` (port), `-r` (lecture seule), `-x` (n'ouvre pas le navigateur), `-P` (mot de passe). Un changement de **structure** passe par une migration `db/migrations/NNN_*.sql` plutôt que par l'interface (voir [architecture](docs/architecture.md)).

### Saisir une séance depuis le téléphone

`docker compose up -d api` lance une API et une page installable (PWA) pour saisir une séance de musculation sur mobile, via Tailscale, avec brouillon hors ligne et envoi idempotent. Détails : [docs/installation.md](docs/installation.md#saisie-mobile-pwa-de-séance).

Variables utiles : `DYNASTASIS_DB` (chemin de la base), `DYNASTASIS_CONFIG` (chemin de `user.toml`), `DYNASTASIS_ENV_FILE` (chemin de `secrets.env`).

---

## Documentation

- [Installation](docs/installation.md) — Docker, local, mise à jour, synchronisation planifiée
- [Configuration](docs/configuration.md) — `secrets.env`, `user.toml`, contenu de profil
- [L'interface](docs/interface.md) — habillages, navigation, focus et cadran, en GIF
- [Les piliers](docs/piliers.md) — ce que mesure chaque page et comment le score est calculé
- [Architecture](docs/architecture.md) — schéma de données, flux, migrations
- [FAQ](docs/faq.md)
- [Contribuer](CONTRIBUTING.md) · [Journal des changements](CHANGELOG.md)

## Licence

Voir [LICENSE](LICENSE).
