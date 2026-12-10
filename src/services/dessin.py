"""Données du dessin (scores des piliers, focus), communes à l'application et au cadran de bureau."""

from __future__ import annotations

import logging
from pathlib import Path

from src.core import focus_manager, user_config
from src.database import connection
from src.database.connection import db_session

_N_WEEKS_MEDIAN = 4

_PILIER_QUERY = """
    SELECT ok_entrainement, ok_seances, ok_pas, ok_sommeil, ok_charge_fraicheur,
           ok_ecran, ok_deep_focus, ok_projets_fond, ok_engagement, ok_cloture
    FROM v_score_semaine
"""


# Modèle v2 (2026-08-31, cf. .github/PLAN_AUDIT_HEBDO_V2.md §8) : les 10 critères du score
# hebdo sont répartis sur les 4 pilliers du radar. ok_projets_fond compte pour FORGE et LOGOS
# (c'est littéralement le critère combiné "FORGE & LOGOS — Focus projets de fond").
# VIGUEUR = physique pur (5 critères) | FORGE = engagement + projets de fond
# LOGOS = deep focus contextuel + projets de fond | RÉSONNANCE = discipline écran + clôture audit
def _moyenne_criteres(r, criteres: list[str]) -> float | None:
    """% de critères validés parmi ceux qui sont actifs (poids > 0) ; None si aucun n'est actif."""
    actifs = [c for c in criteres if user_config.critere_actif(c)]
    if not actifs:
        return None
    return round(100.0 * sum(r[f"ok_{c}"] for c in actifs) / len(actifs), 1)


def _scores_from_row(r) -> dict[str, float]:
    par_pilier = {
        "VIGUEUR": ["entrainement", "seances", "pas", "sommeil", "charge_fraicheur"],
        "FORGE": ["engagement", "projets_fond"],
        "LOGOS": ["deep_focus", "projets_fond"],
        "RÉSONNANCE": ["ecran", "cloture"],
    }
    scores = {}
    for pilier, criteres in par_pilier.items():
        cle = "RESONNANCE" if pilier == "RÉSONNANCE" else pilier
        valeur = _moyenne_criteres(r, criteres)
        if valeur is not None and user_config.pilier_actif(cle):
            scores[pilier] = valeur
    return scores


def _med(vals: list) -> float:
    s = sorted(v for v in vals if v is not None)
    if not s:
        return 0.0
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _get_median_pentagon(before_week_start: str) -> dict[str, float] | None:
    """Médiane des 4 dernières semaines *complètes*, donc strictement avant la semaine courante."""
    with db_session() as conn:
        rows = conn.execute(
            _PILIER_QUERY
            + "WHERE week_start < ?"
            + " AND id NOT IN (SELECT id FROM semaines_audit WHERE is_frozen = 1)"
            + " ORDER BY week_start DESC LIMIT ?",
            (before_week_start, _N_WEEKS_MEDIAN),
        ).fetchall()

    if len(rows) < _N_WEEKS_MEDIAN:
        return None

    keys = list(_scores_from_row(rows[0]))
    per_pilier = {k: [] for k in keys}
    for r in rows:
        for k, v in _scores_from_row(r).items():
            per_pilier[k].append(v)

    return {k: round(_med(per_pilier[k]), 1) for k in keys}


def _pentagon_scores_from_db(week_start: str) -> dict[str, float]:
    with db_session() as conn:
        row = conn.execute(_PILIER_QUERY + "WHERE week_start = ?", (week_start,)).fetchone()
    if not row:
        return dict.fromkeys(("FORGE", "LOGOS", "VIGUEUR", "RÉSONNANCE"), 0.0)
    return _scores_from_row(row)


def scores(lundi: str) -> dict[str, float]:
    """Médiane des dernières semaines complètes ; à défaut, la semaine commençant à `lundi`."""
    return _get_median_pentagon(lundi) or _pentagon_scores_from_db(lundi)


# Ordre horaire depuis la tête : (pilier, clé du score, libellé)
_SECTEURS = (
    ("VIGUEUR", "VIGUEUR", "Vigueur"),
    ("FORGE", "FORGE", "Forge"),
    ("RESONNANCE", "RÉSONNANCE", "Résonnance"),
    ("SYSTEME", None, "Système"),
    ("LOGOS", "LOGOS", "Logos"),
)


def secteurs(scores: dict[str, float]) -> list[dict]:
    """Données du dessin ; `score` vaut None pour un pilier sans score (Système)."""
    return [
        {
            "cle": cle,
            "nom": nom,
            "score": round(scores[cle_score]) if cle_score in scores else None,
            "actif": user_config.pilier_actif(cle),
        }
        for cle, cle_score, nom in _SECTEURS
    ]


def donnees_focus(semaine: dict | None) -> dict:
    """Face « focus » : sujets et temps de la semaine, session en cours s'il y en a une."""
    active = focus_manager.get_active_session()
    if active:
        sujets = [focus_manager.sujet(t) for t in (active["piliers"] or "").split(",") if t]
        active = {
            "sujet": " et ".join(sujets) or "Libre",
            "ecoule": focus_manager.minutes_ecoulees(active),
        }
    temps = focus_manager.get_week_tag_breakdown(semaine["id"]) if semaine else {}
    return {
        "active": active,
        "sujets": [
            {"cle": t, "nom": focus_manager.sujet(t), "minutes": round(temps.get(t, 0))}
            for t in focus_manager.tags_proposes((semaine or {}).get("mode_actif"))
        ]
        + [{"cle": "LIBRE", "nom": "Libre", "minutes": round(temps.get("NON_TAGUE", 0))}],
    }


def agir_focus(choix: str) -> str | None:
    """« terminer », ou le sujet à commencer (LIBRE : sans tag). Retourne le motif d'un refus."""
    if choix == "terminer":
        ok, msg = focus_manager.stop_focus_session()
    else:
        ok, msg = focus_manager.start_focus_session(piliers=[choix])
    return None if ok else msg


def _fichier_apparence() -> Path:
    """À côté de la base : le seul dossier partagé par l'application et l'API."""
    return Path(connection.DB_PATH).with_name("apparence.txt")


def apparence() -> dict[str, str]:
    """Habillage et variante affichés en dernier par l'application, suivis par le cadran de bureau."""
    try:
        mots = _fichier_apparence().read_text(encoding="utf-8").split()
    except OSError:
        mots = []
    return {
        "habillage": "ops" if "ops" in mots else "manuscrit",
        "variante": "sombre" if "sombre" in mots else "clair",
    }


def partager_apparence(habillage: str, variante: str) -> None:
    """Sans droit d'écriture, l'application continue et le cadran garde son apparence."""
    try:
        _fichier_apparence().write_text(f"{habillage} {variante}\n", encoding="utf-8")
    except OSError as exc:
        logging.getLogger(__name__).warning("Apparence non partagée : %s", exc)
