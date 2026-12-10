"""Branchement du calcul local du stress physiologique : stockage, service, synchro. Données synthétiques."""

from __future__ import annotations

import datetime

import pytest

from bots import vigueur_bot
from src.core.charge import stockage
from src.core.charge.force import VERSION_ALGO_FORCE
from src.services import charge_locale as svc

PARAMS = {"icu_resting_hr": 50, "athlete_max_hr": 190, "lthr": 170}


def _act(aid, date, typ="Run", hr=True, **extra):
    return {
        "id": aid,
        "start_date_local": f"{date}T08:00:00",
        "type": typ,
        "has_heartrate": hr,
        **PARAMS,
        **extra,
    }


class FakeClient:
    """1 h à la FC seuil, en mouvement : HRSS = 100."""

    def __init__(self, activities=(), fail=()):
        self.activities = list(activities)
        self.fail = set(fail)
        self.appels = []

    def get_activities(self, lookback_days=180, **_):
        return self.activities

    def get_activity_streams(self, aid, types):
        self.appels.append(aid)
        if aid in self.fail:
            raise RuntimeError("HTTP 500")
        n = 3600
        return [
            {"type": "time", "data": list(range(n))},
            {"type": "heartrate", "data": [170] * n},
            {"type": "velocity_smooth", "data": [3.0] * n},
        ]


def _intervals_row(conn, aid, date, typ):
    conn.execute(
        "INSERT INTO intervals_activities (id, start_local, date_entry, type) VALUES (?, ?, ?, ?)",
        (aid, f"{date}T08:00:00", date, typ),
    )


def _seance(conn, sid, date, weight=100.0, reps=5, n_sets=3, rpe=None):
    conn.execute(
        "INSERT OR IGNORE INTO exercise_library (id, name, load_formula) VALUES (1, 'Squat', 'weight')"
    )
    conn.execute(
        "INSERT INTO workout_sessions (id, date_entry, name) VALUES (?, ?, 's')", (sid, date)
    )
    conn.execute(
        "INSERT INTO workout_session_exercises (id, session_id, exercise_id, position) VALUES (?, ?, 1, 1)",
        (sid, sid),
    )
    for i in range(n_sets):
        conn.execute(
            "INSERT INTO workout_session_sets (session_ex_id, set_index, set_type, weight_kg, reps,"
            " completed, rpe) VALUES (?, ?, '1', ?, ?, 1, ?)",
            (sid, i, weight, reps, rpe),
        )


# ── Paramètres et flux ─────────────────────────────────────────────


def test_hr_params_complets_et_coherents():
    p = svc.hr_params(PARAMS)
    assert (p.rest_hr, p.max_hr, p.lthr) == (50, 190, 170)
    assert svc.hr_params({**PARAMS, "lthr": None}) is None
    assert svc.hr_params({**PARAMS, "lthr": 200}) is None  # seuil au-dessus de la FC max


def test_streams_en_dict():
    assert svc.streams_en_dict([{"type": "heartrate", "data": [1, 2]}, {"type": "time"}]) == {
        "heartrate": [1, 2],
        "time": [],
    }


# ── Endurance ──────────────────────────────────────────────────────


def test_calculer_endurance_stocke_et_ne_recalcule_pas(conn):
    client = FakeClient([_act("a1", "2026-11-02"), _act("a2", "2026-11-03", "Swim", hr=False)])
    b = svc.calculer_endurance(client)
    assert (b.calculees, b.sans_fc, b.erreurs) == (1, 1, [])
    rows = {r["activity_id"]: dict(r) for r in conn.execute("SELECT * FROM charge_locale")}
    assert rows["a1"]["charge"] == pytest.approx(100.0, rel=1e-3)
    assert rows["a1"]["methode"] == "hrss"
    assert (rows["a2"]["charge"], rows["a2"]["methode"]) == (0.0, "aucune")
    assert client.appels == ["a1"]  # pas de flux demandé sans FC

    svc.calculer_endurance(client)
    assert client.appels == ["a1"]  # déjà calculées : aucun nouvel appel
    svc.calculer_endurance(client, recalculer=True)
    assert client.appels == ["a1", "a1"]


def test_calculer_endurance_isole_les_erreurs_et_limite(conn):
    acts = [_act(f"a{i}", f"2026-11-0{i}") for i in range(1, 5)]
    b = svc.calculer_endurance(FakeClient(acts, fail={"a1"}), limite=3)
    assert b.calculees == 2 and len(b.erreurs) == 1 and b.restantes == 1
    assert conn.execute("SELECT COUNT(*) FROM charge_locale").fetchone()[0] == 2


def test_charge_ctl_exclut_la_musculation(conn):
    """Type lu dans l'activité de l'API : `intervals_activities` ne couvre pas tout l'historique."""
    svc.calculer_endurance(
        FakeClient(
            [
                _act(a, "2026-11-02", t)
                for a, t in (("r", "Run"), ("w", "WeightTraining"), ("x", "Workout"))
            ]
        )
    )
    assert stockage.charge_locale_par_jour(conn)["2026-11-02"] == pytest.approx(300, rel=1e-3)
    assert stockage.charge_locale_par_jour_ctl(conn)["2026-11-02"] == pytest.approx(100, rel=1e-3)


def test_charge_ctl_type_repli_sur_intervals_activities(conn):
    """Ligne écrite sans type (ancienne version) : le type vient de `intervals_activities`."""
    from src.core.charge.endurance import ChargeLocale

    _intervals_row(conn, "w", "2026-11-02", "WeightTraining")
    for aid in ("w", "inconnu"):
        stockage.enregistrer_charge_locale(
            conn, aid, "2026-11-02", ChargeLocale(10.0, "hrss", "haute", False)
        )
    assert stockage.charge_locale_par_jour_ctl(conn) == {"2026-11-02": 10.0}


# ── Force ─────────────────────────────────────────────────────────


def test_calculer_force_stocke_chaque_seance(conn):
    _seance(conn, 1, "2026-11-02")
    _seance(conn, 2, "2026-11-04", rpe=9)
    conn.commit()
    assert svc.calculer_force() == 2
    rows = {r["session_id"]: dict(r) for r in conn.execute("SELECT * FROM charge_force_locale")}
    assert rows[1]["methode"] == "defaut" and rows[1]["confiance"] == "faible"
    assert rows[2]["methode"] == "rpe"
    assert rows[1]["charge"] > 0 and rows[1]["version_algo"] == VERSION_ALGO_FORCE
    assert stockage.repartition_confiance_force(conn) == {"faible": 1, "moyen": 1}


def test_calculer_force_suit_les_editions_et_suppressions(conn):
    _seance(conn, 1, "2026-11-02")
    conn.commit()
    svc.calculer_force()
    avant = conn.execute("SELECT charge FROM charge_force_locale").fetchone()[0]
    conn.execute("UPDATE workout_session_sets SET weight_kg = 120")
    conn.commit()
    svc.calculer_force()
    assert conn.execute("SELECT charge FROM charge_force_locale").fetchone()[0] > avant
    conn.execute("DELETE FROM workout_session_sets")
    conn.execute("DELETE FROM workout_session_exercises")
    conn.execute("DELETE FROM workout_sessions")
    conn.commit()
    svc.calculer_force()
    assert conn.execute("SELECT COUNT(*) FROM charge_force_locale").fetchone()[0] == 0


# ── Courbes ───────────────────────────────────────────────────────


def test_courbes_vide_sans_calcul(conn):
    assert svc.courbes(conn).empty


def test_courbes_graine_intervals_et_readiness(conn, monkeypatch):
    jour0 = datetime.date(2026, 11, 1)
    monkeypatch.setattr(svc, "today_local", lambda: jour0 + datetime.timedelta(days=20))
    conn.execute(
        "INSERT INTO vigueur_entries (date_entry, ctl, atl, tsb, hrv) VALUES (?, 40, 45, -5, 60)",
        (jour0.isoformat(),),
    )
    for i in range(1, 21):
        d = (jour0 + datetime.timedelta(days=i)).isoformat()
        conn.execute(
            "INSERT INTO vigueur_entries (date_entry, ctl, atl, tsb, hrv) VALUES (?, 40, 40, 0, 60)",
            (d,),
        )
        if i % 2:
            _seance(conn, i, d)
    conn.commit()
    svc.calculer_endurance(
        FakeClient([_act("a", (jour0 + datetime.timedelta(days=1)).isoformat())])
    )
    svc.calculer_force()

    df = svc.courbes(conn)
    assert len(df) == 20
    premier = df.iloc[0]
    # Graine = CTL/ATL Intervals de la veille (40 / 45), puis une séance de 100.
    assert 40 < premier["ctl_local"] < 42 and 45 < premier["atl_local"] < 54
    assert premier["tsb_local"] == pytest.approx(premier["ctl_local"] - premier["atl_local"])
    assert df["force"].gt(0).sum() == 10
    assert df["readiness"].between(0, 100).all()
    assert svc.ecart_ctl(df) is not None


# ── Synchro ───────────────────────────────────────────────────────


def test_synchro_survit_a_un_echec_du_calcul_local(db, monkeypatch, capsys):
    def boum(*a, **k):
        raise RuntimeError("panne")

    monkeypatch.setattr(svc, "calculer_endurance", boum)
    vigueur_bot._calcul_local(FakeClient(), [])
    assert "Calcul local de la charge échoué" in capsys.readouterr().out


def test_synchro_calcule_les_activites_recues(conn):
    vigueur_bot._calcul_local(FakeClient(), [_act("a1", "2026-11-02")])
    assert conn.execute("SELECT COUNT(*) FROM charge_locale").fetchone()[0] == 1


def test_cli_applique_les_migrations_en_attente(db, monkeypatch):
    """Base restée en version 16 (avant 017) : la commande migre avant d'écrire."""
    import sqlite3

    with sqlite3.connect(db) as c:
        c.execute("DROP TABLE charge_force_locale")
        c.execute("ALTER TABLE charge_locale DROP COLUMN type")
        c.execute("PRAGMA user_version = 16")
    assert svc.main(["--force-only"]) == 0
    with sqlite3.connect(db) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] >= 17
        assert "type" in {r[1] for r in c.execute("PRAGMA table_info(charge_locale)")}


def test_calculer_force_compte_et_signale_un_exercice_orphelin(conn):
    """Exercice supprimé de la bibliothèque hors de l'app : séries comptées, séance signalée."""
    _seance(conn, 1, "2026-11-02")
    conn.commit()
    svc.calculer_force()
    avec = conn.execute("SELECT charge FROM charge_force_locale").fetchone()[0]
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DELETE FROM exercise_library WHERE id = 1")
    conn.commit()
    svc.calculer_force()
    charge, flags = conn.execute("SELECT charge, flags FROM charge_force_locale").fetchone()
    assert charge == pytest.approx(avec)  # Squat était déjà « weight » / « reps »
    assert "exercice_inconnu" in flags.split(",")
    assert svc.seances_exercice_inconnu(conn) == 1
