"""Coach : mesures, forme, phases, créneaux, charge corrigée et validateur. Données synthétiques."""

from __future__ import annotations

import copy
import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from src.core.charge import correction
from src.core.charge.endurance import couverture_fc
from src.core.coach import charge_prevue, creneaux, forme, macro, metrics, piscine, validator

RACINE = Path(__file__).resolve().parents[1]
REGLES = yaml.safe_load((RACINE / "config" / "coach.yaml.example").read_text(encoding="utf-8"))
SCHEMA = json.loads(
    (RACINE / "src" / "core" / "coach" / "ressources" / "plan_schema.json").read_text()
)
PARIS = ZoneInfo("Europe/Paris")
D = datetime.date


# ── Charge corrigée ────────────────────────────────────────────────


def test_couverture_fc_partielle():
    flux = {
        "time": list(range(100)),
        "heartrate": [150] * 25 + [0] * 75,
        "velocity_smooth": [3] * 100,
    }
    assert couverture_fc(flux) == pytest.approx(0.25, abs=0.02)
    assert couverture_fc({}) == 0.0


def _ligne(charge, couv, allure, typ="Run"):
    return {"charge": charge, "couverture_fc": couv, "tss_allure_brut": allure, "type": typ}


def test_correction_selon_couverture():
    calage = [_ligne(50, 1.0, 100)] * 5
    f = correction.facteur_allure(calage)
    assert f == pytest.approx(0.5)
    assert correction.corriger(_ligne(45, 0.9, 80), f) == correction.ChargeCorrigee(50, "mesuree")
    assert correction.corriger(_ligne(1, 0.1, 160), f) == correction.ChargeCorrigee(80, "estimee")
    assert correction.corriger(_ligne(10, 0.3, None, "Swim"), f).qualite == "incomplete"
    assert correction.facteur_allure(calage[:4]) is None  # trop peu de courses de calage


# ── Mesures ────────────────────────────────────────────────────────


def _act(jour, sport="course", minutes=60, charge=50, h=8, **kw):
    debut = datetime.datetime.combine(jour, datetime.time(h))
    return metrics.Activite(
        debut=debut,
        fin=debut + datetime.timedelta(minutes=minutes),
        sport=sport,
        duree_min=minutes,
        charge=charge,
        **kw,
    )


def test_metrics_regroupe_et_separe_les_axes():
    today = D(2026, 12, 10)
    acts = [
        _act(today, distance_km=10, z12_min=50, fc_min=60),
        _act(today, minutes=10, charge=5, h=9, distance_km=2),  # 9 h → 9 h 10 : même séance
        _act(today - datetime.timedelta(days=10), charge=100),
        metrics.Activite(
            debut=datetime.datetime(2026, 12, 9, 18),
            sport="force",
            duree_min=60,
            charge=60,
            axe="force",
        ),
        _act(today + datetime.timedelta(days=1), charge=999),  # futur : ignoré
    ]
    m = metrics.compute(acts, today)
    assert m["endurance"] == {"aigue_7j": 55, "chronique_hebdo": 39, "acwr": 1.42}
    assert m["force"]["aigue_7j"] == 60
    assert m["semaines"][0]["course_km"] == 12
    assert m["plus_longue_seance_30j_min"]["course"] == 70


# ── Forme ──────────────────────────────────────────────────────────


def _vfc(today, basse=False):
    return {
        today - datetime.timedelta(days=i): (40 if basse and i < 7 else 60 + (i % 3))
        for i in range(40)
    }


def test_forme_vert_orange_rouge_et_inconnues():
    t = D(2026, 12, 10)
    assert forme.etat(REGLES, t, _vfc(t), 0, [])["niveau"] == "vert"
    assert forme.etat(REGLES, t, _vfc(t, basse=True), 0, [])["niveau"] == "orange"
    assert forme.etat(REGLES, t, _vfc(t), 2, [])["niveau"] == "orange"
    assert forme.etat(REGLES, t, _vfc(t), 5, [])["niveau"] == "rouge"
    ratees = [{"statut": "ratee"}, {"statut": "arretee"}]
    assert forme.etat(REGLES, t, _vfc(t), 0, ratees)["niveau"] == "rouge"
    dur = [{"statut": "faite", "rpe_prevu": 6, "rpe_reel": 9}]
    assert forme.etat(REGLES, t, _vfc(t), 0, dur)["niveau"] == "orange"
    e = forme.etat(REGLES, t, {}, None, [], readiness=12.4)
    assert e["niveau"] == "vert" and len(e["inconnues"]) == 3 and e["readiness_locale"] == 12


# ── Phases ─────────────────────────────────────────────────────────


def _regles_ironman():
    r = copy.deepcopy(REGLES)
    r["objectifs"][1]["date"] = "2030-06-16"
    return r


def test_phases_10k_puis_ironman():
    r = _regles_ironman()
    assert macro.phase(r, D(2029, 12, 17))["phase"] == "course_10k_specifique"
    assert macro.phase(r, D(2030, 1, 14))["phase"] == "affutage"
    assert macro.phase(r, D(2030, 1, 21))["phase"] == "recuperation"
    # 20 semaines entre la récupération et l'Ironman : construction directe dès le 28/01
    assert macro.phase(r, D(2030, 1, 28))["phase"] == "ironman_construction"
    assert macro.phase(r, D(2030, 3, 25))["phase"] == "ironman_specifique"
    assert macro.phase(r, D(2030, 6, 4))["phase"] == "affutage"
    assert macro.phase(r, D(2029, 12, 24))["semaine"] == "S1"
    assert macro.phase(r, D(2030, 1, 7))["semaine"] == "S3"


def test_objectif_sans_date_signale():
    assert macro.alertes(REGLES) == [
        "Objectif ironman sans date : ses phases ne peuvent pas être construites."
    ]


# ── Créneaux ───────────────────────────────────────────────────────


def _export(**kw):
    return {
        "connu_jusqu_au": "2026-12-20",
        "agenda": [
            {
                "jour": "2026-12-14",
                "entrees": [
                    {"title": None, "start": "2026-12-14T08:00:00Z", "end": "2026-12-14T16:00:00Z"},
                    {
                        "title": "[Coach] Footing",
                        "start": "2026-12-14T17:00:00Z",
                        "end": "2026-12-14T18:00:00Z",
                    },
                ],
            }
        ],
        "taches": [
            {"title": "Final AB12", "due": "2026-12-15", "kind": "deadline"},
            {"title": "Finaliser le rapport", "due": "2026-12-16", "kind": "task"},
        ],
        **kw,
    }


def test_creneaux_libres_marges_et_marques():
    c = creneaux.calculer(_export(), D(2026, 12, 14), D(2026, 12, 16), REGLES, PARIS)
    # occupé 9 h-17 h (heure de Paris) + 30 min de trajet ; l'événement du coach est ignoré
    assert c["2026-12-14"]["libres"] == [["06:00", "08:30"], ["17:30", "21:30"]]
    assert c["2026-12-15"]["marques"] == ["examen"]
    assert (
        c["2026-12-16"]["marques"] == []
    )  # tâche, pas échéance ; et « finaliser » n'est pas « final »


def test_creneaux_refuses_au_dela_de_l_horizon():
    with pytest.raises(ValueError, match="connu jusqu'au 20/12"):
        creneaux.calculer(_export(), D(2026, 12, 14), D(2026, 12, 27), REGLES, PARIS)


# ── Validateur ─────────────────────────────────────────────────────

TAUX = charge_prevue.Taux(46.0, 83.0, 0.8)
CHARGE = {
    "endurance": {"aigue_7j": 250, "chronique_hebdo": 250, "acwr": 1.0},
    "force": {"aigue_7j": 100, "chronique_hebdo": 100, "acwr": 1.0},
    "semaines": [{"course_km": 40}] * 4,
    "plus_longue_seance_30j_min": {"course": 90, "natation": 60},
    "course_min_par_km": 5.5,
}
DEBUT = D(2027, 2, 1)


def _ctx(regles, phase="course_10k_specifique", semaines=("S1", "S2"), libres=None):
    jours = [DEBUT + datetime.timedelta(days=i) for i in range(14)]
    macro_ = [{"phase": phase, "semaine": s} for s in semaines]
    ctx = {
        "fenetre": {"debut": jours[0].isoformat(), "fin": jours[-1].isoformat()},
        "creneaux": {
            j.isoformat(): {"libres": libres or [["06:00", "21:30"]], "marques": []} for j in jours
        },
        "forme": {"douleur_lombaire": 0},
        "charge": CHARGE,
        "taux": TAUX.en_dict(),
        "budgets": validator.budgets(CHARGE, macro_, regles),
    }
    return ctx


def _etapes(minutes):
    return [{"pas": [{"duree_s": minutes * 60, "cible": {"type": "zone_fc", "bas": 2}}]}]


def _s(jour, sport="course", role="soutien", debut="07:00", minutes=60, **kw):
    d = DEBUT + datetime.timedelta(days=jour)
    fin = (
        datetime.datetime.combine(d, datetime.time.fromisoformat(debut))
        + datetime.timedelta(minutes=minutes)
    ).strftime("%H:%M")
    base = {
        "id": f"{d}-{sport}-{debut}",
        "date": d.isoformat(),
        "debut": debut,
        "fin": fin,
        "sport": sport,
        "role": role,
        "titre": f"{sport} {role}",
        "description": "Footing Z2 sur route : 10 min de mise en route, corps de séance au RPE prévu, 5 min de retour au calme.",
        "rpe_prevu": 4,
        "duree_min": minutes,
        "duree_z1_z2_min": minutes if sport in ("course", "natation", "velo") else None,
        "distance_km": 10 if sport == "course" else None,
        "etapes": _etapes(minutes) if sport in ("course", "natation", "velo") else None,
    }
    if role == "cle":
        base.update(stop_rule="stop", fallback="repli", duree_z1_z2_min=minutes - 10)
    return {**base, **kw}


def _plan_ok():
    s = []
    for w in (0, 7):
        s += [
            _s(w + 0, role="cle"),
            _s(w + 1),
            _s(w + 4, "force", jambes_lourdes=True, minutes=50, debut="18:00"),
            _s(w + 3, role="cle", debut="18:00"),
            _s(w + 5, minutes=80, distance_km=12),
        ]
    return {"seances": s, "tests_a_planifier": [], "alertes": [], "justification": ""}


def _valider(plan, ctx=None, regles=None):
    regles = regles or REGLES
    return validator.valider(plan, ctx or _ctx(regles), regles, SCHEMA)


def test_plan_conforme_accepte():
    v, alertes = _valider(_plan_ok())
    assert v == []
    assert any("Bras de fer" in a for a in alertes) is False


@pytest.mark.parametrize(
    ("modif", "attendu"),
    [
        (lambda p: p["seances"][0].update(fin="09:00"), "durée"),
        (lambda p: p["seances"].append(_s(0, "natation", debut="07:30")), "se chevauchent"),
        (lambda p: p["seances"].append(_s(4, "velo")), "matériel absent"),
        (lambda p: p["seances"].append(dict(p["seances"][1])), "en double"),
        (lambda p: p["seances"][0].update(debut="05:00", fin="06:00"), "plage horaire"),
        (lambda p: p["seances"][0].pop("stop_rule"), "règle d'arrêt"),
        (lambda p: p["seances"].append(_s(2, role="cle", debut="07:00")), "48 h"),
        (lambda p: p["seances"].append(_s(6, minutes=120, distance_km=20)), "plus longue"),
        (lambda p: p["seances"][4].update(distance_km=30), "km de course"),
        (lambda p: p["seances"].append(_s(4, sport="saut")), "inconnu"),
        (lambda p: p["seances"].append(_s(20)), "hors fenêtre"),
    ],
)
def test_violations(modif, attendu):
    plan = _plan_ok()
    modif(plan)
    v, _ = _valider(plan)
    assert any(attendu in x for x in v), v


def test_charge_calculee_par_le_code_et_par_axe():
    plan = _plan_ok()
    plan["seances"].append(_s(6, "force", minutes=200, debut="12:00"))
    v, _ = _valider(plan)
    assert any("charge force" in x for x in v), v


def test_jambes_lourdes_avant_une_cle():
    plan = _plan_ok()
    plan["seances"][2].update(date=(DEBUT + datetime.timedelta(days=2)).isoformat(), id="jl")
    v, _ = _valider(plan)
    assert any("jambes lourdes moins de 48 h" in x for x in v), v


def test_examen_et_creneau_occupe():
    ctx = _ctx(REGLES, libres=[["06:00", "08:30"]])
    ctx["creneaux"][DEBUT.isoformat()]["marques"] = ["examen"]
    v, _ = _valider(_plan_ok(), ctx)
    assert any("jour d'examen" in x for x in v)
    assert any("aucun créneau libre" in x for x in v)


def test_progression_semaine_2_comparee_a_la_semaine_1_du_plan():
    plan = _plan_ok()
    for s in plan["seances"]:
        if s["date"] < (DEBUT + datetime.timedelta(days=7)).isoformat() and s["sport"] == "course":
            s["distance_km"] = 5  # semaine 1 : 20 km
        elif s["sport"] == "course":
            s["distance_km"] = 13  # semaine 2 : 52 km, > 45 permis (moyenne récente 40 km)
    v, _ = _valider(plan)
    assert any("Semaine 2" in x and "km de course" in x for x in v), v


def test_plancher_inatteignable_devient_alerte():
    r = _regles_ironman()
    ctx = _ctx(r, phase="ironman_construction")
    v, alertes = _valider(_plan_ok(), ctx, r)
    assert not any("h de vélo" in x for x in v)
    assert any("h de vélo" in a and "matériel absent pour : velo" in a for a in alertes)
    r["athlete"]["materiel"] = [*r["athlete"]["materiel"], "velo_route"]
    v, alertes = _valider(_plan_ok(), ctx, r)
    assert any("hors d'atteinte : il faudrait une charge" in a for a in alertes)  # plafond trop bas
    ctx["budgets"] = validator.budgets(
        {**CHARGE, "endurance": {"chronique_hebdo": 700}},
        [{"phase": "ironman_construction", "semaine": "S1"}] * 2,
        r,
    )
    v, _ = _valider(_plan_ok(), ctx, r)
    assert any("h de vélo" in x for x in v)  # atteignable : bloquant


def test_test_est_un_role():
    plan = _plan_ok()
    plan["seances"].append(_s(6, "course", role="test", minutes=150, distance_km=3))
    v, _ = _valider(plan)
    assert not any("plus longue" in x for x in v)


# ── Intervals.icu (montre) ─────────────────────────────────────────


def test_texte_intervals_et_evenement():
    from src.core.coach import intervals

    s = _s(0, role="cle", minutes=45)
    s["etapes"] = [
        {"pas": [{"libelle": "Echauffement", "duree_s": 900, "cible": {"type": "zone_fc", "bas": 1, "haut": 2}}]},
        {"repetitions": 5, "pas": [
            {"distance_m": 1000, "cible": {"type": "allure", "bas": 220, "haut": 225}},
            {"duree_s": 120, "cible": {"type": "libre"}},
        ]},
        {"pas": [{"duree_s": 300, "cible": {"type": "pct_fc_seuil", "bas": 70, "haut": 80}}]},
    ]  # fmt: skip
    t = intervals.texte(s)
    assert "- Echauffement 15m Z1-Z2 HR" in t
    assert "\n\n5x\n- 1000mtr 3:40/km-3:45/km Pace\n- 2m\n\n" in t
    assert "- 5m 70-80% LTHR" in t
    assert intervals.duree_etapes_min(s) == pytest.approx(
        15 + 5 * (1000 / 1000 * 222.5 / 60 + 2) + 5
    )
    assert intervals.verifier(s) == []  # 48,5 min pour 45 prévues : dans la tolérance
    s["duree_min"] = 30
    assert "étapes de" in intervals.verifier(s)[0]
    e = intervals.evenement(s)
    assert e["category"] == "WORKOUT" and e["type"] == "Run"
    assert e["external_id"].startswith("dynastasis-coach-") and e["start_date_local"].endswith(
        "T00:00:00"
    )
    assert "Repli" in intervals.evenement(s, repli=True)["description"]
    assert intervals.evenement(_s(0, "mobilite")) is None


def test_seance_d_endurance_sans_etapes_refusee():
    plan = _plan_ok()
    plan["seances"][0]["etapes"] = None
    v, _ = _valider(plan)
    assert any("la montre ne recevrait rien" in x for x in v)


def test_conflit_de_creneaux_rend_les_regles_souples():
    plan = _plan_ok()
    plan["seances"] = [s for s in plan["seances"] if s["sport"] != "force"]  # ni force lourde
    plan["seances"][4]["distance_km"] = 20  # ni sortie longue sous 30 %
    v, _ = _valider(plan)
    assert any("force lourde" in x for x in v) and any("sortie longue" in x for x in v)
    ctx = _ctx(REGLES)
    for j in list(ctx["creneaux"])[4:7] + list(ctx["creneaux"])[11:14]:
        ctx["creneaux"][j]["libres"] = []  # 4 jours utiles par semaine : il en faudrait 5
    v, alertes = _valider(plan, ctx)
    assert not any("force lourde" in x or "sortie longue" in x for x in v), v
    assert any("hors d'atteinte : 4 séance(s) possible(s)" in a for a in alertes)


# ── Piscines et préférences horaires ──────────────────────────────

PISCINES = {
    "lieux": [
        {"du": "2026-11-30", "au": "2026-12-23", "lieu": "a"},
        {"du": "2026-12-24", "au": "2027-01-10", "lieu": "b"},
    ],
    "piscines": [
        {
            "lieu": "a",
            "horaires": {"ven": ["11:30-13:30", "18:00-20:00"], "sam": ["09:00-12:00"]},
            "periodes": [
                {"du": "2026-12-19", "au": "2026-12-20", "horaires": {"sam": ["14:00-18:00"]}}
            ],
            "fermetures": [{"du": "2026-12-24", "au": "2027-01-03"}],
            "feries_fermes": True,
        },
        {
            "lieu": "b",
            "horaires": {"ven": ["12:00-14:00"]},
            "feries_fermes": True,
            "ouvert_les": [],
        },
        {
            "lieu": "b",
            "valable": {"du": "2027-01-01", "au": "2027-06-30"},
            "horaires": {"ven": ["13:00-15:00"]},
        },
    ],
}


def test_feries_et_paques():
    assert piscine.paques(2027) == D(2027, 3, 28)
    f = piscine.feries(2027)
    assert {D(2027, 3, 29), D(2027, 5, 6), D(2027, 5, 17), D(2027, 1, 1)} <= f
    assert (
        D(2027, 3, 28) not in f
    )  # le dimanche de Pâques est un dimanche, pas un férié chômé de plus


def test_ouvertures_par_lieu_periode_et_fermeture():
    assert piscine.ouvertures(PISCINES, D(2026, 12, 11)) == [["11:30", "13:30"], ["18:00", "20:00"]]
    assert piscine.ouvertures(PISCINES, D(2026, 12, 19)) == [["14:00", "18:00"]]  # période
    assert piscine.ouvertures(PISCINES, D(2026, 12, 25)) == []  # lieu b, Noël férié, fermée
    assert piscine.ouvertures(PISCINES, D(2027, 1, 1)) == [["13:00", "15:00"]]  # 2e bassin valable
    assert piscine.ouvertures(PISCINES, D(2027, 2, 1)) is None  # lieu inconnu : pas de contrainte
    assert piscine.ouvertures({}, D(2026, 12, 11)) is None


def test_natation_hors_ouverture_refusee():
    plan = _plan_ok()
    nage = _s(2, "natation", minutes=40, debut="18:00", distance_km=1.5)
    plan["seances"].append(nage)
    ctx = _ctx(REGLES)
    ctx["creneaux"][nage["date"]]["piscine"] = [["11:30", "13:30"]]
    v, _ = _valider(plan, ctx)
    assert any("piscine 11:30-13:30" in x for x in v), v
    ctx["creneaux"][nage["date"]]["piscine"] = [["17:30", "19:30"]]
    v, _ = _valider(plan, ctx)
    assert not any("piscine" in x for x in v), v


def test_grosse_seance_hors_pic_signalee_sans_refus():
    regles = {**REGLES, "preferences_horaires": {"grosses_seances": ["15:00", "17:00"]}}
    plan = _plan_ok()
    v, alertes = _valider(plan, regles=regles)
    assert v == []
    assert any("départ à 15:00 était possible" in a for a in alertes), alertes
    ctx = _ctx(
        regles, libres=[["06:00", "08:00"], ["18:00", "21:30"]]
    )  # pas de créneau dans le pic
    v, alertes = _valider(plan, ctx, regles)
    assert not any("était possible" in a for a in alertes)


def test_description_trop_courte_refusee():
    plan = _plan_ok()
    plan["seances"][0]["description"] = "faire"
    v, _ = _valider(plan)
    assert any("description trop courte" in x for x in v)


def test_test_deja_prevu_ou_valable_refuse():
    plan = _plan_ok()
    plan["seances"].append(_s(2, role="test", debut="18:00", minutes=50, titre="Test VAMEVAL"))
    ctx = _ctx(REGLES)
    ctx["tests_prevus"] = {"vma_kmh": "2026-11-05"}
    v, _ = _valider(plan, ctx)
    assert any("vma_kmh déjà prévu" in x for x in v), v
    ctx = _ctx(REGLES)
    ctx["tests"] = {"vma_kmh": {"valeur": 18.5, "date": "2026-12-01", "perime": False}}
    v, _ = _valider(plan, ctx)
    assert any("vma_kmh encore valable" in x for x in v), v


def test_tests_de_force_exiges_en_s1():
    regles = {**REGLES, "tests": {**REGLES["tests"], "debut_mesocycle": ["squat_1rm_kg"]}}
    plan = _plan_ok()
    v, _ = _valider(plan, regles=regles)
    assert any("S1 du mésocycle sans test de force : squat_1rm_kg" in x for x in v), v
    plan["seances"].append(_s(2, "force", role="test", debut="18:00", minutes=50))
    v, _ = _valider(plan, regles=regles)
    assert not any("sans test de force" in x for x in v), v
    # mesuré la semaine précédente : rien à refaire
    ctx = _ctx(regles)
    ctx["tests"] = {
        "squat_1rm_kg": {
            "valeur": 120,
            "date": (DEBUT - datetime.timedelta(days=3)).isoformat(),
            "perime": False,
        }
    }
    v, _ = _valider(_plan_ok(), ctx, regles)
    assert not any("sans test de force" in x for x in v), v
