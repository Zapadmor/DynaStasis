"""Composants réutilisables DynaStasie — barre du haut, CSS, widgets.

Toutes les couleurs sont importées depuis src.styles (source unique de vérité).
Polices : .streamlit/config.toml. Habillage « Manuscrit » : static/custom.css.
"""

from __future__ import annotations

import html
import logging
import sqlite3
from pathlib import Path

import streamlit as st

from src.app import theme
from src.core.tz import today_local
from src.core.user_config import widget_url
from src.services.dessin import partager_apparence
from src.styles import (
    CHART_COLORS,
    MODE_COLORS,
    PALETTE,
    RANK_COLORS,
    TRANSPARENT,
    TREEMAP_COLORS,
    VIGUEUR_COLORS,
    habillage,
    variante,
)

# Re-export pour que les vues puissent importer depuis un seul endroit.
__all__ = [
    "PALETTE",
    "RANK_COLORS",
    "VIGUEUR_COLORS",
    "MODE_COLORS",
    "TREEMAP_COLORS",
    "CHART_COLORS",
    "TRANSPARENT",
    "inject_theme",
    "actualiser_semaine",
    "render_barre",
    "render_widget",
]


# ── Widget externe facultatif ─────────────────────────────────────────────────
def _widget_html(url: str) -> str:
    return (
        f'<iframe title="widget" src="{html.escape(url, quote=True)}" width="100%" height="190" '
        'frameborder="0" allowtransparency="true" allow="encrypted-media; clipboard-write">'
        "</iframe>"
    )


# Les graphiques sont colorés côté serveur : changer de variante ou d'habillage relance la page.
# Le menu « Réglages » appartient à Streamlit : on y ajoute le choix de l'habillage à chaque ouverture.
_REGLAGES = """
const NOMS = { manuscrit: "Manuscrit", ops: "Ops" }
export default function ({ data, setTriggerValue, parentElement }) {
  parentElement.fin?.() // rappelée à chaque relance : les observateurs précédents gardaient l'ancien choix
  const app = document.querySelector(".stApp"), lire = () => getComputedStyle(app).colorScheme
  // Menus et dialogues sont hors de .stApp : la page entière prend la variante, pour light-dark()
  const propager = () => { document.documentElement.style.colorScheme = avant }
  let avant = lire(); propager()
  const o = new MutationObserver(() => { const v = lire(); if (v !== avant) { avant = v; propager(); setTriggerValue("variante", v) } })
  o.observe(app, { attributes: true }); o.observe(document.head, { childList: true, subtree: true })

  const cocher = (groupe, choix) => { for (const b of groupe.children) b.setAttribute("aria-checked", String(b.dataset.habillage === choix)) }
  const completer = () => {
    const liste = document.querySelector("[data-testid='stMainMenuList']")
    if (!liste || liste.querySelector(".choix-habillage")) return
    const groupe = document.createElement("div")
    groupe.className = "choix-habillage"; groupe.setAttribute("role", "group"); groupe.setAttribute("aria-label", "Habillage")
    for (const [cle, nom] of Object.entries(NOMS)) {
      const b = document.createElement("button")
      b.type = "button"; b.textContent = nom; b.dataset.habillage = cle; b.setAttribute("role", "menuitemradio")
      b.onclick = () => {
        if (b.getAttribute("aria-checked") === "true") return
        cocher(groupe, cle)
        const changer = () => {
          document.cookie = `habillage=${cle}; path=/; max-age=31536000; SameSite=Lax`
          setTriggerValue("habillage", cle)
          if (document.querySelector("[data-testid='stMainMenuPopover']")) document.querySelector("[data-testid='stMainMenuButton']").click()
        }
        const pret = () => document.querySelector(".vitruve")?.dataset.habillage === cle && app.dataset.testScriptState !== "running"
        voyager(cle, avant.includes("dark"), changer, pret)
      }
      groupe.append(b)
    }
    cocher(groupe, data.habillage); liste.append(groupe)
  }
  const menu = new MutationObserver(completer)
  menu.observe(document.body, { childList: true, subtree: true }); completer()
  return (parentElement.fin = () => { o.disconnect(); menu.disconnect() })
}
"""


def _changer_habillage() -> None:
    if choix := st.session_state["variante"].get("habillage"):
        st.session_state["habillage"] = choix


# ── Injection CSS / Police ────────────────────────────────────────────────────


def inject_theme() -> None:
    """Injecte static/custom.css (« Manuscrit »), puis ops.css si l'habillage « Ops » est choisi."""
    statique = Path(__file__).parent / "static"
    css = (statique / "custom.css").read_text(encoding="utf-8")
    if habillage() == "ops":
        css += (statique / "ops.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{theme.variables_css()}{css}</style>", unsafe_allow_html=True)
    apparence = (habillage(), variante())
    if st.session_state.get("apparence") != apparence:  # ouverture ou changement
        st.session_state["apparence"] = apparence
        partager_apparence(*apparence)
    voyage = (statique / "temps.js").read_text(encoding="utf-8")
    reglages = st.components.v2.component("reglages", js=voyage + _REGLAGES)
    with st.container(key="suivi_variante"):
        reglages(
            key="variante",
            data={"habillage": habillage()},
            on_variante_change=lambda: None,
            on_habillage_change=_changer_habillage,
        )


# ── Semaine tenue à jour ──────────────────────────────────────────────────────


@st.cache_data(ttl=300, show_spinner=False)
def _actualiser(base: str, jour: str) -> None:
    from src.services.semaines import actualiser

    actualiser()


def actualiser_semaine() -> None:
    """Recalcule la semaine, au plus une fois toutes les 5 minutes pour toute l'application."""
    from src.database import connection

    try:
        _actualiser(str(connection.DB_PATH), today_local().isoformat())
    except sqlite3.OperationalError as exc:  # base occupée : la page s'affiche, on réessaiera
        logging.getLogger(__name__).warning("Semaine non actualisée : %s", exc)


# ── Barre du haut ─────────────────────────────────────────────────────────────


def render_barre(pages: dict) -> None:
    """« DynaStasie » ramène à l'accueil. « Focus » est posé par le dessin, « Réglages » par Streamlit."""
    with st.container(key="barre", horizontal=True):
        st.page_link(pages["HUB"], label="DynaStasie")


def render_widget() -> None:
    if widget_url():
        st.markdown(_widget_html(widget_url()), unsafe_allow_html=True)
