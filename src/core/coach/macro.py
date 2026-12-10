"""Phase en cours, construite à rebours depuis l'objectif A actif, et semaine du mésocycle (S1 à S4)."""

from __future__ import annotations

import datetime

_SAISONS = (((12, 21), "hiver"), ((9, 23), "automne"), ((6, 21), "ete"), ((3, 20), "printemps"))


def en_date(valeur) -> datetime.date | None:
    """Date YAML (déjà convertie) ou texte ISO."""
    return datetime.date.fromisoformat(str(valeur)) if valeur else None


def saison(d: datetime.date) -> str:
    return next((nom for debut, nom in _SAISONS if (d.month, d.day) >= debut), "hiver")


def _objectifs_a(regles: dict) -> list[dict]:
    return [o for o in regles["objectifs"] if o["priorite"] == "A"]


def alertes(regles: dict) -> list[str]:
    return [
        f"Objectif {o['id']} sans date : ses phases ne peuvent pas être construites."
        for o in _objectifs_a(regles)
        if not o.get("date")
    ]


def phase(regles: dict, jour: datetime.date) -> dict:
    """Phase de la semaine qui commence `jour`."""
    ancre = en_date(regles["mesocycle"]["ancre"])
    sem = f"S{((jour - ancre).days // 7) % 4 + 1}"
    dates = sorted(
        ((en_date(o["date"]), o) for o in _objectifs_a(regles) if o.get("date")),
        key=lambda x: x[0],
    )
    base = {"saison": saison(jour)}
    for d, o in dates:
        recup = regles["phases"][o["type"]]["recuperation_apres_jours"]
        if 0 < (jour - d).days <= recup:
            return {**base, "objectif": o["id"], "phase": "recuperation", "semaine": "S4"}
    futur = next(((d, o) for d, o in dates if d >= jour), None)
    if futur is None:
        defaut = regles["phases"]["saisons_par_defaut"][base["saison"]]
        return {**base, "objectif": None, "phase": defaut, "semaine": sem}

    d, o = futur
    p, reste = regles["phases"][o["type"]], (d - jour).days
    specifique = p["specifique_semaines"] * 7
    construction = specifique + p.get("construction_semaines", 0) * 7
    if reste <= p["affutage_jours"]:
        nom, sem = "affutage", "S4"
    elif reste <= specifique:
        nom = f"{o['type']}_specifique"
    elif reste <= construction:
        nom = f"{o['type']}_construction"
    elif "base_semaines_min" in p:
        nom = f"{o['type']}_base"
    else:
        nom = regles["phases"]["saisons_par_defaut"][base["saison"]]
    return {**base, "objectif": o["id"], "phase": nom, "semaine": sem}
