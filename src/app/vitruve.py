"""Dessin de l'accueil : l'Homme de Vitruve, dont l'anneau d'écriture montre les scores.

Rendu WebGL dans static/vitruve.js, mise en page dans static/custom.css (classes `vitruve-*`).
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from src.services.dessin import agir_focus, donnees_focus, secteurs
from src.styles import habillage


def _agir(key: str) -> None:
    """Début ou fin de focus. Seul un refus est annoncé : le dessin montre le reste."""
    choix = st.session_state[key].get("focus")
    if choix and (refus := agir_focus(choix)):
        st.session_state["focus_refus"] = refus


def _dessin(key: str, data: dict) -> None:
    statique = Path(__file__).parent / "static"
    js = "\n".join((statique / f).read_text(encoding="utf-8") for f in ("ops.js", "vitruve.js"))
    dessin = st.components.v2.component("vitruve", js=js, isolate_styles=False)
    resultat = dessin(
        key=key,
        data={
            **data,
            "habillage": habillage(),
            "focus": donnees_focus(st.session_state.get("semaine")),
        },
        on_ouvrir_change=lambda: None,
        on_focus_change=lambda: _agir(key),
    )
    if refus := st.session_state.pop("focus_refus", None):
        st.toast(refus)
    page = st.session_state.get("pages", {}).get(resultat.ouvrir)
    if page:
        st.switch_page(page)


def render_vitruve(scores: dict[str, float]) -> None:
    """Dessin de l'accueil ; un clic sur un nom ouvre la page du pilier."""
    _dessin("vitruve", {"secteurs": secteurs(scores), "reduit": False, "courant": None})


@st.fragment(run_every=60)
def render_boussole(courant: str) -> None:
    """Le même dessin en petit, en haut des autres pages : la navigation reste la même partout.

    Les noms ouvrent les piliers, la figure ramène à l'accueil. Fragment : commencer ou terminer
    un focus ne relance pas la page."""
    with st.container(key="boussole"):
        _dessin("boussole_dessin", {"secteurs": secteurs({}), "reduit": True, "courant": courant})
