"""Habillage « Manuscrit » : palettes, thèmes, dessin de l'accueil, absence d'icônes."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]


def test_les_deux_variantes_ont_les_memes_cles():
    cfg = tomllib.loads((RACINE / "src" / "styles.toml").read_text(encoding="utf-8"))
    assert {s: set(v) for s, v in cfg["clair"].items()} == {
        s: set(v) for s, v in cfg["sombre"].items()
    }


@pytest.mark.parametrize(("variante", "section"), [("clair", "light"), ("sombre", "dark")])
def test_teintes_lisibles_sur_le_papier(variante, section):
    from src.app.theme import _luminance

    cfg = tomllib.loads((RACINE / "src" / "styles.toml").read_text(encoding="utf-8"))
    theme = tomllib.loads((RACINE / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    fond = _luminance(theme["theme"][section]["backgroundColor"])
    for nom, teinte in cfg[variante]["palette"].items():
        haut, bas = sorted((_luminance(teinte), fond), reverse=True)
        assert (haut + 0.05) / (bas + 0.05) >= 4.5, nom


def test_teintes_suivent_la_variante(monkeypatch):
    from src import styles

    monkeypatch.setattr(styles, "variante", lambda: "clair")
    clair = styles.PALETTE["encre"]
    monkeypatch.setattr(styles, "variante", lambda: "sombre")
    assert styles.PALETTE["encre"] != clair


def test_appliquer_un_theme_ne_change_que_sa_variante(tmp_path, monkeypatch):
    from src.app import theme

    config = tmp_path / "config.toml"
    avant = (RACINE / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    config.write_text(avant, encoding="utf-8")
    monkeypatch.setattr(theme, "_CONFIG_FILE", config)
    assert theme.apply_theme("obsidian_gold") == "dark"
    a, b = tomllib.loads(avant)["theme"], tomllib.loads(config.read_text(encoding="utf-8"))["theme"]
    assert b["dark"]["backgroundColor"] == b["dark"]["sidebar"]["backgroundColor"] == "#121212"
    assert b["light"] == a["light"] and b["fontFaces"] == a["fontFaces"]
    assert theme.apply_theme("manuscrit_sombre") == "dark"
    assert config.read_text(encoding="utf-8") == avant


def test_secteurs_du_dessin():
    from src.services.dessin import secteurs

    s = {x["cle"]: x["score"] for x in secteurs({"VIGUEUR": 59.6, "RÉSONNANCE": 50.0})}
    assert s == {"VIGUEUR": 60, "FORGE": None, "RESONNANCE": 50, "SYSTEME": None, "LOGOS": None}


def test_ni_icone_ni_emoji_dans_l_interface():
    motif = re.compile("[\u2300-\u23ff\u25a0-\u27bf\u2b00-\u2bff\U0001f000-\U0001faff]|:material/")
    fichiers = [*(RACINE / "src" / "app").rglob("*.py"), *(RACINE / "src" / "api").rglob("*.js")]
    fautes = [
        f"{f.name}:{n}"
        for f in fichiers
        for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if motif.search(ligne)
    ]
    assert not fautes


def test_focus_commence_et_termine_depuis_le_dessin(demo_db):
    from src.services import dessin

    semaine = {"id": 1, "mode_actif": "ecole"}
    repos = dessin.donnees_focus(semaine)
    cles = [s["cle"] for s in repos["sujets"]]
    assert repos["active"] is None and "LOGOS" in cles and cles[-1] == "LIBRE"
    assert len(cles) <= 8  # places autour du cercle et taille du tableau du shader
    assert dessin.agir_focus("LOGOS") is None
    assert dessin.donnees_focus(semaine)["active"] == {"sujet": "Logos", "ecoule": 0}
    assert "déjà en cours" in dessin.agir_focus("LIBRE")
    assert dessin.agir_focus("terminer") is None
    assert dessin.donnees_focus(None)["active"] is None


def test_cadran_api(demo_db, monkeypatch):
    from fastapi.testclient import TestClient

    from src.api.main import app

    monkeypatch.setenv("DYNASTASIS_API_TOKEN", "essai")
    client = TestClient(app)
    entete = {"Authorization": "Bearer essai"}
    assert client.get("/api/cadran").status_code == 401
    assert client.post("/api/cadran/focus", json={"choix": "LOGOS"}).status_code == 401
    assert len(client.get("/api/cadran", headers=entete).json()["secteurs"]) == 5

    from src.services import dessin

    for choix in (("ops", "sombre"), ("manuscrit", "clair"), ("ops", "clair")):
        dessin.partager_apparence(*choix)
        recu = client.get("/api/cadran", headers=entete).json()
        assert (recu["habillage"], recu["variante"]) == choix

    def agir(choix):
        return client.post("/api/cadran/focus", json={"choix": choix}, headers=entete)

    assert agir("INCONNU").status_code == 422
    assert agir("LOGOS").json()["focus"]["active"]["sujet"] == "Logos"
    assert agir("LIBRE").json()["refus"]
    fin = agir("terminer").json()
    assert fin["refus"] is None and fin["focus"]["active"] is None


def test_cadran_reste_dans_l_ecran():
    from scripts.cadran import COTE, placer

    zone = (0, 32, 1920, 1168)
    for centre in ((0, 0), (1920, 1200), (0, 1200), (960, 600), (5000, -300)):
        x, y, _ = placer(centre, zone)
        assert 0 <= x <= 1920 - COTE and 32 <= y <= 1200 - COTE
    assert placer((1900, 1190), zone)[2] == (1, 1)
    assert placer((10, 40), zone)[2] == (-1, -1)
