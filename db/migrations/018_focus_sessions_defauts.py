"""Aligne `focus_sessions` sur `schema.sql` (bases créées avant la correction).

- `source`     : défaut 'local_cli' (l'ancien 'local' était refusé par le CHECK de la colonne) ;
- `created_at` : heure locale, comme le reste de la base (l'ancien défaut était en UTC) ;
- `piliers`    : remis à sa place dans l'ordre des colonnes.

SQLite ne modifie pas le défaut d'une colonne : la table est reconstruite et ses lignes recopiées
telles quelles. Migration Python et non SQL : le runner ignore les erreurs « no such column » des
fichiers SQL, ce qui transformerait une copie ratée suivie du DROP en perte de données.

Garde-fous : table absente, déjà alignée ou incomplète (colonnes manquantes) -> rien n'est fait ;
nombre de lignes vérifié avant de supprimer l'ancienne table. Les vues sont supprimées puis
recréées par le runner ; les clés étrangères sont suspendues par le runner.
"""

from __future__ import annotations

import sqlite3

COLONNES = (
    "id",
    "numero_session",
    "date_session",
    "heure_debut",
    "heure_fin",
    "duree_min",
    "heures_manuelles",
    "channel",
    "piliers",
    "source",
    "semaine_id",
    "created_at",
)

NOUVELLE_TABLE = """
CREATE TABLE focus_sessions__new (
    id                  INTEGER PRIMARY KEY,
    numero_session      INTEGER UNIQUE,
    date_session        TEXT    NOT NULL,
    heure_debut         TEXT    NOT NULL,
    heure_fin           TEXT,
    duree_min           REAL,
    heures_manuelles    REAL,
    channel             TEXT    DEFAULT 'local',
    piliers             TEXT,   -- pilier(s) taggés, CSV parmi FORGE/LOGOS/VIGUEUR/RESONNANCE/SYSTEME
    source              TEXT    NOT NULL DEFAULT 'local_cli'
                         CHECK (source IN ('discord_wrk','local_cli','manual')),
    semaine_id          INTEGER REFERENCES semaines_audit(id),
    created_at          TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (date_session, heure_debut, source)
)
"""


def _colonnes(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Nom -> défaut, dans l'ordre de la table."""
    return {r[1]: r[4] for r in conn.execute("PRAGMA table_info(focus_sessions)")}


def apply(conn: sqlite3.Connection) -> None:
    actuelles = _colonnes(conn)
    if set(actuelles) != set(COLONNES):
        return  # table absente ou de forme inattendue : on ne touche à rien
    deja_alignee = (
        tuple(actuelles) == COLONNES
        and actuelles["source"] == "'local_cli'"
        and "localtime" in (actuelles["created_at"] or "")
    )
    if deja_alignee:
        return

    liste = ", ".join(COLONNES)
    avant = conn.execute("SELECT COUNT(*) FROM focus_sessions").fetchone()[0]
    conn.execute("DROP TABLE IF EXISTS focus_sessions__new")
    conn.execute(NOUVELLE_TABLE)
    conn.execute(f"INSERT INTO focus_sessions__new ({liste}) SELECT {liste} FROM focus_sessions")
    apres = conn.execute("SELECT COUNT(*) FROM focus_sessions__new").fetchone()[0]
    if apres != avant:
        conn.execute("DROP TABLE focus_sessions__new")
        raise sqlite3.IntegrityError(f"focus_sessions : {apres} lignes copiées sur {avant}")
    conn.execute("DROP TABLE focus_sessions")
    conn.execute("ALTER TABLE focus_sessions__new RENAME TO focus_sessions")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_focus_date ON focus_sessions(date_session DESC)")
