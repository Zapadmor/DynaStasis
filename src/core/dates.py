"""Dates en français, sans dépendre de la locale du système."""

from __future__ import annotations

import datetime

_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_MOIS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)  # fmt: skip


def date_longue(d: datetime.date) -> str:
    """« Jeudi 10 décembre »"""
    jour = "1er" if d.day == 1 else d.day
    return f"{_JOURS[d.weekday()].capitalize()} {jour} {_MOIS[d.month - 1]}"
