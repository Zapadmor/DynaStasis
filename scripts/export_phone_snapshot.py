"""Exporte l'état de la semaine (score, piliers, critères) vers le lanceur Android.

Lecture seule sur la base. Écrit `data/phone_snapshot.json`, puis le pousse via adb dans le dossier
fichiers de l'app Escape Launcher.

    env/bin/python scripts/export_phone_snapshot.py [--serial <adb serial>] [--no-push]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core import user_config  # noqa: E402

DB = ROOT / "db" / "dynastasie.db"
OUT = ROOT / "data" / "phone_snapshot.json"
PKG = "com.geecee.escapelauncher"
REMOTE = f"/sdcard/Android/data/{PKG}/files/dyna_snapshot.json"

# Même répartition que src/app/views/dashboard.py (_scores_from_row)
PILIERS = {
    "VIGUEUR": ["entrainement", "seances", "pas", "sommeil", "charge_fraicheur"],
    "FORGE": ["engagement", "projets_fond"],
    "LOGOS": ["deep_focus", "projets_fond"],
    "RESONANCE": ["ecran", "cloture"],
}
DETAILS = [
    "seances",
    "entrainement_min",
    "pas_total",
    "sleep_moy",
    "hrv_moy",
    "deep_focus_min",
    "screen_distraction_min",
    "focus_projets_fond_min",
    "mode_actif",
]


N_WEEKS_MEDIAN = 4  # comme dashboard._N_WEEKS_MEDIAN


def _med(vals: list[float]) -> float:
    s = sorted(v for v in vals if v is not None)
    if not s:
        return 0.0
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _scores(r: dict) -> dict[str, float | None]:
    scores: dict[str, float | None] = {}
    for name, criteres in PILIERS.items():
        actifs = [c for c in criteres if user_config.critere_actif(c)]
        scores[name] = (
            round(100.0 * sum(r[f"ok_{c}"] or 0 for c in actifs) / len(actifs), 1)
            if actifs and user_config.pilier_actif(name)
            else None
        )
    return scores


def _mediane(conn: sqlite3.Connection, before: str) -> dict | None:
    """Médiane des 4 dernières semaines complètes non gelées, strictement avant la semaine courante
    (même règle que dashboard._get_median_pentagon). None s'il y en a moins de 4."""
    rows = conn.execute(
        "SELECT v.* FROM v_score_semaine v JOIN semaines_audit sa ON sa.id = v.id"
        " WHERE v.week_start < ? AND sa.is_frozen = 0 ORDER BY v.week_start DESC LIMIT ?",
        (before, N_WEEKS_MEDIAN),
    ).fetchall()
    if len(rows) < N_WEEKS_MEDIAN:
        return None
    per = [(_scores(dict(r)), r["score_semaine"]) for r in rows]
    out: dict[str, float | None] = {}
    for name in PILIERS:
        vals = [s[name] for s, _ in per if s[name] is not None]
        out[name] = round(_med(vals), 1) if vals else None
    return {
        "piliers": out,
        "score_semaine": round(_med([sc for _, sc in per]), 1),
        "semaines": [r["week_start"] for r in rows],
    }


def build() -> dict:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM v_score_semaine ORDER BY week_start DESC LIMIT 1").fetchone()
    if row is None:
        raise SystemExit("Aucune semaine dans v_score_semaine")
    r = dict(row)
    mediane = _mediane(conn, r["week_start"])
    conn.close()
    scores = _scores(r)
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "week_start": r["week_start"],
        "score_semaine": r["score_semaine"],
        "piliers": scores,
        "mediane": mediane,
        "ok": {k[3:]: bool(v) for k, v in r.items() if k.startswith("ok_")},
        "details": {k: r[k] for k in DETAILS},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial")
    ap.add_argument("--no-push", action="store_true")
    args = ap.parse_args()
    snap = build()
    OUT.write_text(json.dumps(snap, ensure_ascii=False, indent=2))
    print(f"écrit {OUT}")
    if args.no_push:
        return 0
    adb = ["adb"] + (["-s", args.serial] if args.serial else [])
    subprocess.run([*adb, "shell", "mkdir", "-p", REMOTE.rsplit("/", 1)[0]], check=True)
    subprocess.run([*adb, "push", str(OUT), REMOTE], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
