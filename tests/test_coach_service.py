"""Coach : contexte, génération (claude simulé), application (sb simulé), validations en attente,
bloc « À valider » du feuillet."""

from __future__ import annotations

import datetime
import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.core.tz import today_local
from src.services import coach

RACINE = Path(__file__).resolve().parents[1]
T = today_local()


@pytest.fixture
def regles(monkeypatch, tmp_path):
    chemin = tmp_path / "coach.yaml"
    shutil.copy(RACINE / "config" / "coach.yaml.example", chemin)
    monkeypatch.setenv("DYNASTASIS_COACH", str(chemin))
    return coach.regles()


def _jour(n: int) -> str:
    return (T + datetime.timedelta(days=n)).isoformat()


def _historique(conn: sqlite3.Connection) -> None:
    """28 jours : un footing d'une heure par jour, FC complète, 10 km."""
    for i in range(1, 29):
        d = _jour(-i)
        conn.execute(
            "INSERT INTO intervals_activities (id, start_local, date_entry, type, moving_time_s,"
            " elapsed_s, distance_m, zones_fc_json, fc_repos, fc_max, fc_seuil)"
            " VALUES (?, ?, ?, 'Run', 3600, 3600, 10000, '[3000, 400, 200]', 50, 195, 180)",
            (f"a{i}", f"{d}T07:00:00", d),
        )
        conn.execute(
            "INSERT INTO charge_locale (activity_id, date_entry, charge, methode, confiance, estime,"
            " version_algo, type, couverture_fc, tss_allure_brut)"
            " VALUES (?, ?, 50, 'hrss', 'haute', 0, 'endurance-1', 'Run', 1.0, 60)",
            (f"a{i}", d),
        )
    conn.commit()


def _export(connu: int = 15) -> dict:
    return {
        "connu_jusqu_au": _jour(connu),
        "agenda": [{"jour": _jour(i), "entrees": []} for i in range(16)],
        "taches": [],
    }


def _etapes(minutes):
    return [{"pas": [{"duree_s": minutes * 60, "cible": {"type": "zone_fc", "bas": 2}}]}]


def _plan_simple(ctx: dict, **modif) -> dict:
    debut = datetime.date.fromisoformat(ctx["fenetre"]["debut"])
    seances = []
    for i in (0, 2, 4, 5, 7, 9, 11, 12):
        d = (debut + datetime.timedelta(days=i)).isoformat()
        seances.append(
            {
                "id": f"{d}-footing",
                "date": d,
                "debut": "07:00",
                "fin": "08:00",
                "sport": "course",
                "role": "soutien",
                "titre": "Footing",
                "description": "60 min Z2 sur route : 10 min de mise en route, 45 min en Z2, 5 min de retour au calme.",
                "rpe_prevu": 3,
                "duree_min": 60,
                "duree_z1_z2_min": 60,
                "distance_km": 10,
                "etapes": _etapes(60),
                **modif,
            }
        )
    for i in (1, 8):
        d = (debut + datetime.timedelta(days=i)).isoformat()
        seances.append(
            {
                "id": f"{d}-force",
                "date": d,
                "debut": "18:00",
                "fin": "18:30",
                "sport": "force",
                "role": "soutien",
                "titre": "Force",
                "description": "Salle : 10 min d'échauffement, squat 5x5 à 80 % 1RM, R=3 min, gainage 3x45 s, 5 min de mobilité.",
                "rpe_prevu": 6,
                "duree_min": 30,
                "jambes_lourdes": True,
            }
        )
    return {"seances": seances, "tests_a_planifier": [], "alertes": [], "justification": "ok"}


class FauxClaude:
    """Renvoie d'abord un plan fautif (si demandé), puis un plan conforme ; garde les messages."""

    def __init__(self, fautes: int = 0):
        self.fautes, self.messages = fautes, []

    def __call__(self, systeme, message, schema, regles):
        self.messages.append(message)
        ctx = json.loads(message.split("Contexte :\n", 1)[1].split("\n\nPlan refusé", 1)[0])
        if len(self.messages) <= self.fautes:
            return _plan_simple(ctx, debut="03:00", fin="04:00")
        return _plan_simple(ctx)


def test_contexte_sans_donnees_personnelles(conn, regles):
    _historique(conn)
    regles["athlete"]["nom"] = "Prénom"
    ctx = coach.contexte(conn, regles, _export(), T)
    texte = json.dumps(ctx, ensure_ascii=False)
    assert "Prénom" not in texte and "jours_marques" not in texte and "generation" not in texte
    assert ctx["charge"]["endurance"]["chronique_hebdo"] == 338  # 27 jours dans (J-28, J]
    assert ctx["taux"]["facile_par_h"] > 0


def test_contexte_refuse_un_agenda_trop_court(conn, regles):
    _historique(conn)
    with pytest.raises(ValueError, match="connu jusqu'au"):
        coach.contexte(conn, regles, _export(connu=5), T)


def test_generation_corrige_puis_propose(db, conn, regles):
    _historique(conn)
    claude = FauxClaude(fautes=1)
    pid = coach.planifier(appel=claude, agenda=_export)
    assert len(claude.messages) == 2 and "Violations à corriger" in claude.messages[1]
    p = conn.execute("SELECT * FROM coach_plans WHERE id = ?", (pid,)).fetchone()
    assert (p["statut"], p["corrections"]) == ("propose", 1)
    assert [v["type"] for v in coach.validations_en_attente(conn)][:1] == ["plan"]


def test_generation_en_echec_n_ecrit_rien(db, conn, regles):
    _historique(conn)
    with pytest.raises(coach.EchecPlan):
        coach.planifier(appel=FauxClaude(fautes=9), agenda=_export)
    statuts = [r[0] for r in conn.execute("SELECT statut FROM coach_plans")]
    assert statuts == ["echec"]
    assert conn.execute("SELECT COUNT(*) FROM coach_seances").fetchone()[0] == 0
    assert any(v["type"] == "echec" for v in coach.validations_en_attente(conn))


def test_application_idempotente_et_passe_intact(db, conn, regles):
    _historique(conn)
    conn.execute(
        "INSERT INTO coach_plans (id, type, statut, debut, fin, cree_le)"
        " VALUES (1, 'plan', 'applique', ?, ?, 'x')",
        (_jour(-10), _jour(3)),
    )
    conn.execute(
        "INSERT INTO coach_seances (plan_id, seance_id, date_jour, debut, fin, sport, role, titre,"
        " contenu_json) VALUES (1, 'passee', ?, '07:00', '08:00', 'course', 'cle', 'Passée', '{}'),"
        " (1, 'future', ?, '07:00', '08:00', 'course', 'cle', 'Future', '{}')",
        (_jour(-1), _jour(3)),
    )
    conn.commit()
    pid = coach.planifier(appel=FauxClaude(), agenda=_export)
    ecritures = []

    def echoue(*a):
        raise coach.CoachErreur("réseau")

    with pytest.raises(coach.CoachErreur):
        coach.appliquer(pid, ecrire=echoue)
    assert any(v["type"] == "echec" for v in coach.validations_en_attente(conn))

    n = coach.appliquer(
        pid, ecrire=lambda cal, effacer, seances, *r: ecritures.append((effacer, seances))
    )
    assert n == 10
    ((effacer, seances),) = ecritures
    assert effacer[0][0] > T and effacer[0][2] == "[Coach]"  # jamais aujourd'hui ni avant
    titres = [r[0] for r in conn.execute("SELECT seance_id FROM coach_seances ORDER BY date_jour")]
    assert "passee" in titres and "future" not in titres
    assert conn.execute("SELECT statut FROM coach_plans WHERE id = 1").fetchone()[0] == "remplace"
    assert not any(v["type"] in ("plan", "echec") for v in coach.validations_en_attente(conn))
    with pytest.raises(coach.CoachErreur, match="rien à appliquer"):
        coach.appliquer(pid, ecrire=lambda *a: None)


def test_validations_ordre_et_disparition(db, conn, regles):
    conn.execute(
        "INSERT INTO coach_plans (id, type, statut, debut, fin, contenu_json, cree_le) VALUES"
        " (1, 'plan', 'applique', ?, ?, '{}', 'x'),"
        " (2, 'repli', 'propose', ?, ?, ?, 'x'),"
        " (3, 'plan', 'propose', ?, ?, '{}', 'x')",
        (
            _jour(-5),
            _jour(8),
            _jour(0),
            _jour(0),
            json.dumps({"seance": {"titre": "Seuil", "debut": "18:00"}}),
            _jour(4),
            _jour(17),
        ),
    )
    conn.execute(
        "INSERT INTO coach_seances (plan_id, seance_id, date_jour, debut, fin, sport, role, titre,"
        " contenu_json) VALUES (1, 's', ?, '07:00', '08:00', 'course', 'cle', 'Hier', '{}')",
        (_jour(-1),),
    )
    conn.commit()
    types = [v["type"] for v in coach.validations_en_attente(conn)]
    assert types == ["repli", "plan", "ressenti", "douleur"]
    coach.saisir_douleur(T, 1)
    coach.saisir_ressenti(1, "faite", 5)
    coach.ecarter(2)
    coach.ecarter(3)
    assert coach.validations_en_attente(conn) == []


def test_sans_coach_configure_rien(conn):
    assert coach.validations_en_attente(conn) == []


def test_matin_orange_propose_un_repli(db, conn, regles):
    conn.execute(
        "INSERT INTO coach_plans (id, type, statut, debut, fin, cree_le) VALUES (1, 'plan', 'applique', ?, ?, 'x')",
        (_jour(-2), _jour(10)),
    )
    seance = {
        "id": "c",
        "titre": "Seuil",
        "date": _jour(0),
        "debut": "23:58",
        "fin": "23:59",
        "fallback": "40 min faciles",
        "rpe_prevu": 7,
    }
    conn.execute(
        "INSERT INTO coach_seances (plan_id, seance_id, date_jour, debut, fin, sport, role, titre,"
        " contenu_json) VALUES (1, 'c', ?, '23:58', '23:59', 'course', 'cle', 'Seuil', ?)",
        (_jour(0), json.dumps(seance)),
    )
    conn.commit()
    coach.saisir_douleur(T, 2)  # orange
    assert coach.matin(appel=None, agenda=None).startswith("Forme orange")
    assert [v["type"] for v in coach.validations_en_attente(conn)][0] == "repli"
    coach.matin(appel=None, agenda=None)  # une seule proposition par jour
    assert conn.execute("SELECT COUNT(*) FROM coach_plans WHERE type = 'repli'").fetchone()[0] == 1


# ── Bloc « À valider » du feuillet ─────────────────────────────────


def _accueil():
    from src.app.views import dashboard

    dashboard._a_valider()


def test_bloc_a_valider_affiche_puis_disparait(db, regles):
    at = AppTest.from_function(_accueil, default_timeout=60).run()
    assert not at.exception
    assert "À valider (1)" in " ".join(str(m.value) for m in at.markdown)
    assert [b.label for b in at.button] == ["Douleur lombaire du jour non saisie"]
    coach.saisir_douleur(T, 0)
    at = AppTest.from_function(_accueil, default_timeout=60).run()
    assert not at.markdown and not at.button


def test_bloc_a_valider_absent_sans_coach(db):
    at = AppTest.from_function(_accueil, default_timeout=60).run()
    assert not at.exception and not at.markdown


class FauxIntervals:
    def __init__(self, existants=()):
        self.existants, self.supprimes, self.crees = list(existants), [], []

    def get_events(self, oldest, newest):
        return self.existants

    def delete_events(self, refs):
        self.supprimes += refs

    def upsert_events(self, events):
        self.crees += events


def test_application_envoie_a_intervals(db, conn, regles):
    _historique(conn)
    pid = coach.planifier(appel=FauxClaude(), agenda=_export)
    faux = FauxIntervals(
        [{"id": 1, "external_id": "dynastasis-coach-ancien"}, {"id": 2, "external_id": None}]
    )
    coach.appliquer(
        pid,
        ecrire=lambda *a: None,
        montre=lambda debut, seances, repli=False: coach.ecrire_intervals(
            debut, seances, repli, faux
        ),
    )
    assert faux.supprimes == [{"id": 1}]  # seulement les séances du coach, jamais les autres
    assert len(faux.crees) == 10 and {e["type"] for e in faux.crees} == {"Run", "WeightTraining"}
    assert "Z2 HR" in faux.crees[0]["description"]


def test_fenetre_debut_impose():
    jour = datetime.date(2026, 11, 26)
    assert coach.fenetre(jour, jour, False, datetime.date(2026, 12, 7)) == (
        datetime.date(2026, 12, 7),
        datetime.date(2026, 12, 20),
    )
    with pytest.raises(coach.CoachErreur):
        coach.fenetre(jour, jour, False, jour)


def test_tests_prevus_jusqu_au_resultat():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE coach_tests_prevus (nom TEXT, date_prevue TEXT)")
    conn.execute("INSERT INTO coach_tests_prevus VALUES ('vma_kmh', '2026-11-05')")
    assert coach.tests_prevus(conn, {}) == {"vma_kmh": "2026-11-05"}
    vieux = {"vma_kmh": {"valeur": 18.0, "date": "2026-09-01", "perime": True}}
    assert coach.tests_prevus(conn, vieux) == {"vma_kmh": "2026-11-05"}
    fait = {"vma_kmh": {"valeur": 18.5, "date": "2026-11-05", "perime": False}}
    assert coach.tests_prevus(conn, fait) == {}
