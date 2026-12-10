from __future__ import annotations

import sys
from pathlib import Path

from src.core.tz import today_local

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st

from src import pillars
from src.app import components
from src.app.views import dashboard
from src.app.vitruve import render_boussole
from src.database.connection import db_session, init_db
from src.styles import habillage

icone = "favicon-ops.png" if habillage() == "ops" else "favicon.png"
st.set_page_config(
    page_title="DynaStasie",
    page_icon=str(Path(__file__).parent / "static" / "oeuvres" / icone),
    layout="wide",
)

components.inject_theme()
init_db()
components.actualiser_semaine()

today = today_local().isoformat()

with db_session() as conn:
    current_week = conn.execute(
        """SELECT * FROM semaines_audit
           WHERE week_start <= ? AND date(week_start, '+6 days') >= ?""",
        (today, today),
    ).fetchone()

cw = dict(current_week) if current_week else None

pages = {
    pilier.key: st.Page(
        lambda p=pilier: p.render(cw),
        title=pilier.label,
        default=pilier.key == "HUB",
        url_path=pilier.url_path,
    )
    for pilier in pillars.actifs()
}
pages["JOURNAL"] = st.Page(lambda: dashboard.render_journal(), title="Journal", url_path="journal")
st.session_state["pages"] = pages  # liens du dessin
st.session_state["semaine"] = cw  # sujets et temps de focus

pg = st.navigation(list(pages.values()), position="hidden")
courante = next((cle for cle, page in pages.items() if page == pg), "HUB")

components.render_barre(pages)
if courante != "HUB":
    render_boussole(courante)

pg.run()
