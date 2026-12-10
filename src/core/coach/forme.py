"""Feu de forme : vert, orange ou rouge, à partir de la VFC, de la douleur et des séances clés.

La readiness locale est transmise et affichée, elle ne déclenche rien (constantes non validées, voir
docs/charge-force.md).
"""

from __future__ import annotations

import datetime
import math
import statistics as st

VFC_MIN_VALEURS = 21


def vfc_basse(vfc: dict[datetime.date, float], today: datetime.date) -> bool | None:
    """ln(rMSSD) moyen sur 7 j sous la ligne de base 60 j moins 0,5 écart-type ; None si trop peu de mesures."""
    ln = {d: math.log(v) for d, v in vfc.items() if v and v > 0 and 0 <= (today - d).days < 60}
    recents = [v for d, v in ln.items() if (today - d).days < 7]
    if len(ln) < VFC_MIN_VALEURS or len(recents) < 3:
        return None
    base = list(ln.values())
    return st.mean(recents) < st.mean(base) - 0.5 * st.pstdev(base)


def etat(
    regles: dict,
    today: datetime.date,
    vfc: dict[datetime.date, float],
    douleur: int | None,
    cles: list[dict],
    readiness: float | None = None,
) -> dict:
    """`cles` : séances clés passées, la plus ancienne d'abord, `{statut, rpe_prevu, rpe_reel}`, déjà
    limitées à la fenêtre récente par l'appelant. `douleur` : None si elle n'est pas saisie."""
    f = regles["forme"]
    rouge, orange, inconnues = [], [], []

    if douleur is None:
        inconnues.append("douleur lombaire du jour non saisie")
    elif douleur >= f["douleur_lombaire_rouge"]:
        rouge.append(f"douleur lombaire {douleur}/10 : avis kiné avant de reprendre")
    elif douleur >= f["douleur_lombaire_orange"]:
        orange.append(f"douleur lombaire {douleur}/10")

    suite = 0
    for s in reversed(cles):
        if s["statut"] not in ("ratee", "arretee"):
            break
        suite += 1
    if suite >= f["seances_cles_ratees_consecutives_rouge"]:
        rouge.append(f"{suite} séances clés ratées ou arrêtées à la suite")
    if any(
        s.get("rpe_reel")
        and s.get("rpe_prevu")
        and s["rpe_reel"] - s["rpe_prevu"] >= f["rpe_ecart_orange"]
        for s in cles[-2:]
    ):
        orange.append("séance clé récente plus dure que prévu")

    basse = vfc_basse(vfc, today)
    if basse is None:
        inconnues.append("pas assez de mesures de VFC")
    elif basse:
        orange.append("VFC sur 7 jours sous la ligne de base")
    if today not in vfc:
        inconnues.append("VFC du jour absente")

    return {
        "niveau": "rouge" if rouge else "orange" if orange else "vert",
        "raisons": rouge + orange,
        "inconnues": inconnues,
        "douleur_lombaire": douleur,
        "readiness_locale": round(readiness) if readiness is not None else None,
    }
