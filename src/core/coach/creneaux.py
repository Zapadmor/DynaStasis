"""Créneaux libres et jours marqués, à partir de l'export de second-brain."""

from __future__ import annotations

import datetime
import re
import unicodedata
from zoneinfo import ZoneInfo

PREFIXE = "[Coach]"  # titre des événements écrits par le coach, jamais comptés comme occupés
DUREE_MIN = datetime.timedelta(minutes=25)


def _plat(texte: str) -> str:
    sans = unicodedata.normalize("NFD", texte.lower())
    return "".join(c for c in sans if unicodedata.category(c) != "Mn")


def _contient(texte: str, mots: list[str]) -> bool:
    """Mot entier, sans accents : « final » ne doit pas reconnaître « finaliser »."""
    t = _plat(texte)
    return any(re.search(rf"\b{re.escape(_plat(m))}\b", t) for m in mots)


def _instant(texte: str, tz: ZoneInfo) -> datetime.datetime:
    d = datetime.datetime.fromisoformat(texte)
    return (d if d.tzinfo else d.replace(tzinfo=datetime.UTC)).astimezone(tz)


def calculer(
    export: dict, debut: datetime.date, fin: datetime.date, regles: dict, tz: ZoneInfo
) -> dict[str, dict]:
    """`{jour: {"libres": [["06:00", "07:30"], …], "marques": ["examen"]}}` de `debut` à `fin` inclus.

    Lève ValueError si l'export ne couvre pas la fenêtre : un jour inconnu semblerait libre."""
    connu = datetime.date.fromisoformat(export["connu_jusqu_au"])
    if fin > connu:
        raise ValueError(
            f"Agenda connu jusqu'au {connu:%d/%m} seulement, la fenêtre va au {fin:%d/%m}."
            " Générez à partir de demain, ou attendez dimanche."
        )
    h = regles["athlete"]["horaires"]
    marge = datetime.timedelta(minutes=h["marge_trajet_min"])
    occupes, titres = [], {}
    for j in export["agenda"]:
        for e in j["entrees"]:
            titre = e.get("title") or ""
            if titre.startswith(PREFIXE) or e.get("status") == "missed":
                continue
            occupes.append((_instant(e["start"], tz), _instant(e["end"], tz)))
            if (
                e.get("kind") != "session"
            ):  # une séance de travail « pour le final » n'est pas l'examen
                titres.setdefault(j["jour"], []).append(titre)
    for t in export["taches"]:
        if t.get("due") and t.get("kind") == "deadline":  # échéances seulement, pas les tâches
            titres.setdefault(t["due"][:10], []).append(t["title"])

    out = {}
    for n in range((fin - debut).days + 1):
        jour = debut + datetime.timedelta(days=n)
        a, z = (
            datetime.datetime.combine(jour, datetime.time.fromisoformat(h[k]), tzinfo=tz)
            for k in ("plus_tot", "plus_tard_fin")
        )
        libres, curseur = [], a
        pris = sorted((s - marge, e + marge) for s, e in occupes if s - marge < z and e + marge > a)
        for s, e in [*pris, (z, z)]:
            if s - curseur >= DUREE_MIN:
                libres.append([f"{curseur:%H:%M}", f"{s:%H:%M}"])
            curseur = max(curseur, e)
        out[jour.isoformat()] = {
            "libres": libres,
            "marques": [
                m
                for m, mots in regles["jours_marques"].items()
                if any(_contient(t, mots) for t in titres.get(jour.isoformat(), []))
            ],
        }
    return out


def est_libre(seance: dict, creneaux: dict[str, dict]) -> bool:
    jour = creneaux.get(seance["date"], {"libres": []})
    return any(a <= seance["debut"] and seance["fin"] <= b for a, b in jour["libres"])
