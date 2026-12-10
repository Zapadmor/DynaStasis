-- Coach d'entraînement (docs/coach.md).
-- Détail des activités Intervals.icu, nécessaire aux volumes, aux zones et à la charge prévue.
ALTER TABLE intervals_activities ADD COLUMN distance_m REAL;
ALTER TABLE intervals_activities ADD COLUMN elapsed_s REAL;
ALTER TABLE intervals_activities ADD COLUMN fc_moyenne REAL;
ALTER TABLE intervals_activities ADD COLUMN zones_fc_json TEXT;   -- secondes par zone de FC (liste JSON)
ALTER TABLE intervals_activities ADD COLUMN rpe REAL;
ALTER TABLE intervals_activities ADD COLUMN fc_repos REAL;
ALTER TABLE intervals_activities ADD COLUMN fc_max REAL;
ALTER TABLE intervals_activities ADD COLUMN fc_seuil REAL;

-- Correction de la charge quand la FC ne couvre pas toute la séance (`charge` reste inchangée).
ALTER TABLE charge_locale ADD COLUMN couverture_fc REAL;    -- part du temps en mouvement avec FC, 0 à 1
ALTER TABLE charge_locale ADD COLUMN tss_allure_brut REAL;  -- charge d'allure, avant recalage personnel

CREATE TABLE IF NOT EXISTS coach_plans (
    id            INTEGER PRIMARY KEY,
    type          TEXT    NOT NULL CHECK (type IN ('plan', 'decharge', 'repli')),
    statut        TEXT    NOT NULL CHECK (statut IN ('propose', 'applique', 'remplace', 'ecarte', 'echec')),
    debut         TEXT    NOT NULL,
    fin           TEXT    NOT NULL,
    contenu_json  TEXT    NOT NULL DEFAULT '{}',
    contexte_json TEXT    NOT NULL DEFAULT '{}',
    corrections   INTEGER NOT NULL DEFAULT 0,   -- allers-retours avec le validateur
    message       TEXT,                         -- motif du dernier échec (génération ou écriture)
    cree_le       TEXT    NOT NULL,
    applique_le   TEXT
);
CREATE INDEX IF NOT EXISTS idx_coach_plans_statut ON coach_plans(statut, debut);

-- Séances des plans appliqués : prévu, puis réalisé.
CREATE TABLE IF NOT EXISTS coach_seances (
    id            INTEGER PRIMARY KEY,
    plan_id       INTEGER NOT NULL REFERENCES coach_plans(id) ON DELETE CASCADE,
    seance_id     TEXT    NOT NULL,
    date_jour     TEXT    NOT NULL,
    debut         TEXT    NOT NULL,
    fin           TEXT    NOT NULL,
    sport         TEXT    NOT NULL,
    role          TEXT    NOT NULL,
    titre         TEXT    NOT NULL,
    contenu_json  TEXT    NOT NULL,
    rpe_prevu     REAL,
    charge_prevue REAL,
    seance_repere INTEGER NOT NULL DEFAULT 0,
    repli         INTEGER NOT NULL DEFAULT 0,
    statut        TEXT    NOT NULL DEFAULT 'prevue' CHECK (statut IN ('prevue', 'faite', 'arretee', 'ratee')),
    rpe_reel      REAL    CHECK (rpe_reel BETWEEN 1 AND 10),
    allure        TEXT,
    fc_moyenne    REAL,
    commentaire   TEXT,
    UNIQUE (plan_id, seance_id)
);
CREATE INDEX IF NOT EXISTS idx_coach_seances_date ON coach_seances(date_jour);

CREATE TABLE IF NOT EXISTS coach_bien_etre (
    date_jour        TEXT PRIMARY KEY,
    douleur_lombaire INTEGER NOT NULL CHECK (douleur_lombaire BETWEEN 0 AND 10)
);

CREATE TABLE IF NOT EXISTS coach_tests (
    nom       TEXT NOT NULL,
    date_test TEXT NOT NULL,
    valeur    REAL NOT NULL,
    PRIMARY KEY (nom, date_test)
);

-- Test posé dans un plan tenu à la main : le coach ne le reprogramme pas en attendant le résultat.
CREATE TABLE IF NOT EXISTS coach_tests_prevus (
    nom         TEXT NOT NULL,
    date_prevue TEXT NOT NULL,
    PRIMARY KEY (nom, date_prevue)
);
