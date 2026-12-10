"""Sports du coach : correspondance avec Intervals.icu, axe de charge, matériel nécessaire."""

from __future__ import annotations

from src.core.charge.correction import TYPES_COURSE

TYPES = {
    **dict.fromkeys(TYPES_COURSE, "course"),
    **dict.fromkeys(("Ride", "VirtualRide", "GravelRide", "MountainBikeRide", "EBikeRide"), "velo"),
    **dict.fromkeys(("Swim", "OpenWaterSwim"), "natation"),
}
ENDURANCE = frozenset({"course", "velo", "natation", "brick"})
FORCE = frozenset({"force", "calisthenie", "bras_de_fer", "work_capacity"})
# Un des éléments suffit ; sport absent : aucun matériel requis.
MATERIEL = {
    "velo": ("velo_route", "home_trainer"),
    "brick": ("velo_route", "home_trainer"),
    "natation": ("piscine", "eau_libre"),
    "force": ("salle",),
}


def disponible(sport: str, materiel: list[str]) -> bool:
    requis = MATERIEL.get(sport)
    return requis is None or any(m in materiel for m in requis)
