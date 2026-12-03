-- Coût physiologique local des séances de force (src/core/charge/force.py), une ligne par séance PWA.
-- Additive : calculée en parallèle d'Intervals.icu, rien ne bascule. La readiness n'est pas stockée
-- (recalculée à la lecture à partir de charge_locale, de cette table et de vigueur_entries.hrv).
CREATE TABLE IF NOT EXISTS charge_force_locale (
    session_id   INTEGER PRIMARY KEY REFERENCES workout_sessions(id) ON DELETE CASCADE,
    date_entry   TEXT NOT NULL,
    charge       REAL NOT NULL,                -- UA, non comparable à un TSS d'endurance
    methode      TEXT NOT NULL,                -- vbt | rpe | type_f | defaut | mixte | isometrie | srpe | aucune
    confiance    TEXT NOT NULL,                -- élevé | moyen | faible | nul
    flags        TEXT NOT NULL DEFAULT '',     -- drapeaux d'anomalie séparés par des virgules
    version_algo TEXT NOT NULL,
    calcule_le   TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_charge_force_locale_date ON charge_force_locale(date_entry);

-- Type d'activité Intervals (Run, WeightTraining…) : sert à reproduire la règle du CTL d'Intervals
-- (Workout et WeightTraining hors CTL). `intervals_activities` ne couvre pas tout l'historique.
ALTER TABLE charge_locale ADD COLUMN type TEXT;
