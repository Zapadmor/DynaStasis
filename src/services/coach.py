"""Coach d'entraînement : données, contexte, génération par la CLI `claude`, écriture par la CLI `sb`.

Lecture (état, validations en attente) : partout, conteneur compris. Génération et application : sur l'hôte
seulement (`sb` et `claude` n'existent pas dans le conteneur) ; l'interface passe par `data/coach_request.json`
(`scripts/handle_coach_request.sh`). Voir docs/coach.md.

Rien n'est écrit dans l'agenda sans « appliquer », sauf `ecriture: auto` dans config/coach.yaml.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from src.core.charge.correction import corriger, facteur_allure
from src.core.charge.endurance import TYPES_HORS_CTL_INTERVALS, HrssParams
from src.core.coach import (
    charge_prevue,
    creneaux,
    forme,
    intervals,
    macro,
    metrics,
    piscine,
    validator,
)
from src.core.coach.sports import TYPES
from src.core.tz import now_local, today_local, tz
from src.database.connection import db_session

RACINE = Path(__file__).resolve().parents[2]
RESSOURCES = RACINE / "src" / "core" / "coach" / "ressources"
EXPORT_COACH = RACINE / "data" / "coach_agenda.json"
PREFIXE = creneaux.PREFIXE
JOURS_PLAN = 14
JOURS_HISTORIQUE = 35
_PRIVE = (
    "jours_marques",
    "generation",
    "ecriture",
    "montre",
    "lieux",
    "piscines",
)  # jamais transmis au modèle


class CoachErreur(RuntimeError):
    """Échec attendu (configuration, agenda, génération, écriture) : message lisible."""


# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────────────────────


def chemin_regles() -> Path:
    return Path(os.environ.get("DYNASTASIS_COACH") or RACINE / "config" / "coach.yaml")


def regles() -> dict | None:
    """Règles de config/coach.yaml, ou None si le coach n'est pas configuré (ou fichier illisible)."""
    try:
        contenu = yaml.safe_load(chemin_regles().read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    return contenu if isinstance(contenu, dict) and contenu.get("objectifs") else None


def schema() -> dict:
    return json.loads((RESSOURCES / "plan_schema.json").read_text(encoding="utf-8"))


def _tables_presentes(conn: sqlite3.Connection) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'coach_plans'"
        ).fetchone()
    )


# ─────────────────────────────────────────────────────────────────────────────
# DONNÉES
# ─────────────────────────────────────────────────────────────────────────────


def _activites(
    conn: sqlite3.Connection, today: datetime.date
) -> tuple[list[metrics.Activite], dict]:
    """Activités des 35 derniers jours, charge d'endurance corrigée, et qualité de la correction."""
    lignes = [
        dict(r)
        for r in conn.execute(
            "SELECT c.charge, c.couverture_fc, c.tss_allure_brut, c.date_entry,"
            " COALESCE(c.type, a.type) AS type, a.start_local, a.moving_time_s, a.elapsed_s,"
            " a.distance_m, a.zones_fc_json"
            " FROM charge_locale c LEFT JOIN intervals_activities a ON a.id = c.activity_id"
            " WHERE c.date_entry > ?",
            ((today - datetime.timedelta(days=180)).isoformat(),),
        )
    ]
    facteur = facteur_allure(lignes)
    limite = (today - datetime.timedelta(days=JOURS_HISTORIQUE)).isoformat()
    out = []
    for r in lignes:
        if (
            r["date_entry"] < limite
            or r["type"] in TYPES_HORS_CTL_INTERVALS
            or not r["start_local"]
        ):
            continue
        debut = datetime.datetime.fromisoformat(r["start_local"])
        zones = json.loads(r["zones_fc_json"]) if r["zones_fc_json"] else []
        q = corriger(r, facteur)
        duree = (r["moving_time_s"] or 0) / 60
        out.append(
            metrics.Activite(
                debut=debut,
                fin=debut + datetime.timedelta(seconds=r["elapsed_s"] or r["moving_time_s"] or 0),
                sport=TYPES.get(r["type"], "autre"),
                duree_min=duree,
                charge=q.valeur,
                distance_km=(r["distance_m"] or 0) / 1000,
                z12_min=sum(zones[:2]) / 60,
                fc_min=sum(zones) / 60,
                qualite=q.qualite,
            )
        )
    for r in conn.execute(
        "SELECT f.charge, f.date_entry, w.started_at, w.duration_min FROM charge_force_locale f"
        " JOIN workout_sessions w ON w.id = f.session_id WHERE f.date_entry > ?",
        (limite,),
    ):
        debut = datetime.datetime.fromisoformat(r["started_at"] or f"{r['date_entry']}T12:00:00")
        out.append(
            metrics.Activite(
                debut=debut.replace(tzinfo=None),
                sport="force",
                duree_min=r["duration_min"] or 0,
                charge=r["charge"],
                axe="force",
            )
        )
    return out, {"facteur_allure_hrss": round(facteur, 3) if facteur else None}


def _fc(conn: sqlite3.Connection, tests: dict) -> HrssParams | None:
    r = conn.execute(
        "SELECT fc_repos, fc_max, fc_seuil FROM intervals_activities"
        " WHERE fc_repos > 0 AND fc_max > 0 AND fc_seuil > 0 ORDER BY start_local DESC LIMIT 1"
    ).fetchone()
    if not r:
        return None
    fc_max = (tests.get("fc_max") or {}).get("valeur") or r["fc_max"]
    return HrssParams(rest_hr=r["fc_repos"], max_hr=fc_max, lthr=r["fc_seuil"])


def _force_par_min(conn: sqlite3.Connection, today: datetime.date) -> float | None:
    taux = [
        r[0] / r[1]
        for r in conn.execute(
            "SELECT f.charge, w.duration_min FROM charge_force_locale f"
            " JOIN workout_sessions w ON w.id = f.session_id"
            " WHERE w.duration_min >= 15 AND f.date_entry > ?",
            ((today - datetime.timedelta(days=90)).isoformat(),),
        )
    ]
    return statistics.median(taux) if len(taux) >= 3 else None


def tests(conn: sqlite3.Connection, regles_: dict, today: datetime.date) -> dict:
    """Dernière mesure de chaque test : {nom: {valeur, date, perime}}."""
    validite = regles_["tests"]["validite_jours"]
    out = {}
    for r in conn.execute(
        "SELECT nom, valeur, MAX(date_test) AS date_test FROM coach_tests GROUP BY nom"
    ):
        age = (today - datetime.date.fromisoformat(r["date_test"])).days
        out[r["nom"]] = {"valeur": r["valeur"], "date": r["date_test"], "perime": age > validite}
    return out


def tests_prevus(conn: sqlite3.Connection, mesures_: dict) -> dict[str, str]:
    """{nom: date} des tests prévus dont le résultat n'est pas encore saisi."""
    out: dict[str, str] = {}
    for nom, jour in conn.execute(
        "SELECT nom, MAX(date_prevue) FROM coach_tests_prevus GROUP BY nom"
    ):
        if nom not in mesures_ or mesures_[nom]["date"] < jour:
            out[nom] = jour
    return out


def _vfc(conn: sqlite3.Connection, today: datetime.date) -> dict[datetime.date, float]:
    return {
        datetime.date.fromisoformat(d): v
        for d, v in conn.execute(
            "SELECT date_entry, hrv FROM vigueur_entries WHERE hrv > 0 AND date_entry > ?",
            ((today - datetime.timedelta(days=60)).isoformat(),),
        )
    }


def douleur(conn: sqlite3.Connection, jour: datetime.date) -> int | None:
    r = conn.execute(
        "SELECT douleur_lombaire FROM coach_bien_etre WHERE date_jour = ?", (jour.isoformat(),)
    ).fetchone()
    return r[0] if r else None


def _cles_recentes(conn: sqlite3.Connection, today: datetime.date) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT statut, rpe_prevu, rpe_reel FROM coach_seances"
            " WHERE role = 'cle' AND statut != 'prevue' AND date_jour < ? AND date_jour >= ?"
            " ORDER BY date_jour, debut",
            (today.isoformat(), (today - datetime.timedelta(days=21)).isoformat()),
        )
    ]


def _readiness() -> float | None:
    from src.services.charge_locale import courbes  # noqa: PLC0415  (pandas : chargé à la demande)

    df = courbes()
    if df.empty or "readiness" not in df:
        return None
    s = df["readiness"].dropna()
    return float(s.iloc[-1]) if len(s) else None


def etat_forme(conn: sqlite3.Connection, regles_: dict, today: datetime.date) -> dict:
    return forme.etat(
        regles_,
        today,
        _vfc(conn, today),
        douleur(conn, today),
        _cles_recentes(conn, today),
        _readiness(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# CONTEXTE
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Mesures:
    charge: dict
    taux: charge_prevue.Taux | None
    qualite: dict


def mesures(conn: sqlite3.Connection, regles_: dict, today: datetime.date) -> Mesures:
    acts, qualite = _activites(conn, today)
    fc = _fc(conn, tests(conn, regles_, today))
    t = charge_prevue.taux(regles_, fc, _force_par_min(conn, today)) if fc else None
    return Mesures(metrics.compute(acts, today), t, qualite)


def fenetre(
    today: datetime.date,
    connu: datetime.date,
    decharge: bool,
    debut_impose: datetime.date | None = None,
) -> tuple[datetime.date, datetime.date]:
    """Lundi suivant si l'agenda le couvre, sinon demain ; demain pour une décharge. `debut_impose`
    (après demain au plus tôt) sert à reprendre la main après un plan tenu à la main."""
    if debut_impose is not None:
        if debut_impose <= today:
            raise CoachErreur("le début imposé doit être après aujourd'hui.")
        return debut_impose, debut_impose + datetime.timedelta(days=JOURS_PLAN - 1)
    lundi = today + datetime.timedelta(days=7 - today.weekday())
    debut = (
        lundi
        if not decharge and lundi + datetime.timedelta(days=JOURS_PLAN - 1) <= connu
        else (today + datetime.timedelta(days=1))
    )
    return debut, debut + datetime.timedelta(days=JOURS_PLAN - 1)


def _seances_passees(conn: sqlite3.Connection, today: datetime.date) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT date_jour, sport, role, titre, rpe_prevu, statut, rpe_reel, allure, fc_moyenne,"
            " seance_repere, commentaire FROM coach_seances WHERE date_jour < ? AND date_jour >= ?"
            " ORDER BY date_jour, debut",
            (today.isoformat(), (today - datetime.timedelta(days=28)).isoformat()),
        )
    ]


def contexte(
    conn: sqlite3.Connection,
    regles_: dict,
    export: dict,
    today: datetime.date,
    decharge: bool = False,
    debut_impose: datetime.date | None = None,
) -> dict:
    """Tout ce que reçoit le modèle et ce dont le validateur a besoin. Lève CoachErreur si incomplet."""
    connu = datetime.date.fromisoformat(export["connu_jusqu_au"])
    debut, fin = fenetre(today, connu, decharge, debut_impose)
    m = mesures(conn, regles_, today)
    if m.taux is None:
        raise CoachErreur("FC de repos, max et seuil inconnues : synchronisez Intervals.icu.")
    # Une semaine de la fenêtre prend la phase de son jour central : quand la fenêtre ne commence
    # pas un lundi, elle suit ainsi le mésocycle qui couvre la majorité de ses jours.
    semaines = [macro.phase(regles_, debut + datetime.timedelta(days=7 * w + 3)) for w in (0, 1)]
    if decharge:
        semaines[0] = {**semaines[0], "semaine": "S4"}
    f = etat_forme(conn, regles_, today)
    t = tests(conn, regles_, today)
    prevus = tests_prevus(conn, t)
    alertes = macro.alertes(regles_) + [
        f"Test {k} périmé ({v['date']})." for k, v in t.items() if v["perime"] and k not in prevus
    ]
    alertes += [
        f"Test {k} jamais saisi."
        for k in regles_["tests"].get("noms", [])
        if k not in t and k not in prevus
    ]
    alertes += [
        f"Test {k} prévu le {j} : saisissez son résultat."
        for k, j in prevus.items()
        if j < today.isoformat()
    ]
    if (m.charge["part_charge_estimee"] or 0) > 0.3:
        alertes.append(
            f"{m.charge['part_charge_estimee']:.0%} de la charge d'endurance estimée faute de FC complète."
        )
    ctx = {
        "aujourd_hui": today.isoformat(),
        "fenetre": {"debut": debut.isoformat(), "fin": fin.isoformat()},
        "decharge": decharge,
        "athlete": {k: v for k, v in regles_["athlete"].items() if k != "nom"},
        "objectifs": regles_["objectifs"],
        # un seul A à la fois : celui dont la phase est en cours (le plus proche dans le temps)
        "objectif_a_actif": [m["objectif"] for m in semaines],
        "contraintes": regles_.get("contraintes_connues", []),
        "macro": semaines,
        "charge": m.charge,
        "taux": m.taux.en_dict(),
        "forme": f,
        "tests": t,
        "tests_prevus": prevus,
        "creneaux": creneaux.calculer(export, debut, fin, regles_, tz()),
        "seances_passees": _seances_passees(conn, today),
        "regles": {k: v for k, v in regles_.items() if k not in (*_PRIVE, "athlete")},
        "alertes_amont": alertes,
    }
    for jour, c in ctx["creneaux"].items():
        plages = piscine.ouvertures(regles_, datetime.date.fromisoformat(jour))
        if plages is not None:  # seulement quand les piscines du lieu sont connues
            c["piscine"] = plages
    ctx["budgets"] = validator.budgets(m.charge, semaines, regles_)
    ctx["planchers"] = []
    for w in (0, 1):
        p, raison = validator.planchers(ctx, regles_, w)
        ctx["planchers"].append(
            {
                **p,
                "hors_atteinte": raison,
                "conflit_creneaux": validator.conflit_creneaux(ctx, regles_, w),
                "seances_possibles": validator.capacite(ctx, regles_, w),
            }
        )
    return json.loads(json.dumps(ctx, default=str))


# ─────────────────────────────────────────────────────────────────────────────
# SECOND-BRAIN (hôte)
# ─────────────────────────────────────────────────────────────────────────────


def _sb() -> str:
    return shutil.which("sb") or str(Path.home() / ".local" / "bin" / "sb")


def _sb_home() -> Path:
    return Path(os.environ.get("SB_HOME") or Path.home() / "second-brain").expanduser()


def _executer(cmd: list[str], timeout: float = 180, **kw) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CoachErreur(f"{Path(cmd[0]).name} : {exc}") from exc
    if r.returncode != 0:
        detail = (r.stderr or r.stdout).strip().splitlines()[-3:]
        raise CoachErreur(
            f"{Path(cmd[0]).name} {cmd[1] if len(cmd) > 1 else ''} : {' '.join(detail)}"
        )
    return r.stdout


def agenda_sb(jours: int = 30) -> dict:
    """Synchronise les occupations Google puis exporte l'agenda de `sb` sur `jours` jours."""
    _executer([_sb(), "calendar", "sync"])
    _executer(
        [
            sys.executable,
            str(RACINE / "scripts" / "exporter_second_brain.py"),
            "--jours",
            str(jours),
            "--sortie",
            str(EXPORT_COACH),
        ]
    )
    return json.loads(EXPORT_COACH.read_text(encoding="utf-8"))


def _agenda_coach() -> str:
    """Identifiant de l'agenda dédié de `sb` (le seul où le coach écrit)."""
    base = _sb_home() / "data" / "brain.db"
    try:
        with sqlite3.connect(f"{base.as_uri()}?mode=ro", uri=True) as c:
            r = c.execute("SELECT value FROM kv WHERE key = 'gcal_agent_calendar'").fetchone()
    except sqlite3.Error as exc:
        raise CoachErreur(f"base de second-brain illisible : {exc}") from exc
    if not r:
        raise CoachErreur("agenda de second-brain absent : lancez `sb calendar auth`.")
    return r[0]


def _evenement(s: dict, repli: bool = False) -> dict:
    lignes = [s.get("description", "")]
    if s.get("stop_rule"):
        lignes.append(f"Arrêt : {s['stop_rule']}")
    if s.get("fallback"):
        lignes.append(f"Repli : {s['fallback']}")
    if s.get("cibles"):
        lignes.append("Cibles : " + ", ".join(f"{k} {v}" for k, v in s["cibles"].items()))
    lignes.append(f"RPE prévu : {s['rpe_prevu']}/10")
    titre = f"{PREFIXE} {'Repli · ' if repli else ''}{s['titre']}"
    if repli:
        lignes.insert(
            0, f"Forme orange ce matin : faire la version de repli.\n{s.get('fallback', '')}\n---"
        )
    fuseau = str(tz())
    return {
        "summary": titre,
        "description": "\n".join(x for x in lignes if x),
        "start": {"dateTime": f"{s['date']}T{s['debut']}:00", "timeZone": fuseau},
        "end": {"dateTime": f"{s['date']}T{s['fin']}:00", "timeZone": fuseau},
        "reminders": {"useDefault": False},
        "extendedProperties": {"private": {"coach": s["id"]}},
    }


def _ecrire(
    calendrier: str,
    effacer: list[tuple[datetime.date, datetime.date, str]],
    seances: list[dict],
    repli: bool = False,
) -> None:
    """Efface puis recrée : relancer après un échec ne crée pas de doublon."""
    for debut, fin, motif in effacer:
        _executer(
            [
                _sb(),
                "calendar",
                "delete",
                "--from",
                debut.isoformat(),
                "--to",
                fin.isoformat(),
                "--match",
                motif,
                "--calendar",
                calendrier,
                "--yes",
            ]
        )
    if seances:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump([{"calendar": calendrier, "event": _evenement(s, repli)} for s in seances], f)
        try:
            _executer([_sb(), "calendar", "restore", f.name])
        finally:
            Path(f.name).unlink(missing_ok=True)
    _executer([_sb(), "calendar", "sync"])


def ecrire_intervals(
    debut: datetime.date, seances: list[dict], repli: bool = False, client=None
) -> None:
    """Séances prévues dans le calendrier Intervals.icu, qui les envoie à la montre.

    Plan : supprime d'abord les séances du coach à partir de `debut` (repérées par `external_id`), puis crée.
    Repli : met à jour la seule séance concernée (même `external_id`)."""
    from src.collectors.intervals_client import IntervalsAPIError, IntervalsClient  # noqa: PLC0415

    try:
        client = client or IntervalsClient()
        if not repli:
            fin = (debut + datetime.timedelta(days=60)).isoformat()
            anciens = [
                {"id": e["id"]}
                for e in client.get_events(debut.isoformat(), fin)
                if str(e.get("external_id") or "").startswith(intervals.PREFIXE_ID)
            ]
            if anciens:
                client.delete_events(anciens)
        evenements = [e for s in seances if (e := intervals.evenement(s, repli))]
        if evenements:
            client.upsert_events(evenements)
    except IntervalsAPIError as exc:
        raise CoachErreur(f"Intervals.icu : {exc}") from exc


def _montre(regles_: dict, montre):
    """Écriture vers la montre : fonction injectée (tests), Intervals.icu si configuré, sinon rien."""
    if montre is not None:
        return montre
    return ecrire_intervals if regles_.get("montre") == "intervals" else None


# ─────────────────────────────────────────────────────────────────────────────
# GÉNÉRATION (CLI claude, hôte)
# ─────────────────────────────────────────────────────────────────────────────


def appel_claude(systeme: str, message: str, schema_: dict, regles_: dict) -> dict:
    """Un appel sans outils ni réglages locaux, depuis un dossier vide ; sortie conforme au schéma."""
    g = regles_.get("generation", {})
    env = dict(os.environ)
    if g.get("claude_config_dir"):
        env["CLAUDE_CONFIG_DIR"] = str(Path(g["claude_config_dir"]).expanduser())
    cmd = [
        shutil.which("claude") or "claude",
        "-p",
        "--model",
        g.get("modele", "claude-opus-5-5"),
        "--effort",
        g.get("effort", "high"),
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--output-format",
        "json",
        "--system-prompt",
        systeme,
        "--json-schema",
        json.dumps(schema_),
    ]
    with tempfile.TemporaryDirectory(prefix="coach-") as vide:
        sortie = _executer(cmd, timeout=g.get("timeout_s", 900), input=message, cwd=vide, env=env)
    try:
        r = json.loads(sortie)
    except json.JSONDecodeError as exc:
        raise CoachErreur("réponse de claude illisible") from exc
    if r.get("is_error") or not isinstance(r.get("structured_output"), dict):
        raise CoachErreur(f"claude : {r.get('subtype') or r.get('result') or 'pas de plan'}")
    return r["structured_output"]


def generer(ctx: dict, regles_: dict, appel=appel_claude) -> tuple[dict, int, list[str]]:
    """(plan, corrections, alertes). Lève EchecPlan avec les violations après les corrections permises."""
    sch = schema()
    systeme = (RESSOURCES / "prompt.md").read_text(encoding="utf-8")
    message = "Contexte :\n" + json.dumps(ctx, ensure_ascii=False)
    plan, violations = None, []
    for n in range(regles_.get("generation", {}).get("corrections_max", 2) + 1):
        if plan is not None:
            message = (
                "Contexte :\n"
                + json.dumps(ctx, ensure_ascii=False)
                + "\n\nPlan refusé :\n"
                + json.dumps(plan, ensure_ascii=False)
                + "\n\nViolations à corriger :\n- "
                + "\n- ".join(violations)
            )
        plan = appel(systeme, message, sch, regles_)
        violations, alertes = validator.valider(plan, ctx, regles_, sch)
        if not violations:
            return plan, n, alertes
    raise EchecPlan(violations, plan)


class EchecPlan(CoachErreur):
    def __init__(self, violations: list[str], plan: dict | None):
        super().__init__(f"plan refusé après corrections : {'; '.join(violations[:5])}")
        self.violations, self.plan = violations, plan


def plan_suffisant(conn: sqlite3.Connection | None = None) -> bool:
    """Vrai si un plan appliqué ou proposé couvre encore les 7 prochains jours."""
    if conn is None:
        with db_session() as c:
            return plan_suffisant(c)
    limite = (today_local() + datetime.timedelta(days=7)).isoformat()
    return bool(
        conn.execute(
            "SELECT 1 FROM coach_plans WHERE type IN ('plan', 'decharge')"
            " AND statut IN ('propose', 'applique') AND fin >= ?",
            (limite,),
        ).fetchone()
    )


def _maintenant() -> str:
    return now_local().isoformat(timespec="seconds")


def planifier(
    decharge: bool = False,
    appel=appel_claude,
    agenda=agenda_sb,
    debut_impose: datetime.date | None = None,
) -> int:
    """Génère et enregistre un plan proposé ; renvoie son identifiant. Échec enregistré aussi."""
    r = regles()
    if r is None:
        raise CoachErreur(f"coach non configuré : {chemin_regles()} absent ou incomplet.")
    today = today_local()
    type_ = "decharge" if decharge else "plan"
    try:
        export = agenda()
        with db_session() as conn:
            ctx = contexte(conn, r, export, today, decharge, debut_impose)
        plan, n, alertes = generer(ctx, r, appel)
    except CoachErreur as exc:
        debut = today + datetime.timedelta(days=1)
        with db_session() as conn:
            conn.execute(
                "INSERT INTO coach_plans (type, statut, debut, fin, contenu_json, message, cree_le)"
                " VALUES (?, 'echec', ?, ?, ?, ?, ?)",
                (
                    type_,
                    debut.isoformat(),
                    debut.isoformat(),
                    json.dumps(getattr(exc, "plan", None) or {}, ensure_ascii=False),
                    str(exc),
                    _maintenant(),
                ),
            )
        raise
    t = charge_prevue.Taux(**ctx["taux"])
    debut = datetime.date.fromisoformat(ctx["fenetre"]["debut"])
    contenu = {
        **plan,
        "alertes_validateur": alertes,
        "alertes_amont": ctx["alertes_amont"],
        "bilan": validator.bilan(plan["seances"], t, debut),
        "charges": {s["id"]: charge_prevue.charge(s, t) for s in plan["seances"]},
    }
    resume = {
        k: ctx[k] for k in ("fenetre", "macro", "budgets", "planchers", "forme", "charge", "taux")
    }
    with db_session() as conn:
        conn.execute(
            "UPDATE coach_plans SET statut = 'remplace' WHERE statut = 'propose' AND type != 'repli'"
        )
        cur = conn.execute(
            "INSERT INTO coach_plans (type, statut, debut, fin, contenu_json, contexte_json, corrections,"
            " cree_le) VALUES (?, 'propose', ?, ?, ?, ?, ?, ?)",
            (
                type_,
                ctx["fenetre"]["debut"],
                ctx["fenetre"]["fin"],
                json.dumps(contenu, ensure_ascii=False),
                json.dumps(resume, ensure_ascii=False),
                n,
                _maintenant(),
            ),
        )
        plan_id = cur.lastrowid
    if r.get("ecriture") == "auto":
        appliquer(plan_id)
    return plan_id


# ─────────────────────────────────────────────────────────────────────────────
# APPLICATION
# ─────────────────────────────────────────────────────────────────────────────


def _plan(conn: sqlite3.Connection, plan_id: int) -> sqlite3.Row:
    p = conn.execute("SELECT * FROM coach_plans WHERE id = ?", (plan_id,)).fetchone()
    if p is None:
        raise CoachErreur(f"plan {plan_id} introuvable.")
    return p


def appliquer(plan_id: int, ecrire=None, montre=None) -> int:
    """Écrit un plan proposé dans l'agenda de `sb` puis l'enregistre comme appliqué. Renvoie le nombre
    de séances écrites. Les jours passés ne sont jamais touchés ; en cas d'échec, le motif est gardé."""
    with db_session() as conn:
        p = _plan(conn, plan_id)
    if p["statut"] != "propose":
        raise CoachErreur(f"plan {plan_id} : statut « {p['statut']} », rien à appliquer.")
    contenu = json.loads(p["contenu_json"])
    today = today_local()
    vers_montre = _montre(regles() or {}, montre)
    if p["type"] == "repli":
        return _appliquer_repli(p, contenu, ecrire, vers_montre)
    debut = datetime.date.fromisoformat(p["debut"])
    if debut <= today:
        raise CoachErreur(f"plan commençant le {debut:%d/%m} : trop tard, générez-en un nouveau.")
    seances = [s for s in contenu["seances"] if s["sport"] != "repos"]
    try:
        (ecrire or _ecrire)(
            _agenda_coach() if ecrire is None else "test",
            [(debut, debut + datetime.timedelta(days=60), PREFIXE)],
            seances,
        )
        if vers_montre:
            vers_montre(debut, seances)
    except CoachErreur as exc:
        with db_session() as conn:
            conn.execute(
                "UPDATE coach_plans SET message = ? WHERE id = ?", (f"écriture : {exc}", plan_id)
            )
        raise
    charges = contenu.get("charges", {})
    with db_session() as conn:
        conn.execute(
            "DELETE FROM coach_seances WHERE date_jour >= ? AND statut = 'prevue'", (p["debut"],)
        )
        conn.execute(
            "UPDATE coach_plans SET statut = 'remplace' WHERE statut = 'applique' AND fin >= ?",
            (p["debut"],),
        )
        for s in seances:
            conn.execute(
                "INSERT OR REPLACE INTO coach_seances (plan_id, seance_id, date_jour, debut, fin, sport,"
                " role, titre, contenu_json, rpe_prevu, charge_prevue, seance_repere)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    plan_id,
                    s["id"],
                    s["date"],
                    s["debut"],
                    s["fin"],
                    s["sport"],
                    s["role"],
                    s["titre"],
                    json.dumps(s, ensure_ascii=False),
                    s["rpe_prevu"],
                    (charges.get(s["id"]) or [None, None])[1],
                    int(bool(s.get("seance_repere"))),
                ),
            )
        conn.execute(
            "UPDATE coach_plans SET statut = 'applique', applique_le = ?, message = NULL WHERE id = ?",
            (_maintenant(), plan_id),
        )
    return len(seances)


def _appliquer_repli(p: sqlite3.Row, contenu: dict, ecrire, vers_montre) -> int:
    today = today_local()
    if p["debut"] != today.isoformat():
        raise CoachErreur("repli d'un autre jour : il n'est plus valable.")
    s = contenu["seance"]
    try:
        (ecrire or _ecrire)(
            _agenda_coach() if ecrire is None else "test",
            # les deux titres : relancer après un échec partiel ne crée pas de doublon
            [
                (today, today, f"{PREFIXE} {s['titre']}"),
                (today, today, f"{PREFIXE} Repli · {s['titre']}"),
            ],
            [s],
            True,
        )
        if vers_montre:
            vers_montre(today, [s], True)
    except CoachErreur as exc:
        with db_session() as conn:
            conn.execute(
                "UPDATE coach_plans SET message = ? WHERE id = ?", (f"écriture : {exc}", p["id"])
            )
        raise
    with db_session() as conn:
        conn.execute(
            "UPDATE coach_seances SET repli = 1 WHERE date_jour = ? AND seance_id = ?",
            (s["date"], s["id"]),
        )
        conn.execute(
            "UPDATE coach_plans SET statut = 'applique', applique_le = ?, message = NULL WHERE id = ?",
            (_maintenant(), p["id"]),
        )
    return 1


def ecarter(plan_id: int) -> None:
    """Refuse une proposition (ou classe un échec) : elle sort des validations en attente."""
    with db_session() as conn:
        conn.execute(
            "UPDATE coach_plans SET statut = 'ecarte' WHERE id = ? AND statut IN ('propose', 'echec')",
            (plan_id,),
        )


# ─────────────────────────────────────────────────────────────────────────────
# MATIN
# ─────────────────────────────────────────────────────────────────────────────


def matin(appel=appel_claude, agenda=agenda_sb) -> str:
    """Feu du jour. Orange : repli proposé pour la séance clé du jour. Rouge : repli et décharge proposés."""
    r = regles()
    if r is None:
        raise CoachErreur("coach non configuré.")
    today, heure = today_local(), now_local().strftime("%H:%M")
    with db_session() as conn:
        f = etat_forme(conn, r, today)
        deja = conn.execute(
            "SELECT type FROM coach_plans WHERE type IN ('repli', 'decharge') AND date(cree_le) = ?",
            (today.isoformat(),),
        ).fetchall()
        cle = conn.execute(
            "SELECT contenu_json FROM coach_seances WHERE date_jour = ? AND role = 'cle'"
            " AND statut = 'prevue' AND repli = 0 AND debut > ? ORDER BY debut LIMIT 1",
            (today.isoformat(), heure),
        ).fetchone()
        if f["niveau"] != "vert" and cle and not any(d["type"] == "repli" for d in deja):
            conn.execute(
                "INSERT INTO coach_plans (type, statut, debut, fin, contenu_json, message, cree_le)"
                " VALUES ('repli', 'propose', ?, ?, ?, NULL, ?)",
                (
                    today.isoformat(),
                    today.isoformat(),
                    json.dumps(
                        {"seance": json.loads(cle[0]), "raisons": f["raisons"]}, ensure_ascii=False
                    ),
                    _maintenant(),
                ),
            )
    texte = f"Forme {f['niveau']}" + (f" : {', '.join(f['raisons'])}" if f["raisons"] else "")
    if f["niveau"] == "rouge" and not any(d["type"] == "decharge" for d in deja):
        try:
            planifier(decharge=True, appel=appel, agenda=agenda)
            texte += " ; décharge proposée"
        except CoachErreur as exc:
            texte += f" ; décharge impossible ({exc})"
    if r.get("ecriture") == "auto":
        with db_session() as conn:
            ids = [
                x[0]
                for x in conn.execute(
                    "SELECT id FROM coach_plans WHERE type = 'repli' AND statut = 'propose' AND debut = ?",
                    (today.isoformat(),),
                )
            ]
        for i in ids:
            appliquer(i)
    return texte


# ─────────────────────────────────────────────────────────────────────────────
# VALIDATIONS EN ATTENTE (dashboard et onglet Coach)
# ─────────────────────────────────────────────────────────────────────────────


def validations_en_attente(conn: sqlite3.Connection | None = None) -> list[dict]:
    """Ce qui attend une décision, du plus urgent au moins urgent : `{type, texte, urgent, id}`.

    Lecture seule. Liste vide si le coach n'est pas configuré ou la base pas encore migrée."""
    if conn is None:
        with db_session() as c:
            return validations_en_attente(c)
    if not _tables_presentes(conn) or regles() is None:
        return []
    today = today_local()
    j = today.isoformat()
    out: list[dict] = []

    def ajouter(type_, texte, urgent=False, id_=None):
        out.append({"type": type_, "texte": texte, "urgent": urgent, "id": id_})

    for p in conn.execute(
        "SELECT id, contenu_json FROM coach_plans WHERE type = 'repli' AND statut = 'propose' AND debut = ?",
        (j,),
    ):
        s = json.loads(p["contenu_json"])["seance"]
        ajouter(
            "repli",
            f"Repli proposé pour « {s['titre']} » aujourd'hui à {s['debut']}",
            True,
            p["id"],
        )
    for p in conn.execute(
        "SELECT id, type, debut, message FROM coach_plans WHERE type != 'repli' AND statut = 'propose'"
        " AND debut > ? ORDER BY id DESC LIMIT 1",
        (j,),
    ):
        d = datetime.date.fromisoformat(p["debut"])
        nom = "Décharge proposée" if p["type"] == "decharge" else "Plan de 14 jours proposé"
        ajouter(
            p["type"], f"{nom}, à appliquer avant le {d:%d/%m}", p["type"] == "decharge", p["id"]
        )
        if p["message"]:
            ajouter(
                "echec",
                f"Écriture dans l'agenda échouée, à relancer : {p['message']}",
                True,
                p["id"],
            )
    echec = conn.execute(
        "SELECT id, cree_le, message FROM coach_plans e WHERE statut = 'echec'"
        " AND NOT EXISTS (SELECT 1 FROM coach_plans p WHERE p.id > e.id AND p.type = e.type"
        " AND p.statut != 'echec') ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if echec:
        ajouter(
            "echec",
            f"Génération échouée le {echec['cree_le'][:10]} : {echec['message']}",
            False,
            echec["id"],
        )
    n = conn.execute(
        "SELECT COUNT(*) FROM coach_seances WHERE statut = 'prevue' AND date_jour < ?"
        " AND date_jour >= ?",
        (j, (today - datetime.timedelta(days=14)).isoformat()),
    ).fetchone()[0]
    if n:
        ajouter(
            "ressenti",
            f"{n} séance{'s' if n > 1 else ''} passée{'s' if n > 1 else ''} sans ressenti",
        )
    if douleur(conn, today) is None:
        ajouter("douleur", "Douleur lombaire du jour non saisie")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# SAISIES (interface)
# ─────────────────────────────────────────────────────────────────────────────


def saisir_douleur(jour: datetime.date, valeur: int) -> None:
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO coach_bien_etre (date_jour, douleur_lombaire) VALUES (?, ?)",
            (jour.isoformat(), int(valeur)),
        )


def saisir_ressenti(seance: int, statut: str, rpe: float | None, commentaire: str = "") -> None:
    with db_session() as conn:
        conn.execute(
            "UPDATE coach_seances SET statut = ?, rpe_reel = ?, commentaire = ? WHERE id = ?",
            (statut, rpe, commentaire or None, seance),
        )


def prevoir_test(nom: str, jour: datetime.date) -> None:
    with db_session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO coach_tests_prevus (nom, date_prevue) VALUES (?, ?)",
            (nom, jour.isoformat()),
        )


def saisir_test(nom: str, jour: datetime.date, valeur: float) -> None:
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO coach_tests (nom, date_test, valeur) VALUES (?, ?, ?)",
            (nom, jour.isoformat(), valeur),
        )


# ─────────────────────────────────────────────────────────────────────────────
# CLI : python main.py coach
# ─────────────────────────────────────────────────────────────────────────────


def _etat_texte() -> str:
    r = regles()
    if r is None:
        return (
            f"Coach non configuré : {chemin_regles()} absent (modèle : config/coach.yaml.example)."
        )
    today = today_local()
    with db_session() as conn:
        m = mesures(conn, r, today)
        f = etat_forme(conn, r, today)
        v = validations_en_attente(conn)
    lignes = [
        f"Forme : {f['niveau']}" + (f" ({', '.join(f['raisons'])})" if f["raisons"] else ""),
        f"Inconnues : {', '.join(f['inconnues']) or 'aucune'} ; readiness locale {f['readiness_locale']}",
        f"Phase : {macro.phase(r, today)}",
        f"Endurance 7 j : {m.charge['endurance']} ; force 7 j : {m.charge['force']}",
        f"Semaines (récente d'abord) : {m.charge['semaines']}",
        f"Part estimée : {m.charge['part_charge_estimee']} ; {m.qualite}",
        f"Taux de charge prévue : {m.taux.en_dict() if m.taux else 'FC inconnues'}",
        "À valider : " + ("; ".join(x["texte"] for x in v) or "rien"),
    ]
    return "\n".join(lignes)


def main(argv: list[str]) -> int:
    import argparse

    p = argparse.ArgumentParser(
        prog="main.py coach", description="Coach d'entraînement (docs/coach.md)."
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("etat", help="forme, charge, phase et validations en attente")
    g = sub.add_parser("plan", help="génère un plan de 14 jours (proposé, rien n'est écrit)")
    g.add_argument("--decharge", action="store_true", help="décharge à partir de demain")
    g.add_argument(
        "--contexte", action="store_true", help="affiche le contexte sans appeler claude"
    )
    g.add_argument(
        "--debut",
        type=datetime.date.fromisoformat,
        help="AAAA-MM-JJ : premier jour du plan (reprise après un plan tenu à la main)",
    )
    g.add_argument(
        "--si-necessaire",
        action="store_true",
        help="seulement si aucun plan appliqué ou proposé ne couvre les 7 prochains jours (timer)",
    )
    a = sub.add_parser("appliquer", help="écrit un plan proposé dans l'agenda de second-brain")
    a.add_argument("plan_id", type=int, nargs="?", help="défaut : la dernière proposition")
    sub.add_parser("matin", help="feu du jour ; repli ou décharge proposés")
    te = sub.add_parser("test", help="saisit un résultat de test, ou un test prévu sans valeur")
    te.add_argument("nom")
    te.add_argument("date", type=datetime.date.fromisoformat)
    te.add_argument("valeur", type=float, nargs="?", help="absent : test prévu")
    e = sub.add_parser("ecarter", help="écarte une proposition ou un échec")
    e.add_argument("plan_id", type=int)
    args = p.parse_args(argv)

    from src.database.connection import init_db  # noqa: PLC0415

    init_db()
    try:
        if args.cmd == "etat":
            print(_etat_texte())
        elif args.cmd == "plan" and args.contexte:
            r = regles()
            if r is None:
                raise CoachErreur("coach non configuré.")
            with db_session() as conn:
                ctx = contexte(conn, r, agenda_sb(), today_local(), args.decharge, args.debut)
            print(json.dumps(ctx, ensure_ascii=False, indent=1))
        elif args.cmd == "plan" and args.si_necessaire and plan_suffisant():
            print("Plan en cours suffisant : rien à générer.")
        elif args.cmd == "plan":
            n = planifier(args.decharge, debut_impose=args.debut)
            print(f"Plan {n} proposé : relisez-le dans Vigueur → Coach.")
        elif args.cmd == "appliquer":
            plan_id = args.plan_id
            if plan_id is None:
                v = [
                    x
                    for x in validations_en_attente()
                    if x["type"] in ("repli", "plan", "decharge")
                ]
                if not v:
                    raise CoachErreur("aucune proposition en attente.")
                plan_id = v[0]["id"]
            print(f"{appliquer(plan_id)} séance(s) écrite(s) (plan {plan_id}).")
        elif args.cmd == "matin":
            print(matin())
        elif args.cmd == "test":
            if args.valeur is None:
                prevoir_test(args.nom, args.date)
                print(f"Test {args.nom} prévu le {args.date}.")
            else:
                saisir_test(args.nom, args.date, args.valeur)
                print(f"Test {args.nom} : {args.valeur} le {args.date}.")
        elif args.cmd == "ecarter":
            ecarter(args.plan_id)
    except CoachErreur as exc:
        print(f"[coach] {exc}", file=sys.stderr)
        return 1
    return 0
