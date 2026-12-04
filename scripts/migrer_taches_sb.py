#!/usr/bin/env python3
"""Migre les tâches ouvertes de DynaStasis vers second-brain (`sb`), à lancer une seule fois.

Tâches migrées :
  - `taches` au statut `todo`, hors objectifs à jalons (voir plus bas) : projet sb = titre de l'objectif, échéance, priorité convertie,
    description (et créneau horaire s'il existe) ;
  - `projet_taches` non faites : projet sb = titre du projet, phase en préfixe du titre.
Objectifs à jalons, jamais migrés (même règle que `objectifs_service.objectifs_jalons`) : macro-cycle
Vigueur (`vigueur.macro_cycle_objectif`) et objectif pro de l'audit (`forge.objectif_pro_titre`).
Leurs tâches restent gérées dans DynaStasis (Vigueur → Charge, audit hebdo).
Les tâches faites ou annulées ne sont pas migrées : elles restent dans DynaStasis et dans la sauvegarde.

Toujours, même à blanc : export CSV + JSON de `taches`, `objectifs`, `projets`, `projet_phases`,
`projet_taches` dans le dossier de sauvegarde. La base DynaStasis n'est ouverte qu'en lecture.

    python3 scripts/migrer_taches_sb.py                 # à blanc : affiche les commandes sb
    python3 scripts/migrer_taches_sb.py --apply         # exécute, écrit correspondance.csv

Priorités : DynaStasis 1 Haute / 2 Normale / 3 Basse ; sb 1 urgent … 4 « un jour ».
Correspondance par défaut 1→2, 2→3, 3→4 (`--prio 1:2,2:3,3:4`).
Chaque tâche est ajoutée par `sb task add <titre>`, puis titre, échéance, priorité, projet et
description sont fixés par `sb task edit` : l'analyseur de sb (dates en anglais, `!!`, `~2h`)
ne peut donc rien déformer. L'identifiant sb est relu dans `$SB_HOME/data/brain.db` (lecture seule).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("taches", "objectifs", "projets", "projet_phases", "projet_taches")
PRIO_DEFAUT = {1: 2, 2: 3, 3: 4}
PRIO_PROJET_TACHE = 3  # sb « normal » : projet_taches n'a pas de priorité


def parse_prio(texte: str) -> dict[int, int]:
    """'1:2,2:3,3:4' -> {1: 2, 2: 3, 3: 4} ; refuse une priorité sb hors 1..4 ou une clé manquante."""
    table = {}
    for paire in texte.split(","):
        src, dst = (int(x) for x in paire.split(":"))
        if not 1 <= dst <= 4:
            raise ValueError(f"priorité sb hors 1..4 : {dst}")
        table[src] = dst
    if set(table) != {1, 2, 3}:
        raise ValueError("il faut une correspondance pour 1, 2 et 3")
    return table


def exporter(conn: sqlite3.Connection, dest: Path) -> dict[str, int]:
    """Écrit `<table>.csv` et `<table>.json` pour chaque table ; renvoie le nombre de lignes."""
    dest.mkdir(parents=True, exist_ok=True)
    comptes = {}
    for table in TABLES:
        cur = conn.execute(f"SELECT * FROM {table} ORDER BY id")  # noqa: S608 (noms fixes)
        cols = [c[0] for c in cur.description]
        lignes = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        with open(dest / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(lignes)
        (dest / f"{table}.json").write_text(
            json.dumps(lignes, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        comptes[table] = len(lignes)
    return comptes


def _description(base: str | None, h_debut: str | None, h_fin: str | None, origine: str) -> str:
    parties = [base.strip()] if base and base.strip() else []
    if h_debut or h_fin:
        parties.append(f"Créneau : {h_debut or '?'}–{h_fin or '?'}")
    parties.append(f"(migré de DynaStasis, {origine})")
    return "\n\n".join(parties)


def _profil(conn: sqlite3.Connection, cle: str):
    row = conn.execute("SELECT valeur_json FROM profil_contenu WHERE cle = ?", (cle,)).fetchone()
    return json.loads(row[0]) if row else None


def objectifs_jalons(conn: sqlite3.Connection) -> set[int]:
    """Copie, en SQL direct (base ouverte en lecture seule), de `objectifs_service.objectifs_jalons`."""
    ids: set[int] = set()
    vigueur = _profil(conn, "vigueur.macro_cycle_objectif")
    if vigueur is not None:
        ids.add(int(vigueur))
    titre_pro = _profil(conn, "forge.objectif_pro_titre")
    if titre_pro:
        row = conn.execute(
            "SELECT id FROM objectifs WHERE titre = ? AND statut = 'actif'", (titre_pro,)
        ).fetchone()
        if row:
            ids.add(row[0])
    return ids


def a_migrer(conn: sqlite3.Connection, prio: dict[int, int]) -> list[dict]:
    """Liste des tâches à créer dans sb, dans un ordre stable."""
    exclus = objectifs_jalons(conn)
    items = []
    for r in conn.execute(
        """SELECT t.id, t.titre, t.description, t.priorite, t.date_echeance,
                  t.heure_debut, t.heure_fin, o.titre AS objectif, t.objectif_id
           FROM taches t LEFT JOIN objectifs o ON o.id = t.objectif_id
           WHERE t.statut = 'todo' ORDER BY t.id"""
    ):
        if r[8] in exclus:
            continue
        items.append(
            {
                "origine": f"taches.id={r[0]}",
                "titre": r[1].strip(),
                "echeance": r[4][:10] if r[4] else None,
                "priorite": prio[r[3]],
                "projet": r[7],
                "description": _description(r[2], r[5], r[6], f"taches.id={r[0]}"),
            }
        )
    for r in conn.execute(
        """SELECT pt.id, pt.libelle, ph.titre, p.titre
           FROM projet_taches pt
           JOIN projet_phases ph ON ph.id = pt.phase_id
           JOIN projets p ON p.id = ph.projet_id
           WHERE pt.fait = 0 ORDER BY p.id, ph.ordre, pt.ordre, pt.id"""
    ):
        items.append(
            {
                "origine": f"projet_taches.id={r[0]}",
                "titre": f"{r[2].strip()} — {r[1].strip()}",
                "echeance": None,
                "priorite": PRIO_PROJET_TACHE,
                "projet": r[3],
                "description": _description(None, None, None, f"projet_taches.id={r[0]}"),
            }
        )
    return items


def commande_edit(sb: str, sb_id: int | str, item: dict) -> list[str]:
    cmd = [sb, "task", "edit", str(sb_id), "--title", item["titre"]]
    cmd += ["--priority", str(item["priorite"]), "--desc", item["description"]]
    if item["echeance"]:
        cmd += ["--due", item["echeance"]]
    if item["projet"]:
        cmd += ["--project", item["projet"]]
    return cmd


def _dernier_id(sb_db: Path) -> int:
    c = sqlite3.connect(f"file:{sb_db}?mode=ro", uri=True)
    try:
        return c.execute("SELECT COALESCE(MAX(id), 0) FROM tasks").fetchone()[0]
    finally:
        c.close()


def appliquer(items: list[dict], sb: str, sb_db: Path, dest: Path) -> list[tuple[str, int]]:
    """Crée chaque tâche dans sb ; s'arrête à la première erreur (la correspondance déjà écrite reste)."""
    faits: list[tuple[str, int]] = []
    chemin = dest / "correspondance.csv"
    with open(chemin, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["origine", "sb_id", "titre"])
        for item in items:
            avant = _dernier_id(sb_db)
            out = subprocess.run(
                [sb, "task", "add", item["titre"]], capture_output=True, text=True, check=True
            ).stdout
            sb_id = _dernier_id(sb_db)
            if sb_id == avant or "task added" not in out:
                raise RuntimeError(
                    f"{item['origine']} : sb n'a pas créé de tâche ({out.strip()!r})"
                )
            subprocess.run(
                commande_edit(sb, sb_id, item), capture_output=True, text=True, check=True
            )
            w.writerow([item["origine"], sb_id, item["titre"]])
            f.flush()
            faits.append((item["origine"], sb_id))
    return faits


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ.get("DYNASTASIS_DB", ROOT / "db" / "dynastasie.db")),
    )
    p.add_argument("--sb", default="sb", help="exécutable sb (défaut : sb dans le PATH)")
    p.add_argument(
        "--sb-home",
        type=Path,
        default=Path(os.environ.get("SB_HOME", Path.home() / "second-brain")),
    )
    p.add_argument("--dest", type=Path, default=None, help="dossier de sauvegarde")
    p.add_argument("--prio", default="1:2,2:3,3:4")
    p.add_argument("--apply", action="store_true", help="exécuter (sinon à blanc)")
    a = p.parse_args(argv)

    prio = parse_prio(a.prio)
    dest = a.dest or (
        Path.home()
        / "DynaStasie"
        / "SAUVEGARDES_DB"
        / f"taches_avant_sb_{datetime.now():%Y%m%d_%H%M%S}"
    )
    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        comptes = exporter(conn, dest)
        items = a_migrer(conn, prio)
        exclus = objectifs_jalons(conn)
    finally:
        conn.close()
    print(f"Sauvegarde : {dest} ({', '.join(f'{t} {n}' for t, n in comptes.items())})")
    print(
        f"{len(items)} tâches à migrer, priorités {prio}, objectifs à jalons exclus : {sorted(exclus)}"
    )

    if not a.apply:
        for item in items:
            print(f"\n# {item['origine']}")
            print(
                " ".join(
                    repr(x) if " " in x or "\n" in x else x
                    for x in [a.sb, "task", "add", item["titre"]]
                )
            )
            print(
                " ".join(
                    repr(x) if " " in x or "\n" in x else x
                    for x in commande_edit(a.sb, "<id>", item)
                )
            )
        print("\nÀ blanc : rien n'a été écrit dans sb. Relancer avec --apply.")
        return 0

    sb_db = a.sb_home / "data" / "brain.db"
    if not sb_db.is_file():
        print(
            f"Base sb introuvable : {sb_db} (lancer `sb init`, ou passer --sb-home)",
            file=sys.stderr,
        )
        return 1
    faits = appliquer(items, a.sb, sb_db, dest)
    print(f"{len(faits)} tâches créées dans sb ; correspondance : {dest / 'correspondance.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
