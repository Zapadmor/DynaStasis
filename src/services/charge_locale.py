"""Calcul local du stress physiologique, en parallèle d'Intervals.icu (rien ne bascule).

- `calculer_endurance` : HRSS par activité (flux FC Intervals) -> table `charge_locale`.
- `calculer_force` : coût de chaque séance PWA (`force_load_detail`) -> table `charge_force_locale`.
- `courbes` : CTL/ATL/TSB locaux (règle d'Intervals : Workout/WeightTraining hors CTL), axe force,
  readiness (deux axes + HRV) et courbes Intervals pour comparaison. Rien n'est stocké.

Modèles et hypothèses : `docs/charge-endurance.md`, `docs/charge-force.md`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

import pandas as pd

from src.core.charge import stockage
from src.core.charge.correction import TYPES_COURSE, VITESSE_REFERENCE_MS
from src.core.charge.endurance import (
    HrssParams,
    charge_locale,
    couverture_fc,
    pace_tss,
    pmc_intervals,
)
from src.core.charge.force import force_load_detail
from src.core.charge.readiness import readiness
from src.core.tz import today_local
from src.database.connection import db_session

STREAM_TYPES = ("time", "heartrate", "velocity_smooth")
LIMITE_PAR_SYNCHRO = (
    50  # activités dont on récupère les flux à chaque synchro (rattrapage progressif)
)


@dataclass
class Bilan:
    calculees: int = 0
    sans_fc: int = 0
    erreurs: list[str] = field(default_factory=list)
    restantes: int = 0


# ─────────────────────────────────────────────────────────────────────────────
# ENDURANCE
# ─────────────────────────────────────────────────────────────────────────────


def hr_params(activite: dict) -> HrssParams | None:
    """Paramètres HRSS lus dans l'activité Intervals (FC repos, FC max, FC seuil), ou None."""
    valeurs = [activite.get(k) for k in ("icu_resting_hr", "athlete_max_hr", "lthr")]
    if any(v is None or v <= 0 for v in valeurs):
        return None
    rest, fc_max, lthr = (float(v) for v in valeurs)
    if not rest < lthr < fc_max:
        return None
    return HrssParams(rest_hr=rest, max_hr=fc_max, lthr=lthr)


def streams_en_dict(reponse: list[dict]) -> dict[str, list]:
    """Réponse `/activity/{id}/streams` (liste de {type, data}) -> {type: data}."""
    return {s["type"]: s.get("data") or [] for s in reponse if s.get("type")}


def calculer_endurance(
    client=None,
    activites: Iterable[dict] | None = None,
    *,
    recalculer: bool = False,
    limite: int | None = None,
    lookback_days: int = 180,
) -> Bilan:
    """Calcule la charge locale des activités pas encore calculées (version courante de l'algo).

    `activites` : liste brute de l'API Intervals (sinon récupérée sur `lookback_days`). Une activité
    sans FC exploitable est enregistrée en méthode « aucune » pour ne pas être redemandée. Les flux d'une
    course sont lus même sans FC : l'allure sert à la charge corrigée (`core/charge/correction.py`). Une erreur
    sur une activité est notée et n'interrompt pas les autres."""
    if client is None:
        from src.collectors.intervals_client import IntervalsClient

        client = IntervalsClient()
    if activites is None:
        activites = client.get_activities(lookback_days=lookback_days)
    with db_session() as conn:
        deja = set() if recalculer else stockage.activites_calculees(conn)

    a_faire = [
        a
        for a in activites
        if a.get("id") and len(a.get("start_date_local") or "") >= 10 and str(a["id"]) not in deja
    ]
    bilan = Bilan()
    if limite is not None and len(a_faire) > limite:
        bilan.restantes = len(a_faire) - limite
        a_faire = a_faire[:limite]

    for act in a_faire:
        aid, date = str(act["id"]), act["start_date_local"][:10]
        params = hr_params(act)
        course = act.get("type") in TYPES_COURSE
        couverture, allure = 0.0, None
        try:
            fc_ok = params is not None and act.get("has_heartrate") and not act.get("icu_ignore_hr")
            flux = (
                streams_en_dict(client.get_activity_streams(aid, STREAM_TYPES))
                if fc_ok or course
                else {}
            )
            if course:
                allure = pace_tss(flux, VITESSE_REFERENCE_MS)
            if not fc_ok:
                resultat = charge_locale({}, None)
                bilan.sans_fc += 1
            else:
                resultat = charge_locale(flux, params)
                couverture = couverture_fc(flux)
                if resultat.methode == "aucune":
                    bilan.sans_fc += 1
                else:
                    bilan.calculees += 1
        except Exception as exc:  # une activité en échec ne bloque pas les autres
            bilan.erreurs.append(f"{aid}: {exc}")
            continue
        with db_session() as conn:
            stockage.enregistrer_charge_locale(
                conn, aid, date, resultat, act.get("type"), couverture, allure
            )
    return bilan


# ─────────────────────────────────────────────────────────────────────────────
# FORCE
# ─────────────────────────────────────────────────────────────────────────────


def _seances_force(conn: sqlite3.Connection) -> list[dict]:
    """Séances PWA au format attendu par `force_load_detail` (bibliothèque d'exercices jointe).

    Un exercice absent de la bibliothèque (ligne supprimée hors de l'app) n'est pas écarté : ses séries
    comptent avec les valeurs par défaut (charge seule, en répétitions) et la séance est marquée
    `exercice_inconnu`."""
    seances = {
        r["id"]: {**dict(r), "exercises": []}
        for r in conn.execute(
            "SELECT id, date_entry, started_at, finished_at, bodyweight_kg, session_volume_kg,"
            " duration_min, intervals_activity_id FROM workout_sessions"
        )
    }
    exercices: dict[int, dict] = {}
    for r in conn.execute(
        "SELECT wse.id AS se_id, wse.session_id, wse.emom_interval_sec, e.name,"
        " COALESCE(e.unit, 'reps') AS unit, COALESCE(e.load_formula, 'weight') AS load_formula,"
        " COALESCE(e.rep_factor, 1.0) AS rep_factor, COALESCE(e.bw_fraction, 1.0) AS bw_fraction,"
        " e.id IS NULL AS inconnu"
        " FROM workout_session_exercises wse LEFT JOIN exercise_library e ON e.id = wse.exercise_id"
        " ORDER BY wse.session_id, wse.position"
    ):
        ex = {k: r[k] for k in r.keys() if k not in ("se_id", "session_id", "inconnu")}
        ex["sets"] = []
        exercices[r["se_id"]] = ex
        if r["session_id"] in seances:
            seances[r["session_id"]]["exercises"].append(ex)
            if r["inconnu"]:
                seances[r["session_id"]]["exercice_inconnu"] = True
    for r in conn.execute(
        "SELECT session_ex_id, set_type, weight_kg, load_kg, reps, completed, rpe, duration_s,"
        " emom_minute FROM workout_session_sets ORDER BY session_ex_id, set_index"
    ):
        ex = exercices.get(r["session_ex_id"])
        if ex is not None:
            ex["sets"].append({k: r[k] for k in r.keys() if k != "session_ex_id"})
    return list(seances.values())


def calculer_force() -> int:
    """Recalcule le coût de toutes les séances de force (peu coûteux ; suit les éditions a posteriori)."""
    with db_session() as conn:
        seances = _seances_force(conn)
        conn.execute("DELETE FROM charge_force_locale")
        for s in seances:
            detail = force_load_detail(s)
            if s.get("exercice_inconnu"):
                detail = replace(detail, flags=tuple(sorted({*detail.flags, "exercice_inconnu"})))
            stockage.enregistrer_charge_force(conn, s["id"], s["date_entry"], detail)
    return len(seances)


def seances_exercice_inconnu(conn: sqlite3.Connection) -> int:
    """Séances de force dont un exercice n'existe plus dans la bibliothèque."""
    return conn.execute(
        "SELECT COUNT(*) FROM charge_force_locale WHERE ',' || flags || ',' LIKE '%,exercice_inconnu,%'"
    ).fetchone()[0]


# ─────────────────────────────────────────────────────────────────────────────
# COURBES
# ─────────────────────────────────────────────────────────────────────────────


def _serie(par_jour: dict[str, float], index: pd.DatetimeIndex) -> pd.Series:
    s = pd.Series(par_jour, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.reindex(index, fill_value=0.0)


def courbes(conn: sqlite3.Connection | None = None) -> pd.DataFrame:
    """DataFrame journalier : `ctl/atl/tsb` (Intervals), `ctl_local/atl_local/tsb_local`,
    `force` (UA du jour), `ctl_f/atl_f`, `forme`, `fatigue`, `readiness`, `hrv_z`. Vide sans charge locale.

    Graine du CTL/ATL local : valeurs Intervals la veille du premier jour calculé (0 sinon), pour que
    la comparaison ne mesure que l'écart sur la période calculée. L'axe endurance de la readiness
    reçoit la charge hors Workout/WeightTraining (évite de compter la musculation deux fois)."""
    if conn is None:
        with db_session() as c:
            return courbes(c)

    tout = stockage.charge_locale_par_jour(conn)
    ctl_seule = stockage.charge_locale_par_jour_ctl(conn)
    force = stockage.charge_force_par_jour(conn)
    if not tout and not force:
        return pd.DataFrame()

    ref = pd.DataFrame(
        [
            dict(r)
            for r in conn.execute(
                "SELECT date_entry, ctl, atl, tsb, hrv FROM vigueur_entries ORDER BY date_entry"
            )
        ],
        columns=["date_entry", "ctl", "atl", "tsb", "hrv"],
    )
    ref.index = pd.to_datetime(ref.pop("date_entry"))

    debut = min(pd.to_datetime(list(tout) + list(force)))
    index = pd.date_range(debut, pd.Timestamp(today_local()), freq="D")
    out = ref[["ctl", "atl", "tsb"]].reindex(index)

    if tout:
        debut_e = min(pd.to_datetime(list(tout)))
        veille = ref.loc[ref.index < debut_e, ["ctl", "atl"]].dropna().tail(1)
        graine = (
            (float(veille["ctl"].iloc[0]), float(veille["atl"].iloc[0]))
            if len(veille)
            else (0.0, 0.0)
        )
        idx_e = index[index >= debut_e]
        pmc = pmc_intervals(_serie(tout, idx_e), _serie(ctl_seule, idx_e), seed=graine)
        out[["ctl_local", "atl_local", "tsb_local"]] = pmc.reindex(index).to_numpy()
    else:
        out[["ctl_local", "atl_local", "tsb_local"]] = float("nan")

    out["force"] = _serie(force, index)
    hrv = ref["hrv"].dropna()
    rd = readiness(_serie(ctl_seule, index), out["force"], hrv if len(hrv) else None)
    out[["ctl_f", "atl_f", "forme", "fatigue", "readiness", "hrv_z"]] = (
        rd[["ctl_f", "atl_f", "forme", "fatigue", "readiness", "hrv_z"]].reindex(index).to_numpy()
    )
    out.index.name = "date"
    return out


def ecart_ctl(df: pd.DataFrame) -> float | None:
    """RMSE entre CTL local et CTL Intervals sur les jours où les deux existent."""
    if df.empty or "ctl_local" not in df:
        return None
    d = (df["ctl_local"] - df["ctl"]).dropna()
    return float((d**2).mean() ** 0.5) if len(d) else None


# ─────────────────────────────────────────────────────────────────────────────
# CLI : python main.py charge
# ─────────────────────────────────────────────────────────────────────────────


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="main.py charge",
        description="Calcul local du stress physiologique, en parallèle d'Intervals.icu.",
    )
    groupe = parser.add_mutually_exclusive_group()
    groupe.add_argument("--force-only", action="store_true", help="séances de force seulement")
    groupe.add_argument(
        "--endurance-only", action="store_true", help="activités Intervals seulement"
    )
    parser.add_argument(
        "--recalculer", action="store_true", help="recalcule aussi les activités déjà faites"
    )
    parser.add_argument(
        "--jours", type=int, default=180, help="fenêtre d'activités Intervals (défaut 180)"
    )
    parser.add_argument(
        "--limite", type=int, default=None, help="nombre max d'activités à calculer"
    )
    args = parser.parse_args(argv)

    from src.database.connection import init_db

    init_db()  # idempotent : applique les migrations en attente (017), comme `sync`
    code = 0
    if not args.force_only:
        try:
            b = calculer_endurance(
                recalculer=args.recalculer, limite=args.limite, lookback_days=args.jours
            )
        except Exception as exc:
            print(f"[charge] endurance : échec ({exc})")
            code = 1
        else:
            print(
                f"[charge] endurance : {b.calculees} calculée(s), {b.sans_fc} sans FC,"
                f" {len(b.erreurs)} erreur(s), {b.restantes} restante(s)"
            )
            for e in b.erreurs[:5]:
                print(f"  ! {e}")
    if not args.endurance_only:
        try:
            print(f"[charge] force : {calculer_force()} séance(s) calculée(s)")
            with db_session() as conn:
                n_inconnu = seances_exercice_inconnu(conn)
            if n_inconnu:
                print(
                    f"[charge] attention : {n_inconnu} séance(s) avec un exercice absent de la"
                    " bibliothèque (valeurs par défaut utilisées)"
                )
        except Exception as exc:
            print(f"[charge] force : échec ({exc})")
            code = 1
    df = courbes()
    if not df.empty:
        dernier = df.iloc[-1]
        rmse = ecart_ctl(df)
        print(
            f"[charge] dernier jour : CTL local {dernier['ctl_local']:.1f}"
            f" (Intervals {dernier['ctl']}) ; readiness {dernier['readiness']:.0f}/100"
            + (f" ; RMSE CTL {rmse:.2f}" if rmse is not None else "")
        )
    return code
