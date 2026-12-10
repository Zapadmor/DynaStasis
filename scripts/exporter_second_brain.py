#!/usr/bin/env python3
"""Exporte tâches et agenda de second-brain (`sb`) vers data/second_brain.json, lu par l'application.

À lancer sur l'hôte (timer `dynastasie-second-brain`). `sb serve` et `sb daemon` s'excluent (même
verrou) : l'API est donc ouverte quelques instants sur une COPIE de la base, sans les accès Google.
La base de second-brain n'est ouverte qu'en lecture, le démon continue de tourner.

    python3 scripts/exporter_second_brain.py [--sb-home ~/second-brain] [--sortie data/second_brain.json]
        [--jours 7]

`connu_jusqu_au` : dernier jour dont les occupations Google sont connues de `sb` (`horizon_days`) ; au-delà,
un jour vide n'est pas un jour libre (le coach refuse d'y planifier).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
JOURS = 7
_TACHE = ("id", "kind", "title", "status", "priority", "due", "estimate_min", "project")
_ENTREE = ("kind", "title", "start", "end", "status", "all_day")


def copier(source: Path, dest: Path) -> None:
    """Copie cohérente de la base, configuration réduite : ni modèle, ni Google, ni synchro."""
    (dest / "data").mkdir(parents=True)
    (dest / "vault").mkdir()
    entree = sqlite3.connect(f"{(source / 'data' / 'brain.db').as_uri()}?mode=ro", uri=True)
    sortie = sqlite3.connect(dest / "data" / "brain.db")
    try:
        entree.backup(sortie)
    finally:
        entree.close()
        sortie.close()
    config = source / "config.toml"
    fuseau = (
        re.search(r'^timezone\s*=\s*"([\w/+-]+)"', config.read_text(encoding="utf-8"), re.M)
        if config.is_file()
        else None
    )
    horizon = (
        re.search(r"^horizon_days\s*=\s*(\d+)", config.read_text(encoding="utf-8"), re.M)
        if config.is_file()
        else None
    )
    (dest / "config.toml").write_text(
        (f'timezone = "{fuseau[1]}"\n' if fuseau else "")
        + (f"[schedule]\nhorizon_days = {horizon[1]}\n" if horizon else "")
        + '[provider]\nkind = "none"\n[calendar]\nenabled = false\n[sync]\nenabled = false\n',
        encoding="utf-8",
    )


def _horizon(home: Path) -> int:
    """Jours d'occupations lus par `sb calendar sync` (`[schedule] horizon_days`, 14 par défaut ; la
    lecture s'arrête à J + horizon + 1, le dernier jour est donc partiel et compté inconnu)."""
    source = home / "config.toml"
    texte = source.read_text(encoding="utf-8") if source.is_file() else ""
    trouve = re.search(r"^horizon_days\s*=\s*(\d+)", texte, re.M)
    return int(trouve[1]) if trouve else 14


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def interroger(sb: str, home: Path, aujourd_hui: datetime.date, jours: int = JOURS) -> dict:
    """Tâches classées par `sb`, et agenda des prochains jours, par l'API /v1/."""
    jeton, port = secrets.token_urlsafe(32), _port_libre()
    serveur = subprocess.Popen(
        [sb, "--home", str(home), "serve", "--bind", f"127.0.0.1:{port}"],
        env={**os.environ, "SB_API_TOKEN": jeton},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def lire(route: str) -> dict:
        requete = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/{route}", headers={"Authorization": f"Bearer {jeton}"}
        )
        with urllib.request.urlopen(requete, timeout=10) as r:
            return json.load(r)

    try:
        for essai in range(50):
            try:
                lire("health")
                break
            except OSError:
                if serveur.poll() is not None or essai == 49:
                    raise RuntimeError("`sb serve` ne démarre pas") from None
                time.sleep(0.1)
        jours = [aujourd_hui + datetime.timedelta(days=i) for i in range(jours)]
        return {
            "taches": [{k: t.get(k) for k in _TACHE} for t in lire("tasks?limit=200")["tasks"]],
            "agenda": [
                {
                    "jour": j.isoformat(),
                    "entrees": [
                        {k: e.get(k) for k in _ENTREE}
                        for e in lire(f"agenda?date={j.isoformat()}")["items"]
                    ],
                }
                for j in jours
            ],
        }
    finally:
        serveur.terminate()
        try:
            serveur.wait(timeout=5)
        except subprocess.TimeoutExpired:
            serveur.kill()
            serveur.wait()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    p.add_argument(
        "--sb-home",
        type=Path,
        default=Path(os.environ.get("SB_HOME") or Path.home() / "second-brain"),
    )
    p.add_argument("--sb", default=shutil.which("sb") or str(Path.home() / ".local/bin/sb"))
    p.add_argument("--sortie", type=Path, default=RACINE / "data" / "second_brain.json")
    p.add_argument("--jours", type=int, default=JOURS, help="jours d'agenda exportés")
    a = p.parse_args(argv)
    maintenant = datetime.datetime.now().astimezone()
    try:
        with tempfile.TemporaryDirectory(prefix="sb-lecture-") as tmp:
            copie = Path(tmp) / "home"
            copier(a.sb_home.expanduser().resolve(), copie)
            horizon = _horizon(copie)
            contenu = interroger(a.sb, copie, maintenant.date(), a.jours)
    except (OSError, sqlite3.Error, RuntimeError, ValueError, KeyError) as exc:
        print(f"Export second-brain impossible : {exc}", file=sys.stderr)
        return 1
    a.sortie.parent.mkdir(parents=True, exist_ok=True)
    provisoire = a.sortie.with_suffix(".tmp")
    provisoire.touch(mode=0o600)
    provisoire.write_text(
        json.dumps(
            {
                "exporte_le": maintenant.isoformat(timespec="seconds"),
                "connu_jusqu_au": (
                    maintenant.date() + datetime.timedelta(days=horizon)
                ).isoformat(),
                **contenu,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    provisoire.replace(a.sortie)
    print(f"{len(contenu['taches'])} tâches exportées vers {a.sortie}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
