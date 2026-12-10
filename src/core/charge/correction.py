"""Charge d'endurance corrigée quand la FC ne couvre pas toute la séance.

La HRSS ne compte que les secondes où la FC est connue : une course de 65 min avec 7 min de FC vaut presque 0.
Correction, calculée à la lecture (la colonne `charge_locale.charge` ne change pas) :

- couverture >= 80 % : HRSS / couverture ;
- sinon, en course : charge d'allure × facteur personnel, médiane de HRSS corrigée / charge d'allure sur les
  courses bien couvertes. La vitesse de référence est arbitraire : la charge d'allure varie en 1/v², le facteur
  l'absorbe, aucune vitesse seuil n'est donc nécessaire ;
- sinon : HRSS brute, séance marquée incomplète (charge sous-estimée).

Le seuil de 80 % et le minimum de courses de calage sont des hypothèses.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median

TYPES_COURSE = frozenset({"Run", "TrailRun", "VirtualRun"})
VITESSE_REFERENCE_MS = 4.0
COUVERTURE_MIN = 0.8
CALAGE_MIN = 5  # en dessous, le facteur personnel n'est pas fiable : pas d'estimation par l'allure


@dataclass(frozen=True)
class ChargeCorrigee:
    valeur: float
    qualite: str  # mesuree | estimee | incomplete


def facteur_allure(lignes: Iterable[dict]) -> float | None:
    """Facteur charge d'allure -> HRSS, calé sur les courses bien couvertes ; None s'il y en a trop peu."""
    rapports = [
        r["charge"] / r["couverture_fc"] / r["tss_allure_brut"]
        for r in lignes
        if r["type"] in TYPES_COURSE
        and (r["couverture_fc"] or 0) >= COUVERTURE_MIN
        and (r["tss_allure_brut"] or 0) > 0
        and r["charge"] > 0
    ]
    return median(rapports) if len(rapports) >= CALAGE_MIN else None


def corriger(ligne: dict, facteur: float | None) -> ChargeCorrigee:
    couverture = ligne["couverture_fc"] or 0.0
    if couverture >= COUVERTURE_MIN:
        return ChargeCorrigee(ligne["charge"] / couverture, "mesuree")
    if facteur and ligne["type"] in TYPES_COURSE and (ligne["tss_allure_brut"] or 0) > 0:
        return ChargeCorrigee(ligne["tss_allure_brut"] * facteur, "estimee")
    return ChargeCorrigee(ligne["charge"], "incomplete")
