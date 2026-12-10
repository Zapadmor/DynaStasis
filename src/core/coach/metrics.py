"""Charge et volumes récents, sur deux axes séparés : endurance (HRSS corrigée) et force (UA).

Les deux unités ne sont pas comparables (docs/charge-force.md) : chaque axe a sa charge aiguë, sa charge
chronique et son ACWR, jamais de somme. Les fenêtres finissent aujourd'hui inclus.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, replace

from src.core.coach.sports import ENDURANCE

PAUSE_MAX = datetime.timedelta(minutes=30)  # au-delà, deux enregistrements sont deux séances


@dataclass(frozen=True)
class Activite:
    debut: datetime.datetime
    sport: str
    duree_min: float
    charge: float
    axe: str = "endurance"  # endurance | force
    fin: datetime.datetime | None = None
    distance_km: float = 0.0
    z12_min: float = 0.0  # temps en Z1-Z2, sur la part couverte par la FC
    fc_min: float = 0.0  # temps couvert par la FC
    qualite: str = "mesuree"

    @property
    def jour(self) -> datetime.date:
        return self.debut.date()


def regrouper(activites: list[Activite]) -> list[Activite]:
    """Réunit les enregistrements successifs d'une même séance (échauffement, corps, retour au calme)."""
    out: list[Activite] = []
    for a in sorted(activites, key=lambda a: (a.axe, a.sport, a.debut)):
        p = out[-1] if out else None
        if (
            p
            and a.axe == p.axe == "endurance"
            and a.sport == p.sport
            and a.jour == p.jour
            and p.fin
            and a.debut - p.fin < PAUSE_MAX
        ):
            out[-1] = replace(
                p,
                fin=a.fin,
                duree_min=p.duree_min + a.duree_min,
                charge=p.charge + a.charge,
                distance_km=p.distance_km + a.distance_km,
                z12_min=p.z12_min + a.z12_min,
                fc_min=p.fc_min + a.fc_min,
                qualite=p.qualite if p.qualite == a.qualite else "estimee",
            )
        else:
            out.append(a)
    return sorted(out, key=lambda a: a.debut)


def _fenetre(acts: list[Activite], fin: datetime.date, jours: int) -> list[Activite]:
    return [a for a in acts if fin - datetime.timedelta(days=jours) < a.jour <= fin]


def _axe(acts: list[Activite], axe: str, today: datetime.date) -> dict:
    aigue = sum(a.charge for a in _fenetre(acts, today, 7) if a.axe == axe)
    chronique = sum(a.charge for a in _fenetre(acts, today, 28) if a.axe == axe) / 4
    return {
        "aigue_7j": round(aigue),
        "chronique_hebdo": round(chronique),
        "acwr": round(aigue / chronique, 2) if chronique else None,
    }


def compute(activites: list[Activite], today: datetime.date) -> dict:
    acts = regrouper(activites)
    semaines = []
    for k in range(4):  # [0] : les 7 derniers jours
        w = _fenetre(acts, today - datetime.timedelta(days=7 * k), 7)
        semaines.append(
            {
                "course_km": round(sum(a.distance_km for a in w if a.sport == "course"), 1),
                "velo_h": round(sum(a.duree_min for a in w if a.sport == "velo") / 60, 1),
                "natation_km": round(sum(a.distance_km for a in w if a.sport == "natation"), 1),
                "charge_endurance": round(sum(a.charge for a in w if a.axe == "endurance")),
                "charge_force": round(sum(a.charge for a in w if a.axe == "force")),
                "seances_force": sum(a.axe == "force" for a in w),
            }
        )
    d28 = _fenetre(acts, today, 28)
    endurance = [a for a in d28 if a.axe == "endurance"]
    entrainement = [a for a in endurance if a.sport in ENDURANCE]
    fc = sum(a.fc_min for a in entrainement)
    duree = sum(a.duree_min for a in entrainement)
    charge = sum(a.charge for a in endurance)
    plus_longue: dict[str, int] = {}
    for a in _fenetre(acts, today, 30):
        plus_longue[a.sport] = max(plus_longue.get(a.sport, 0), round(a.duree_min))
    course = [a for a in d28 if a.sport == "course" and a.distance_km > 0]
    km = sum(a.distance_km for a in course)
    return {
        "endurance": _axe(acts, "endurance", today),
        "force": _axe(acts, "force", today),
        "semaines": semaines,
        "pct_z1_z2_28j": round(sum(a.z12_min for a in entrainement) / fc, 2) if fc else None,
        "part_temps_avec_fc": round(fc / duree, 2) if duree else None,
        "part_charge_estimee": round(
            sum(a.charge for a in endurance if a.qualite != "mesuree") / charge, 2
        )
        if charge
        else None,
        "plus_longue_seance_30j_min": plus_longue,
        "course_min_par_km": round(sum(a.duree_min for a in course) / km, 2) if km else None,
    }
