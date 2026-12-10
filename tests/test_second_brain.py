"""Export de second-brain (copie + API) et lecture par l'application."""

from __future__ import annotations

import datetime
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.core.tz import now_local, tz
from src.services import second_brain

RACINE = Path(__file__).resolve().parents[1]


def _script():
    spec = importlib.util.spec_from_file_location(
        "exporter_second_brain", RACINE / "scripts" / "exporter_second_brain.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def export(tmp_path, monkeypatch):
    chemin = tmp_path / "second_brain.json"
    monkeypatch.setenv("SECOND_BRAIN_EXPORT", str(chemin))

    def ecrire(age_min: int = 0, **champs) -> None:
        jour = now_local().date()
        contenu = {
            "exporte_le": (
                datetime.datetime.now(tz()) - datetime.timedelta(minutes=age_min)
            ).isoformat(),
            "taches": [
                {
                    "kind": "task",
                    "title": "<b>Rapport</b>",
                    "due": jour.isoformat(),
                    "project": None,
                },
                {"kind": "deadline", "title": "Course", "due": None, "project": "Trail"},
            ],
            "agenda": [
                {"jour": (jour - datetime.timedelta(days=1)).isoformat(), "entrees": []},
                {
                    "jour": jour.isoformat(),
                    "entrees": [
                        {"title": "Cours", "start": f"{jour}T08:00:00Z", "end": f"{jour}T09:00:00Z"}
                    ],
                },
            ],
        }
        chemin.write_text(json.dumps({**contenu, **champs}), encoding="utf-8")

    return ecrire


def test_lecture_sans_fichier_ou_illisible(export):
    assert second_brain.lire() is None
    export(agenda="?")
    assert second_brain.lire() is None


def test_lecture_convertit_les_heures_et_ecarte_les_jours_passes(export):
    export(age_min=45)
    lu = second_brain.lire()
    assert lu.perime
    (jour,) = lu.agenda
    attendu = datetime.datetime.combine(
        jour["jour"], datetime.time(8), tzinfo=datetime.UTC
    ).astimezone(tz())
    assert jour["entrees"][0]["debut"] == f"{attendu:%H:%M}"


def _onglet():
    from src.app.views import second_brain

    second_brain.render()


def test_onglet_echappe_les_titres(export):
    export()
    at = AppTest.from_function(_onglet, default_timeout=60).run()
    assert not at.exception and not at.warning
    texte = " ".join(str(m.value) for m in at.markdown)
    assert "&lt;b&gt;Rapport" in texte and "<b>Rapport" not in texte
    assert "#### Échéances" in texte


def test_copie_sans_acces_google_et_source_intacte(tmp_path):
    source = tmp_path / "sb"
    (source / "data" / "secrets").mkdir(parents=True)
    (source / "data" / "secrets" / "google.json").write_text("secret")
    (source / "config.toml").write_text('timezone = "Europe/Paris"\n[provider]\nkind = "claude"\n')
    with sqlite3.connect(source / "data" / "brain.db") as c:
        c.execute("CREATE TABLE t (x)")
        c.execute("INSERT INTO t VALUES (1)")
    avant = (source / "data" / "brain.db").read_bytes()
    _script().copier(source, tmp_path / "copie")
    fichiers = {p.name for p in (tmp_path / "copie").rglob("*") if p.is_file()}
    assert fichiers == {"brain.db", "config.toml"}
    config = (tmp_path / "copie" / "config.toml").read_text()
    assert "Europe/Paris" in config and "claude" not in config
    assert (source / "data" / "brain.db").read_bytes() == avant


def test_export_impossible_garde_le_dernier_fichier(tmp_path):
    sortie = tmp_path / "sb.json"
    sortie.write_text("ancien")
    assert _script().main(["--sb-home", str(tmp_path / "absent"), "--sortie", str(sortie)]) == 1
    assert sortie.read_text() == "ancien"
