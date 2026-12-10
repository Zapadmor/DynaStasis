"""Lecture de second-brain : tâches et agenda déposés par scripts/exporter_second_brain.py."""

from __future__ import annotations

import datetime
import json
import os
from dataclasses import dataclass
from pathlib import Path

from src.core.tz import now_local, tz

_DEFAUT = Path(__file__).resolve().parents[2] / "data" / "second_brain.json"
_PERIME = datetime.timedelta(minutes=30)  # l'export tourne toutes les 5 minutes


@dataclass(frozen=True)
class Export:
    exporte_le: datetime.datetime
    taches: list[dict]  # dans l'ordre de priorité calculé par sb
    agenda: list[dict]  # {"jour": date, "entrees": [{"debut", "fin", "titre", "fait"}]}

    @property
    def perime(self) -> bool:
        return datetime.datetime.now(tz()) - self.exporte_le > _PERIME


def _heure(instant: str) -> datetime.datetime:
    d = datetime.datetime.fromisoformat(instant)
    return (d if d.tzinfo else d.replace(tzinfo=datetime.UTC)).astimezone(tz())


def _entree(e: dict) -> dict:
    debut, fin = _heure(e["start"]), _heure(e["end"])
    journee = bool(e.get("all_day")) or fin - debut >= datetime.timedelta(hours=24)
    return {
        "debut": None if journee else f"{debut:%H:%M}",
        "fin": None if journee else f"{fin:%H:%M}",
        "titre": e.get("title") or "Occupé",
        "fait": e.get("status") == "done",
    }


def lire() -> Export | None:
    """Dernier export, ou None s'il n'existe pas ou n'est pas lisible."""
    chemin = Path(os.environ.get("SECOND_BRAIN_EXPORT") or _DEFAUT)
    aujourd_hui = now_local().date()
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
        agenda = [
            {"jour": jour, "entrees": [_entree(e) for e in j["entrees"]]}
            for j in brut["agenda"]
            if (jour := datetime.date.fromisoformat(j["jour"])) >= aujourd_hui
        ]
        taches = [
            {**t, "due": datetime.date.fromisoformat(t["due"][:10]) if t.get("due") else None}
            for t in brut["taches"]
        ]
        return Export(_heure(brut["exporte_le"]), taches, agenda)
    except (OSError, ValueError, KeyError, TypeError):
        return None
