"""Heures d'ouverture des piscines du lieu où se trouve l'athlète, jour par jour.

Configuration (`lieux` et `piscines` dans coach.yaml, jamais transmises au modèle) :

    lieux:                       # où l'athlète se trouve, par période
      - {du: 2029-11-05, au: 2029-12-16, lieu: ville_a}
    piscines:
      - lieu: ville_a
        valable: {du: 2029-09-01, au: 2030-06-30}     # facultatif
        horaires: {lun: ["12:00-14:00", "18:00-20:00"], …, dim: ["09:00-12:00"]}
        periodes:                                      # remplacent `horaires` entre deux dates
          - {du: 2029-10-20, au: 2029-11-04, horaires: {…}}
        fermetures: [{du: 2029-12-24, au: 2030-01-01}]
        feries_fermes: true                            # fermée les jours fériés…
        ouvert_les: [2029-11-11]                       # … sauf ceux-ci

Un jour sans lieu connu, ou dont le lieu n'a aucune piscine décrite, n'a pas de contrainte : None.
"""

from __future__ import annotations

import datetime

JOURS = ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")


def _date(x) -> datetime.date:
    return x if isinstance(x, datetime.date) else datetime.date.fromisoformat(str(x))


def _dans(jour: datetime.date, p: dict) -> bool:
    return _date(p["du"]) <= jour <= _date(p["au"])


def paques(annee: int) -> datetime.date:
    """Dimanche de Pâques (algorithme de Meeus, calendrier grégorien)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mois, jour = divmod(h + m - 7 * n + 114, 31)
    return datetime.date(annee, mois, jour + 1)


def feries(annee: int) -> set[datetime.date]:
    """Jours fériés de France métropolitaine (hors Alsace-Moselle)."""
    p = paques(annee)
    fixes = [(1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)]
    # lundi de Pâques, Ascension, lundi de Pentecôte
    mobiles = [p + datetime.timedelta(days=n) for n in (1, 39, 50)]
    return {datetime.date(annee, m, j) for m, j in fixes} | set(mobiles)


def lieu(regles: dict, jour: datetime.date) -> str | None:
    return next((p["lieu"] for p in regles.get("lieux") or [] if _dans(jour, p)), None)


def _ouverture(piscine: dict, jour: datetime.date) -> list[list[str]]:
    if "valable" in piscine and not _dans(jour, piscine["valable"]):
        return []
    if any(_dans(jour, f) for f in piscine.get("fermetures") or []):
        return []
    ouverts = {_date(d) for d in piscine.get("ouvert_les") or []}
    if piscine.get("feries_fermes") and jour in feries(jour.year) and jour not in ouverts:
        return []
    horaires = next(
        (p["horaires"] for p in piscine.get("periodes") or [] if _dans(jour, p)),
        piscine.get("horaires") or {},
    )
    return [plage.split("-") for plage in horaires.get(JOURS[jour.weekday()], [])]


def ouvertures(regles: dict, jour: datetime.date) -> list[list[str]] | None:
    """Plages d'ouverture `[["12:00", "13:15"], …]` des piscines du lieu du jour, triées et fusionnées.

    None : pas de contrainte connue (lieu inconnu ou sans piscine décrite). [] : tout est fermé."""
    ici = lieu(regles, jour)
    bassins = [p for p in regles.get("piscines") or [] if p["lieu"] == ici]
    if ici is None or not bassins:
        return None
    plages = sorted(pl for p in bassins for pl in _ouverture(p, jour))
    fusion: list[list[str]] = []
    for a, b in plages:
        if fusion and a <= fusion[-1][1]:
            fusion[-1][1] = max(fusion[-1][1], b)
        else:
            fusion.append([a, b])
    return fusion


def dans_ouverture(seance: dict, plages: list[list[str]] | None) -> bool:
    return plages is None or any(a <= seance["debut"] and seance["fin"] <= b for a, b in plages)
