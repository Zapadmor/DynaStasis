"""Charge d'une séance prévue, dans les mêmes unités que la charge mesurée. Calculée ici, jamais par le modèle.

- Endurance : formule HRSS à FC constante, une pour la part facile (Z1-Z2), une pour la part intense.
  Les FC représentatives sont une part de la FC seuil (réglages `charge.fc_facile`, `charge.fc_intense`).
- Force : médiane personnelle d'UA par minute. Grossier : l'intensité prévue n'est pas prise en compte.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from src.core.charge.endurance import HrssParams, hrss
from src.core.coach.sports import ENDURANCE, FORCE


@dataclass(frozen=True)
class Taux:
    facile_par_h: float
    intense_par_h: float
    force_par_min: float | None  # None : aucune séance de force de référence

    def en_dict(self) -> dict:
        return {k: round(v, 2) if v is not None else None for k, v in asdict(self).items()}


def taux(regles: dict, fc: HrssParams, force_par_min: float | None) -> Taux:
    def par_heure(part: float) -> float:
        return 60 * hrss({"heartrate": [part * fc.lthr] * 60}, fc)

    c = regles["charge"]
    return Taux(par_heure(c["fc_facile"]), par_heure(c["fc_intense"]), force_par_min)


def charge(seance: dict, t: Taux) -> tuple[str | None, float]:
    """(axe, charge) ; axe None pour la mobilité et le repos."""
    duree = seance["duree_min"]
    if seance["sport"] in ENDURANCE:
        facile = min(seance.get("duree_z1_z2_min") or 0, duree)
        return "endurance", (facile * t.facile_par_h + (duree - facile) * t.intense_par_h) / 60
    if seance["sport"] in FORCE:
        return "force", duree * (t.force_par_min or 0.0)
    return None, 0.0
