"""Migration des tâches ouvertes vers second-brain : sélection, conversion, sauvegarde, exécution."""

from __future__ import annotations

import csv
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrer_taches_sb.py"
spec = importlib.util.spec_from_file_location("migrer_taches_sb", SCRIPT)
mig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mig)


def _donnees(conn):
    conn.execute(
        "INSERT INTO objectifs (id, titre, pilier) VALUES (1, 'Apprendre le piano', 'FORGE')"
    )
    # objectifs à jalons : macro-cycle Vigueur (id 2) et objectif pro (id 3), jamais migrés
    conn.execute("INSERT INTO objectifs (id, titre, pilier) VALUES (2, 'Physique', 'VIGUEUR')")
    conn.execute("INSERT INTO objectifs (id, titre, pilier) VALUES (3, 'Stage', 'FORGE')")
    conn.executemany(
        "INSERT INTO profil_contenu (cle, valeur_json) VALUES (?, ?)",
        [("vigueur.macro_cycle_objectif", "2"), ("forge.objectif_pro_titre", '"Stage"')],
    )
    conn.executemany(
        "INSERT INTO taches (id, titre, objectif_id, priorite, statut) VALUES (?, ?, ?, 2, 'todo')",
        [(10, "Jalon Vigueur", 2), (11, "Jalon pro", 3)],
    )
    conn.executemany(
        """INSERT INTO taches (id, titre, description, objectif_id, priorite, statut,
                               date_echeance, heure_debut, heure_fin)
           VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)""",
        [
            (1, "Code !! ~2h", "réviser", 1, "todo", "2099-01-10", "18:00", "19:30"),
            (2, "Déjà fait", None, 2, "fait", None, None, None),
            (3, "Annulée", None, 3, "annule", None, None, None),
            (4, " Plateau ", "", 3, "todo", "2099-02-01T00:00:00", None, None),
        ],
    )
    conn.execute("INSERT INTO projets (id, titre) VALUES (1, 'Site')")
    conn.execute(
        "INSERT INTO projet_phases (id, projet_id, ordre, titre) VALUES (1, 1, 0, 'Maquette')"
    )
    conn.executemany(
        "INSERT INTO projet_taches (id, phase_id, ordre, libelle, fait) VALUES (?, 1, ?, ?, ?)",
        [(1, 0, "Logo", 0), (2, 1, "Couleurs", 1)],
    )
    conn.commit()


def test_parse_prio():
    assert mig.parse_prio("1:2,2:3,3:4") == {1: 2, 2: 3, 3: 4}
    with pytest.raises(ValueError):
        mig.parse_prio("1:2,2:3,3:5")
    with pytest.raises(ValueError):
        mig.parse_prio("1:2,2:3")


def test_objectifs_a_jalons(conn):
    _donnees(conn)
    assert mig.objectifs_jalons(conn) == {2, 3}
    conn.execute("UPDATE objectifs SET statut = 'abandonne' WHERE id = 3")
    assert mig.objectifs_jalons(conn) == {2}


def test_regle_identique_au_service(db):
    """Le script recopie la règle du service : les deux doivent donner le même résultat."""
    from src.services import objectifs as objectifs_service

    c = sqlite3.connect(db)
    _donnees(c)
    assert mig.objectifs_jalons(c) == objectifs_service.objectifs_jalons() == {2, 3}
    c.close()


def test_selection_et_conversion(conn):
    _donnees(conn)
    items = mig.a_migrer(conn, mig.PRIO_DEFAUT)
    assert [i["origine"] for i in items] == ["taches.id=1", "taches.id=4", "projet_taches.id=1"]
    t1, t4, pt = items
    assert t1 == {
        "origine": "taches.id=1",
        "titre": "Code !! ~2h",
        "echeance": "2099-01-10",
        "priorite": 2,
        "projet": "Apprendre le piano",
        "description": "réviser\n\nCréneau : 18:00–19:30\n\n(migré de DynaStasis, taches.id=1)",
    }
    assert t4["titre"] == "Plateau" and t4["echeance"] == "2099-02-01" and t4["priorite"] == 4
    assert t4["description"] == "(migré de DynaStasis, taches.id=4)"
    assert pt["titre"] == "Maquette — Logo" and pt["projet"] == "Site" and pt["echeance"] is None


def test_commande_edit_fixe_tout_sans_passer_par_l_analyseur():
    item = {
        "titre": "Code !! ~2h",
        "echeance": "2099-01-10",
        "priorite": 2,
        "projet": "P",
        "description": "d",
    }
    assert mig.commande_edit("sb", 7, item) == [
        "sb", "task", "edit", "7", "--title", "Code !! ~2h", "--priority", "2",
        "--desc", "d", "--due", "2099-01-10", "--project", "P",
    ]  # fmt: skip
    sans = {**item, "echeance": None, "projet": None}
    assert "--due" not in mig.commande_edit("sb", 7, sans)
    assert "--project" not in mig.commande_edit("sb", 7, sans)


def test_export_complet(conn, tmp_path):
    _donnees(conn)
    comptes = mig.exporter(conn, tmp_path / "sauv")
    assert comptes == {
        "taches": 6,
        "objectifs": 3,
        "projets": 1,
        "projet_phases": 1,
        "projet_taches": 2,
    }
    lignes = json.loads((tmp_path / "sauv" / "taches.json").read_text())
    assert [r["statut"] for r in lignes] == ["todo", "fait", "annule", "todo", "todo", "todo"]
    with open(tmp_path / "sauv" / "taches.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 6


def _faux_sb(tmp_path: Path) -> tuple[Path, Path]:
    """Faux `sb` : `task add` insère une ligne, `task edit` journalise ses arguments."""
    home = tmp_path / "sbhome"
    (home / "data").mkdir(parents=True)
    base = home / "data" / "brain.db"
    sqlite3.connect(base).execute(
        "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT)"
    ).connection.commit()
    exe = tmp_path / "sb"
    exe.write_text(
        f"""#!{sys.executable}
import json, sqlite3, sys
a = sys.argv[1:]
if a[:2] == ["task", "add"]:
    c = sqlite3.connect({str(base)!r}); c.execute("INSERT INTO tasks (title) VALUES (?)", (a[2],)); c.commit()
    print("task added")
elif a[:2] == ["task", "edit"]:
    open({str(tmp_path / "edits.jsonl")!r}, "a").write(json.dumps(a) + "\\n")
"""
    )
    exe.chmod(0o755)
    return exe, home


def test_apply_bout_en_bout(db, tmp_path):
    c = sqlite3.connect(db)
    _donnees(c)
    c.close()
    exe, home = _faux_sb(tmp_path)
    dest = tmp_path / "sauv"
    rc = mig.main(
        ["--db", str(db), "--sb", str(exe), "--sb-home", str(home), "--dest", str(dest), "--apply"]
    )
    assert rc == 0
    with open(dest / "correspondance.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [(r["origine"], r["sb_id"]) for r in rows] == [
        ("taches.id=1", "1"),
        ("taches.id=4", "2"),
        ("projet_taches.id=1", "3"),
    ]
    edits = [json.loads(x) for x in (tmp_path / "edits.jsonl").read_text().splitlines()]
    assert [e[2] for e in edits] == ["1", "2", "3"]
    # la base DynaStasis n'est pas modifiée
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM taches WHERE statut = 'todo'").fetchone()[0] == 4
    c.close()


def test_a_blanc_n_ecrit_rien_dans_sb(db, tmp_path, capsys):
    c = sqlite3.connect(db)
    _donnees(c)
    c.close()
    exe, home = _faux_sb(tmp_path)
    rc = mig.main(
        ["--db", str(db), "--sb", str(exe), "--sb-home", str(home), "--dest", str(tmp_path / "s")]
    )
    assert rc == 0
    assert (
        sqlite3.connect(home / "data" / "brain.db")
        .execute("SELECT COUNT(*) FROM tasks")
        .fetchone()[0]
        == 0
    )
    assert "3 tâches à migrer" in capsys.readouterr().out
    assert (tmp_path / "s" / "taches.json").exists()


def test_apply_s_arrete_si_sb_fusionne(db, tmp_path):
    """Titre déjà présent dans sb : `task add` fusionne au lieu de créer, on s'arrête."""
    c = sqlite3.connect(db)
    _donnees(c)
    c.close()
    exe, home = _faux_sb(tmp_path)
    exe.write_text(f"#!{sys.executable}\nprint('matched an existing task (1 updated)')\n")
    with pytest.raises(RuntimeError, match="taches.id=1"):
        mig.main(
            [
                "--db",
                str(db),
                "--sb",
                str(exe),
                "--sb-home",
                str(home),
                "--dest",
                str(tmp_path / "s"),
                "--apply",
            ]
        )
