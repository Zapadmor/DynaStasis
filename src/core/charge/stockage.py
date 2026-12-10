"""Écriture/lecture des tables `charge_locale` (migration 014) et `charge_force_locale` (017).

Seul module du paquet qui touche SQLite. L'appelant gère le commit.
"""

from __future__ import annotations

import sqlite3

from src.core.charge.endurance import TYPES_HORS_CTL_INTERVALS, VERSION_ALGO, ChargeLocale
from src.core.charge.force import VERSION_ALGO_FORCE, ForceLoad


def enregistrer_charge_locale(
    conn: sqlite3.Connection,
    activity_id: str,
    date_entry: str,
    charge: ChargeLocale,
    type_activite: str | None = None,
    couverture_fc: float = 0.0,
    tss_allure_brut: float | None = None,
) -> None:
    """Insère ou remplace la charge locale d'une activité (`type_activite` : type Intervals).

    `couverture_fc` et `tss_allure_brut` servent à la charge corrigée (`correction.py`)."""
    conn.execute(
        "INSERT OR REPLACE INTO charge_locale"
        " (activity_id, date_entry, charge, methode, confiance, estime, version_algo, type,"
        " couverture_fc, tss_allure_brut)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            activity_id,
            date_entry,
            charge.valeur,
            charge.methode,
            charge.confiance,
            int(charge.estime),
            VERSION_ALGO,
            type_activite,
            couverture_fc,
            tss_allure_brut,
        ),
    )


def charge_locale_par_jour(conn: sqlite3.Connection) -> dict[str, float]:
    """Somme de la charge locale d'endurance par jour (dates ISO), toutes activités."""
    rows = conn.execute("SELECT date_entry, SUM(charge) FROM charge_locale GROUP BY date_entry")
    return {date: float(total) for date, total in rows}


def charge_locale_par_jour_ctl(conn: sqlite3.Connection) -> dict[str, float]:
    """Comme `charge_locale_par_jour`, hors types exclus du CTL par Intervals (Workout, WeightTraining).

    Le type vient de `charge_locale.type`, sinon de `intervals_activities` ; type inconnu : gardée."""
    exclus = sorted(TYPES_HORS_CTL_INTERVALS)
    marques = ",".join("?" * len(exclus))
    rows = conn.execute(
        "SELECT c.date_entry, SUM(c.charge) FROM charge_locale c"
        " LEFT JOIN intervals_activities a ON a.id = c.activity_id"
        " WHERE COALESCE(c.type, a.type) IS NULL"
        f" OR COALESCE(c.type, a.type) NOT IN ({marques})"
        " GROUP BY c.date_entry",
        exclus,
    )
    return {date: float(total) for date, total in rows}


def activites_calculees(conn: sqlite3.Connection) -> set[str]:
    """Identifiants d'activités déjà calculés avec la version courante de l'algorithme."""
    rows = conn.execute(
        "SELECT activity_id FROM charge_locale WHERE version_algo = ? AND couverture_fc IS NOT NULL",
        (VERSION_ALGO,),
    )
    return {r[0] for r in rows}


def enregistrer_charge_force(
    conn: sqlite3.Connection, session_id: int, date_entry: str, charge: ForceLoad
) -> None:
    """Insère ou remplace le coût local d'une séance de force."""
    conn.execute(
        "INSERT OR REPLACE INTO charge_force_locale"
        " (session_id, date_entry, charge, methode, confiance, flags, version_algo)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            session_id,
            date_entry,
            charge.value,
            charge.method,
            charge.confidence,
            ",".join(charge.flags),
            VERSION_ALGO_FORCE,
        ),
    )


def charge_force_par_jour(conn: sqlite3.Connection) -> dict[str, float]:
    """Somme du coût de force par jour (dates ISO)."""
    rows = conn.execute(
        "SELECT date_entry, SUM(charge) FROM charge_force_locale GROUP BY date_entry"
    )
    return {date: float(total) for date, total in rows}


def repartition_confiance_force(conn: sqlite3.Connection) -> dict[str, int]:
    """Nombre de séances de force par niveau de confiance."""
    rows = conn.execute("SELECT confiance, COUNT(*) FROM charge_force_locale GROUP BY confiance")
    return {conf: int(n) for conf, n in rows}
