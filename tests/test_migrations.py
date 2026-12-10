"""Migrations numérotées : base vide, ancienne base, idempotence."""

from __future__ import annotations

import sqlite3

import pytest

from src.database import connection


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setattr(connection, "DB_PATH", path)
    return path


def _columns(db_path, table):
    with sqlite3.connect(db_path) as conn:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _version(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def _create_legacy_db(path):
    """Base d'avant les migrations : colonnes manquantes, ancien nom friction_score."""
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE semaines_audit (
                id INTEGER PRIMARY KEY,
                week_start TEXT NOT NULL UNIQUE,
                week_label TEXT NOT NULL,
                friction_score REAL,
                mode_actif TEXT
            );
            CREATE TABLE vigueur_entries (
                id INTEGER PRIMARY KEY,
                date_entry TEXT NOT NULL UNIQUE,
                ctl REAL
            );
            CREATE TABLE npt_personnes (id INTEGER PRIMARY KEY, prenom TEXT NOT NULL);
            CREATE TABLE npt_notes (
                id INTEGER PRIMARY KEY,
                personne_id INTEGER NOT NULL,
                date_note TEXT,
                contenu TEXT NOT NULL
            );
            INSERT INTO semaines_audit (week_start, week_label, friction_score, mode_actif)
                VALUES ('2026-01-05', 'S02', 42.5, 'Cours');
            INSERT INTO vigueur_entries (date_entry, ctl) VALUES ('2026-01-05', 50);
            """
        )


def test_migration_files_are_numbered_without_gap():
    numbers = [n for n, _ in connection._migration_files()]
    assert numbers == list(range(1, len(numbers) + 1))
    assert connection.latest_version() == numbers[-1]


def test_empty_db_reaches_latest_version(tmp_db):
    connection.init_db()
    assert _version(tmp_db) == connection.latest_version()
    assert {"hrv", "sleep_min", "steps"} <= _columns(tmp_db, "vigueur_entries")
    assert {"score_semaine", "is_frozen", "hrv_delta_s1"} <= _columns(tmp_db, "semaines_audit")
    assert "friction_score" not in _columns(tmp_db, "semaines_audit")
    assert "m1_note_recuperation" in _columns(tmp_db, "audit_annuel")
    with sqlite3.connect(tmp_db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        conn.execute("SELECT * FROM v_score_semaine").fetchall()
        conn.execute("SELECT * FROM v_progression_quotidienne").fetchall()
    assert {"system_freezes", "sync_checkpoints", "npt_personnes"} <= tables


def test_legacy_db_reaches_latest_version_and_keeps_data(tmp_db):
    _create_legacy_db(tmp_db)
    assert _version(tmp_db) == 0

    connection.init_db()

    assert _version(tmp_db) == connection.latest_version()
    assert {"hrv", "rhr", "sleep_min", "steps"} <= _columns(tmp_db, "vigueur_entries")
    assert "source" in _columns(tmp_db, "npt_notes")
    assert {"score_semaine", "is_frozen"} <= _columns(tmp_db, "semaines_audit")
    with sqlite3.connect(tmp_db) as conn:
        row = conn.execute("SELECT score_semaine, is_frozen FROM semaines_audit").fetchone()
        assert conn.execute("SELECT ctl FROM vigueur_entries").fetchone() == (50,)
    assert row == (42.5, 0)


def test_migrations_are_idempotent(tmp_db):
    connection.init_db()
    with sqlite3.connect(tmp_db) as conn:
        before = conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    # rejeu forcé de toutes les migrations sur une base déjà à jour
    with sqlite3.connect(tmp_db) as conn:
        conn.execute("PRAGMA user_version = 0")
    connection.init_db()
    with sqlite3.connect(tmp_db) as conn:
        after = conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    assert _version(tmp_db) == connection.latest_version()
    assert after == before


def test_only_pending_migrations_are_applied(tmp_db):
    connection.init_db()
    with sqlite3.connect(tmp_db) as conn:
        conn.execute("DROP TABLE system_freezes")
    connection.init_db()  # version déjà à jour : 003 n'est pas rejouée
    with sqlite3.connect(tmp_db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "system_freezes" not in tables


def test_failing_migration_keeps_previous_version(tmp_db, tmp_path, monkeypatch):
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);\n", encoding="utf-8")
    (mig / "002_ko.sql").write_text("CREATE TABLE b (x INTEGER);\nSELEKT 1;\n", encoding="utf-8")
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", mig)
    with sqlite3.connect(tmp_db) as conn:
        with pytest.raises(sqlite3.OperationalError):
            connection._run_migrations(conn)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_migration_008_sur_base_existante_en_version_7(db):
    """Régression : schema.sql s'exécute avant les migrations, il ne doit pas référencer
    des colonnes qu'une migration n'a pas encore ajoutées."""
    with sqlite3.connect(db) as conn:
        conn.execute("DROP INDEX idx_ws_client_uuid")
        conn.execute("ALTER TABLE workout_sessions DROP COLUMN client_uuid")
        conn.execute("ALTER TABLE workout_session_sets DROP COLUMN rpe")
        conn.execute("PRAGMA user_version = 7")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 8
    assert "client_uuid" in _columns(db, "workout_sessions")
    assert "rpe" in _columns(db, "workout_session_sets")
    with sqlite3.connect(db) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_ws_client_uuid" in names


def test_migration_009_sur_base_existante_en_version_8(db):
    """Les vues du score référencent workout_min : schema.sql s'exécute avant la migration."""
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW IF EXISTS v_score_semaine")
        for v in [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")]:
            conn.execute(f'DROP VIEW IF EXISTS "{v}"')
        conn.execute("ALTER TABLE exercise_library DROP COLUMN unit")
        conn.execute("ALTER TABLE workout_session_sets DROP COLUMN duration_s")
        conn.execute("ALTER TABLE workout_session_sets DROP COLUMN emom_minute")
        conn.execute("ALTER TABLE workout_sessions DROP COLUMN duration_min")
        conn.execute("ALTER TABLE vigueur_entries DROP COLUMN workout_min")
        conn.execute("PRAGMA user_version = 8")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 9
    assert "unit" in _columns(db, "exercise_library")
    assert {"duration_s", "emom_minute"} <= _columns(db, "workout_session_sets")
    assert "duration_min" in _columns(db, "workout_sessions")
    assert "workout_min" in _columns(db, "vigueur_entries")


def test_migration_010_fixe_la_fraction_des_pompes_sur_base_existante(db):
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE exercise_library DROP COLUMN rep_factor")
        conn.execute("ALTER TABLE exercise_library DROP COLUMN bw_fraction")
        conn.execute(
            "INSERT INTO exercise_library (name, load_formula) VALUES ('Push Up', 'bw_plus_weight')"
        )
        conn.execute(
            "INSERT INTO exercise_library (name, load_formula) VALUES ('Pull Up', 'bw_plus_weight')"
        )
        conn.execute("PRAGMA user_version = 9")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 10
    with sqlite3.connect(db) as conn:
        rows = dict(conn.execute("SELECT name, bw_fraction FROM exercise_library"))
        factors = {r[0] for r in conn.execute("SELECT rep_factor FROM exercise_library")}
    assert rows == {"Push Up": 0.7, "Pull Up": 1.0}
    assert factors == {1.0}


def test_migration_011_cree_les_tables_du_compteur_sur_base_en_version_10(db):
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TABLE intervals_activities")
        conn.execute("DROP TABLE training_counter")
        conn.execute("PRAGMA user_version = 10")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 11
    assert {"id", "start_local", "date_entry", "moving_time_s"} <= _columns(
        db, "intervals_activities"
    )
    assert {"baseline_count", "baseline_date", "first_session_id"} <= _columns(
        db, "training_counter"
    )
    with sqlite3.connect(db) as conn:  # aucune valeur personnelle livrée dans le dépôt
        assert conn.execute("SELECT COUNT(*) FROM training_counter").fetchone()[0] == 0


def test_migration_012_ajoute_le_cote_sur_base_en_version_11(db):
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE workout_session_sets DROP COLUMN side")
        conn.execute("PRAGMA user_version = 11")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 12
    assert "side" in _columns(db, "workout_session_sets")


def test_migration_013_cree_les_index_des_seances_sur_base_en_version_12(db):
    with sqlite3.connect(db) as conn:
        for idx in ("idx_wss_session_ex", "idx_wse_session", "idx_wse_exercise"):
            conn.execute(f"DROP INDEX {idx}")
        conn.execute("PRAGMA user_version = 12")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 13
    with sqlite3.connect(db) as conn:
        noms = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"idx_wss_session_ex", "idx_wse_session", "idx_wse_exercise"} <= noms


def test_migration_015_ajoute_superset_et_tempo_sur_base_en_version_14(db):
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE workout_session_exercises DROP COLUMN superset_group")
        conn.execute("ALTER TABLE workout_session_sets DROP COLUMN tempo")
        conn.execute("PRAGMA user_version = 14")
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 15
    assert "superset_group" in _columns(db, "workout_session_exercises")
    assert "tempo" in _columns(db, "workout_session_sets")


def test_migration_016_fusionne_wrist_curl_et_porte_l_equipement(db):
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE workout_session_exercises DROP COLUMN equipment")
        conn.execute("PRAGMA user_version = 15")
        conn.execute(
            "INSERT INTO exercise_library (id, name) VALUES (9001, 'Wrist curl (barbell)')"
        )
        conn.execute(
            "INSERT INTO exercise_library (id, name) VALUES (9002, 'Wrist curl (dumbell)')"
        )
        conn.execute(
            "INSERT INTO workout_sessions (id, date_entry, name) VALUES (9001, '2026-01-01', 's')"
        )
        for i, ex in enumerate((9001, 9002), start=1):
            conn.execute(
                "INSERT INTO workout_session_exercises (session_id, exercise_id, position) VALUES (9001, ?, ?)",
                (ex, i),
            )
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 16
    with sqlite3.connect(db) as conn:
        noms = [
            r[0] for r in conn.execute("SELECT name FROM exercise_library WHERE id IN (9001, 9002)")
        ]
        assert noms == ["Wrist curl"]
        rows = conn.execute(
            "SELECT exercise_id, equipment FROM workout_session_exercises WHERE session_id = 9001 ORDER BY position"
        ).fetchall()
    assert rows == [(9001, "barbell"), (9001, "dumbbell")]


def test_migration_018_aligne_les_defauts_de_focus_sessions(db):
    """Table d'avant la correction (défaut 'local', created_at UTC, piliers en dernier) : reconstruite,
    lignes et vues conservées."""
    with sqlite3.connect(db) as conn:
        conn.executescript(
            """
            DROP VIEW IF EXISTS v_deep_focus_hebdo;
            DROP VIEW IF EXISTS v_progression_quotidienne;
            DROP TABLE focus_sessions;
            CREATE TABLE focus_sessions (
                id INTEGER PRIMARY KEY, numero_session INTEGER UNIQUE,
                date_session TEXT NOT NULL, heure_debut TEXT NOT NULL, heure_fin TEXT,
                duree_min REAL, heures_manuelles REAL, channel TEXT DEFAULT 'local',
                source TEXT NOT NULL DEFAULT 'local'
                    CHECK (source IN ('discord_wrk','local_cli','manual')),
                semaine_id INTEGER REFERENCES semaines_audit(id),
                created_at TEXT NOT NULL DEFAULT (datetime('now')), piliers TEXT,
                UNIQUE (date_session, heure_debut, source)
            );
            INSERT INTO focus_sessions (numero_session, date_session, heure_debut, duree_min,
                source, created_at, piliers)
                VALUES (1, '2026-01-05', '09:00', 50, 'discord_wrk', '2026-01-05 08:00:00', 'FORGE');
            PRAGMA user_version = 17;
            """
        )
    connection.init_db()
    assert _version(db) == connection.latest_version() >= 18
    with sqlite3.connect(db) as conn:
        cols = {r[1]: r[4] for r in conn.execute("PRAGMA table_info(focus_sessions)")}
        assert cols["source"] == "'local_cli'"
        assert "localtime" in cols["created_at"]
        assert list(cols).index("piliers") < list(cols).index("source")
        ligne = conn.execute(
            "SELECT numero_session, source, created_at, piliers FROM focus_sessions"
        ).fetchone()
        assert ligne == (1, "discord_wrk", "2026-01-05 08:00:00", "FORGE")
        conn.execute(
            "INSERT INTO focus_sessions (date_session, heure_debut) VALUES ('2026-01-06', '10:00')"
        )
        assert conn.execute(
            "SELECT source FROM focus_sessions WHERE date_session = '2026-01-06'"
        ).fetchone() == ("local_cli",)
        vues = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}
        assert {"v_deep_focus_hebdo", "v_progression_quotidienne"} <= vues
        assert conn.execute("SELECT COUNT(*) FROM v_deep_focus_hebdo").fetchone()[0] >= 1


def test_migration_019_ajoute_masque_sans_toucher_aux_exercices(db):
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE exercise_library DROP COLUMN masque")
        conn.execute("INSERT INTO exercise_library (name) VALUES ('Squat')")
        conn.execute("PRAGMA user_version = 18")
    connection.init_db()
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT name, masque FROM exercise_library").fetchall() == [
            ("Squat", 0)
        ]


def test_migration_020_coach_garde_les_activites(db):
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO intervals_activities (id, start_local, date_entry, type)"
            " VALUES ('a', '2026-12-01T08:00:00', '2026-12-01', 'Run')"
        )
        conn.execute("PRAGMA user_version = 19")
    connection.init_db()
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] >= 20
        assert conn.execute("SELECT type, distance_m FROM intervals_activities").fetchall() == [
            ("Run", None)
        ]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(charge_locale)")}
        assert {"couverture_fc", "tss_allure_brut"} <= cols
        for table in ("coach_plans", "coach_seances", "coach_bien_etre", "coach_tests"):
            conn.execute(f"SELECT * FROM {table}")
