# Coach d'entraînement

Le code mesure, le modèle compose, le code vérifie. Un plan de 14 jours est généré par la CLI `claude`, refusé
s'il viole une règle de `config/coach.yaml` (deux corrections au plus), puis proposé. Il n'est écrit dans
l'agenda de second-brain qu'après « Appliquer » (réglage `ecriture: proposition`).

## Mise en route

1. `cp config/coach.yaml.example config/coach.yaml` (ignoré par git), puis adapter objectifs, matériel et horaires.
   Tout le fichier est transmis au modèle, sauf `jours_marques`, `generation` et `ecriture` : aucun nom ni employeur
   ailleurs.
2. `python main.py charge --jours 180` : remplit la couverture FC et la charge d'allure des activités déjà calculées.
3. `python main.py coach etat` : forme, charge par axe, phase, validations en attente.
4. Saisir les tests (Vigueur → Coach → Tests, ou `main.py coach test NOM AAAA-MM-JJ [VALEUR]`). Sans valeur, le test est seulement prévu : le coach ne le reprogramme pas et prescrit au RPE en attendant le résultat. Les tests de `tests.debut_mesocycle` (maxima de force) doivent être mesurés en S1 de chaque mésocycle : le validateur refuse une S1 sans séance de test de force, sauf s'ils ont été mesurés ou prévus depuis la semaine précédente.
5. `sudo bash scripts/systemd/install.sh` : relais de l'interface et timers (si `config/coach.yaml` existe).

Prérequis sur l'hôte : `sb` connecté à Google (`sb calendar auth`) et la CLI `claude` connectée
(`generation.claude_config_dir` pour un autre dossier de compte).

## Commandes (sur l'hôte)

| Commande | Effet |
|---|---|
| `coach etat` | état, sans rien écrire |
| `coach plan [--decharge] [--contexte] [--si-necessaire]` | génère une proposition ; `--contexte` affiche ce qui serait envoyé |
| `coach appliquer [ID]` | écrit la proposition dans l'agenda « Second Brain » |
| `coach matin` | feu du jour ; orange : repli proposé ; rouge : repli et décharge proposés |
| `coach ecarter ID` | refuse une proposition ou classe un échec |

Timers : `dynastasie-coach-plan` chaque dimanche à 19 h, avec `--si-necessaire` (un plan de 14 jours suffit
une semaine sur deux) ; `dynastasie-coach-matin` à 7 h 20, après la synchro de 7 h. Une séance avant 7 h 20
ne peut pas être adaptée le jour même. Depuis l'interface, les boutons déposent `data/coach_request.json`,
traité par `dynastasie-coach.path` (`scripts/handle_coach_request.sh`).

## Données

- Charge d'endurance **corrigée** (`src/core/charge/correction.py`) : la HRSS ne compte que les secondes avec FC.
  Couverture ≥ 80 % : HRSS / couverture ; sinon, en course : charge d'allure × facteur personnel (médiane sur les
  courses bien couvertes des 180 derniers jours, au moins 5) ; sinon HRSS brute, marquée incomplète. La colonne
  `charge_locale.charge` et les courbes CTL/ATL ne changent pas.
- Force : UA de `charge_force_locale`. Les deux axes ont chacun leur plafond ; jamais additionnés.
- Charge prévue d'une séance : calculée par le code (`charge_prevue.py`), pas déclarée par le modèle.
- Créneaux : export de `sb` sur 16 jours (`scripts/exporter_second_brain.py --jours 16`), occupations moins une
  marge de trajet ; les événements `[Coach]` sont ignorés. Au-delà de `connu_jusqu_au` (horizon de `sb`, 14 jours),
  aucune planification : un jour inconnu semblerait libre. La fenêtre commence le lundi suivant si l'agenda la couvre,
  sinon demain.
- Tables (migration 020) : `coach_plans`, `coach_seances` (prévu et ressenti), `coach_bien_etre`, `coach_tests`, `coach_tests_prevus`.

## Validateur

Créneau libre, plage horaire, durée = fin − début, chevauchements, matériel, identifiants uniques, jours
d'examen, jour d'objectif, indisponibilités, séances clés (nombre, 48 h d'écart, règle d'arrêt et repli),
biquotidiens, jambes lourdes, soulevé de terre et lombaires, charge par axe, progression des km (semaine 2
comparée à la semaine 1 du plan), sortie longue, part en Z1-Z2, pic de durée, planchers. Un plancher hors
d'atteinte (matériel absent, plafond de charge ou de progression) devient une alerte au lieu de bloquer
tous les plans.

## Écriture dans l'agenda

`sb calendar delete --match "[Coach]"` sur les jours du plan (jamais aujourd'hui ni avant), puis
`sb calendar restore`, puis `sb calendar sync`. Relancer après un échec ne crée pas de doublon.
Limites : un événement `[Coach]` déplacé à la main est remplacé à l'application suivante ; `restore` est
détourné de son usage, une mise à jour de `sb` peut casser l'écriture.

## Montre (Intervals.icu)

Avec `montre: intervals` dans `config/coach.yaml`, « Appliquer » crée aussi les séances dans le calendrier
d'Intervals.icu (`POST /athlete/{id}/events/bulk?upsert=true`, catégorie `WORKOUT`, `external_id` préfixé
`dynastasis-coach-`). Intervals.icu les envoie à la montre si « Upload planned workouts » est coché dans ses
réglages (annonce du forum Intervals.icu, 2022 : environ la semaine à venir, filtrée par type de séance).

- Course, vélo et natation : le modèle décrit des `etapes` (durée ou distance, cible d'allure, de zone ou de % de
  FC seuil), traduites par `src/core/coach/intervals.py` dans la syntaxe du constructeur de séances
  (`- 1000mtr 3:40/km-3:45/km Pace`, `5x`, `- 15m Z1-Z2 HR`). Le validateur refuse une séance d'endurance sans
  étapes, ou dont les étapes ne font pas sa durée à 5 minutes près.
- Force et autres : séance au calendrier avec les consignes en texte, sans étapes.
- L'heure est dans le nom (« 07:00 Footing ») : les séances prévues sont posées à minuit, comme dans les
  exemples de l'API.
- Avant d'écrire, les séances du coach à partir du premier jour du plan sont supprimées (repérées par
  `external_id`) ; les autres séances du calendrier ne sont jamais touchées. Repli : la séance du jour est
  mise à jour avec sa version de repli, en texte.

Non vérifié : un utilisateur du forum rapporte que des séances créées par l'API n'arrivaient pas sur Garmin ;
pour les autres montres, à tester avec une séance d'essai.

## « À valider »

En tête du feuillet d'accueil, du plus urgent au moins urgent : repli du jour, plan ou décharge proposés
(« à appliquer avant le … »), échecs, séances passées sans ressenti, douleur lombaire non saisie. Chaque
ligne ouvre Vigueur → Coach. Rien ne s'affiche si le coach n'est pas configuré.

## Hypothèses non validées

Seuil de couverture de 80 %, facteur allure → HRSS calé surtout sur des courses d'été, FC représentatives
de la charge prévue (`charge.fc_facile`, `charge.fc_intense`), UA par minute pour la force. La readiness
locale est affichée et transmise, elle ne déclenche rien.

## Piscines et heures de préférence

- `lieux` dit où vous êtes par période ; `piscines` donne, pour chaque lieu, les heures d'ouverture
  (période normale, périodes de vacances, fermetures, jours fériés). Le modèle ne reçoit ni les lieux ni
  les piscines : seulement, pour chaque jour, les plages d'ouverture (`creneaux[jour].piscine`).
  Une séance de natation hors de ces plages est refusée. Sans lieu connu pour un jour, rien n'est imposé.
- `preferences_horaires.grosses_seances` : plage de départ conseillée des séances clés et de la force
  lourde. Le validateur prévient, sans refuser, quand une de ces séances démarre ailleurs alors qu'un
  créneau du jour permettait de démarrer dans la plage.
- Chaque description de séance fait au moins 80 caractères : but, échauffement, corps chiffré, retour au
  calme, lieu ou matériel. Une description plus courte fait refuser le plan.
