"""Onglet « Second brain » : agenda et tâches, en lecture. La gestion se fait dans `sb`."""

from __future__ import annotations

import datetime
from html import escape

import streamlit as st

from src.core.dates import date_longue
from src.core.tz import today_local
from src.services import second_brain


def echeance(due: datetime.date | None, aujourd_hui: datetime.date) -> str:
    if due is None:
        return ""
    ecart = (due - aujourd_hui).days
    if ecart < 0:
        return f"en retard de {-ecart} j"
    return {0: "aujourd'hui", 1: "demain"}.get(ecart, f"{due:%d/%m}")


def _lignes(lignes: list[tuple[str, str, str]]) -> None:
    """Liste à deux colonnes : repère (heure ou échéance), puis texte et précision."""
    corps = "".join(
        f"<li><span>{escape(repere)}</span><span>{escape(texte)}"
        + (f"<small>{escape(note)}</small>" if note else "")
        + "</span></li>"
        for repere, texte, note in lignes
    )
    st.markdown(f"<ul class='registre'>{corps}</ul>", unsafe_allow_html=True)


def render() -> None:
    export = second_brain.lire()
    if export is None:
        st.info(
            "Second brain n'est pas encore relié : lancez `python3 scripts/exporter_second_brain.py` "
            "sur la machine où tourne `sb`."
        )
        return
    aujourd_hui = today_local()
    if export.perime:
        st.warning(f"Export arrêté depuis le {export.exporte_le:%d/%m à %H:%M}.")

    col_agenda, col_taches = st.columns(2, gap="large")
    with col_agenda:
        st.markdown("#### Agenda")
        jours = [j for j in export.agenda if j["entrees"]]
        if not jours:
            st.caption("Rien de prévu sur sept jours.")
        for j in jours:
            st.markdown("Aujourd'hui" if j["jour"] == aujourd_hui else date_longue(j["jour"]))
            _lignes(
                [
                    (e["debut"] or "Journée", e["titre"], "fait" if e["fait"] else "")
                    for e in j["entrees"]
                ]
            )
    with col_taches:
        for titre, voulu in (("Tâches", False), ("Échéances", True)):
            taches = [t for t in export.taches if (t["kind"] == "deadline") is voulu]
            if voulu:
                taches.sort(key=lambda t: t["due"] or datetime.date.max)
            if not taches and voulu:
                continue
            st.markdown(f"#### {titre}")
            if not taches:
                st.caption("Aucune tâche ouverte.")
                continue
            lignes = [
                (echeance(t["due"], aujourd_hui), t["title"], t["project"] or "") for t in taches
            ]
            _lignes(lignes[:10])
            if lignes[10:]:
                with st.expander(f"{len(lignes) - 10} de plus"):
                    _lignes(lignes[10:])
    st.caption(f"Relevé à {export.exporte_le:%H:%M}.")
