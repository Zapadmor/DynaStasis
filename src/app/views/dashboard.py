from __future__ import annotations

import datetime
from html import escape

import streamlit as st

from src.app import theme as _theme
from src.app.components import PALETTE, actualiser_semaine, render_widget
from src.app.views import second_brain as vue_second_brain
from src.app.vitruve import render_vitruve
from src.core import user_config
from src.core.dates import date_longue
from src.core.tz import today_local
from src.database.connection import db_session
from src.services import coach, dessin, second_brain


def _palier(ok: bool, label: str, current, target: float, unit: str = "") -> tuple[bool, str]:
    val = current or 0
    if ok:
        return True, f"{label} {val:.0f}{unit}"
    return False, f"{label} {val:.0f}/{target:.0f}{unit} (reste {target - val:.0f}{unit})"


def _bilan(titre: str, parts: list[tuple[bool, str]]) -> None:
    """Critères atteints et manqués, en toutes lettres."""
    lignes = [titre]
    for mot, voulu in (("Atteint", True), ("Reste à faire", False)):
        textes = [t for ok, t in parts if bool(ok) is voulu]
        if textes:
            lignes.append(f"**{mot}** : " + " · ".join(textes))
    st.caption("  \n".join(lignes))


# ── Analyse hebdomadaire ──────────────────────────────────────────────────────

_DAY_FR = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]


_METRIC_DEFS: dict[str, tuple[str, str]] = {
    "HRV (ms)": ("hrv", "vigueur"),
    "Sommeil (min)": ("sleep_min", "vigueur"),
    "CTL": ("ctl", "vigueur"),
    "Entraînement (min)": ("moving_time_min", "vigueur"),
    "Pas": ("steps", "vigueur"),
    "Focus (min)": ("focus_min", "focus"),
    "Écran distraction (min)": ("screen_min", "screen"),
}
_DEFAULT_METRICS = [
    "HRV (ms)",
    "Entraînement (min)",
    "Focus (min)",
    "CTL",
    "Écran distraction (min)",
]
# (teinte, tirets) : le style du trait double la couleur
_TRAITS = [
    ("encre", "solid"),
    ("sanguine", "solid"),
    ("lapis", "solid"),
    ("vert_de_gris", "dash"),
    ("ocre", "dot"),
    ("gris", "dashdot"),
    ("encre", "longdash"),
]


def _render_weekly_analysis() -> None:
    with db_session() as conn:
        weeks = conn.execute("""
            SELECT sa.id, sa.week_label, sa.week_start
            FROM semaines_audit sa
            ORDER BY sa.week_start DESC LIMIT 52
        """).fetchall()

    if not weeks:
        st.caption("Aucune semaine disponible.")
        return

    week_map = {w["id"]: dict(w) for w in weeks}
    selected_id = st.selectbox(
        "Semaine",
        options=[w["id"] for w in weeks],
        format_func=lambda x: week_map[x]["week_label"],
        key="analyse_week_sel",
    )

    week_start_str = week_map[selected_id]["week_start"]
    week_start = datetime.date.fromisoformat(week_start_str)
    week_end_str = (week_start + datetime.timedelta(days=7)).isoformat()
    day_isos = [(week_start + datetime.timedelta(days=i)).isoformat() for i in range(7)]
    is_current_week = week_start <= today_local() < week_start + datetime.timedelta(days=7)

    zone_courbe = st.container()
    with st.expander("Choisir les courbes"):
        selected_metrics = st.multiselect(
            "Métriques",
            options=list(_METRIC_DEFS.keys()),
            default=_DEFAULT_METRICS,
            key="analyse_metrics_sel",
            label_visibility="collapsed",
        )

    with db_session() as conn:
        habit_rows = conn.execute(
            "SELECT date_log, lecture_10min, jeune_intermittent FROM habitude_logs WHERE semaine_id = ?",
            (selected_id,),
        ).fetchall()
        vig_rows = conn.execute(
            "SELECT date_entry, hrv, sleep_min, ctl,"
            " CASE WHEN moving_time_min IS NULL AND workout_min IS NULL THEN NULL"
            " ELSE COALESCE(moving_time_min, 0) + COALESCE(workout_min, 0) END AS moving_time_min,"
            " steps FROM vigueur_entries"
            " WHERE date_entry >= ? AND date_entry < ?",
            (week_start_str, week_end_str),
        ).fetchall()
        foc_rows = conn.execute(
            "SELECT date_session, SUM(duree_min) AS focus_min FROM focus_sessions"
            " WHERE date_session >= ? AND date_session < ? GROUP BY date_session",
            (week_start_str, week_end_str),
        ).fetchall()
        screen_rows = conn.execute(
            "SELECT substr(session_start, 1, 10) AS date,"
            " SUM(duration_seconds) / 60.0 AS screen_min"
            " FROM screen_sessions"
            " WHERE substr(session_start, 1, 10) >= ? AND substr(session_start, 1, 10) < ?"
            " AND package IN (SELECT package FROM apps_distrayantes)"
            " GROUP BY substr(session_start, 1, 10)",
            (week_start_str, week_end_str),
        ).fetchall()
        score_row = conn.execute(
            "SELECT * FROM v_score_semaine WHERE id = ?", (selected_id,)
        ).fetchone()
        today_prog_row = conn.execute(
            "SELECT * FROM v_progression_quotidienne WHERE date_log = ?",
            (today_local().isoformat(),),
        ).fetchone()

    by_date: dict[str, dict] = {d: {} for d in day_isos}
    for r in habit_rows:
        by_date.setdefault(r["date_log"], {}).update(dict(r))
    for r in vig_rows:
        by_date.setdefault(r["date_entry"], {}).update(dict(r))
    for r in foc_rows:
        by_date.setdefault(r["date_session"], {}).update({"focus_min": r["focus_min"]})
    for r in screen_rows:
        by_date.setdefault(r["date"], {}).update({"screen_min": r["screen_min"]})

    try:
        import plotly.graph_objects as go

        fig = go.Figure()
        for idx, metric_label in enumerate(selected_metrics):
            col_key, _ = _METRIC_DEFS[metric_label]
            teinte, tirets = _TRAITS[idx % len(_TRAITS)]
            y_vals = [by_date.get(d, {}).get(col_key) for d in day_isos]
            fig.add_trace(
                go.Scatter(
                    name=metric_label,
                    x=_DAY_FR,
                    y=y_vals,
                    mode="lines+markers",
                    line=dict(color=PALETTE[teinte], width=2, dash=tirets),
                    marker=dict(size=5),
                    connectgaps=True,
                )
            )
        fig.update_layout(
            **{**_theme.plotly_layout(), "margin": dict(l=20, r=20, t=50, b=10)},
            font_size=15,
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=1.02,
                xanchor="right",
                x=1,
                font=dict(size=15),
            ),
            height=340,
            xaxis=_theme.axis_style(show_grid=False),
            yaxis=_theme.axis_style(show_grid=True),
        )
        zone_courbe.plotly_chart(fig, use_container_width=True)
    except ImportError:
        st.caption("Plotly requis.")

    # ── Paliers du jour, vers le rang S (semaine courante uniquement) ─────────
    # Modèle v2 (2026-08-31) : lu directement depuis v_progression_quotidienne au lieu de
    # dupliquer la logique en Python, comme sur l'accueil.
    if is_current_week:
        if today_prog_row:
            tp = dict(today_prog_row)
            mode_cfg = user_config.modes().get(tp["mode_actif"] or "")
            focus_target = (
                mode_cfg.focus_jour_min
                if mode_cfg
                else user_config.load()["seuils"]["jour"]["focus_defaut_min"]
            )
            seuils_j = user_config.load()["seuils"]["jour"]
            day_parts = [
                _palier(
                    bool(tp["ok_sport"]),
                    "Sport",
                    tp["moving_time_min"],
                    seuils_j["sport_min"],
                    "min",
                ),
                _palier(
                    bool(tp["ok_sommeil"]),
                    "Sommeil",
                    tp["sleep_min"],
                    seuils_j["sommeil_min"],
                    "min",
                ),
                _palier(bool(tp["ok_pas"]), "Pas", tp["steps"], seuils_j["pas"]),
                _palier(bool(tp["ok_focus"]), "Focus", tp["focus_min"], focus_target, "min"),
                _palier(
                    bool(tp["ok_focus_strat"]),
                    "Focus strat.",
                    tp["focus_strat_min"],
                    seuils_j["focus_strat_min"],
                    "min",
                ),
            ]
            screen_val = tp["screen_min"] or 0
            if tp["ok_ecran"]:
                day_parts.append((True, f"Écran {screen_val:.0f}min"))
            else:
                day_parts.append(
                    (False, f"Écran {screen_val:.0f}min (seuil 30min ou baisse vs J-7)")
                )

            _bilan(f"Aujourd'hui : rang {tp['rank']}, {tp['score_6']}/6", day_parts)
        else:
            st.caption("Aujourd'hui — aucune donnée loguée.")

    # ── Paliers de la semaine, vers 100/100 (modèle v2, cf. §8 PLAN_AUDIT_HEBDO_V2.md) ──
    if score_row:
        sr = dict(score_row)

        seuils_w = user_config.load()["seuils"]["semaine"]
        week_parts = [
            _palier(
                bool(sr["ok_entrainement"]),
                "Entraîn.",
                sr["entrainement_min"],
                seuils_w["entrainement_min"],
                "min",
            ),
            _palier(bool(sr["ok_seances"]), "Séances", sr["seances"], seuils_w["seances"]),
            _palier(bool(sr["ok_pas"]), "Pas", sr["pas_total"], seuils_w["pas"]),
            _palier(
                bool(sr["ok_sommeil"]),
                "Sommeil moy./nuit",
                sr["sleep_moy"],
                seuils_w["sommeil_min"],
                "min",
            ),
        ]

        if sr["ok_charge_fraicheur"]:
            tsb_txt = f" TSB {sr['tsb']:+.1f}" if sr["tsb"] is not None else ""
            week_parts.append((True, f"Charge/Fraîch.{tsb_txt}"))
        else:
            deload_txt = " (décharge)" if sr["is_deload_week"] else ""
            tsb_txt = f"{sr['tsb']:+.1f}" if sr["tsb"] is not None else "—"
            week_parts.append((False, f"Charge/Fraîch. TSB {tsb_txt}{deload_txt}"))

        screen = sr["screen_distraction_min"] or 0
        screen_prev = sr["screen_distraction_min_prev"]
        if sr["ok_ecran"]:
            week_parts.append((True, f"Écran dist. {screen:.0f}min"))
        else:
            cible = (
                f"seuil {seuils_w['ecran_max_min']:.0f}min ou < {screen_prev:.0f}min S préc."
                if screen_prev is not None
                else f"seuil {seuils_w['ecran_max_min']:.0f}min"
            )
            week_parts.append((False, f"Écran dist. {screen:.0f}min ({cible})"))

        mode_cfg = user_config.modes().get(sr["mode_actif"] or "")
        focus_target = (
            mode_cfg.focus_semaine_min
            if mode_cfg
            else user_config.load()["seuils"]["semaine"]["focus_defaut_min"] + 1
        )
        week_parts.append(
            _palier(bool(sr["ok_deep_focus"]), "Focus", sr["deep_focus_min"], focus_target, "min")
        )
        week_parts.append(
            _palier(
                bool(sr["ok_projets_fond"]),
                "Projets fond",
                sr["focus_projets_fond_min"],
                seuils_w["projets_fond_min"],
                "min",
            )
        )

        if user_config.engagement_actif():
            libelle = user_config.engagement_libelle()
            if sr["ok_engagement"]:
                week_parts.append((True, libelle))
            else:
                detail = (
                    f"{libelle} {sr['focus_engagement_min']:.0f}min, "
                    f"{sr['jours_engagement_semaine']:.0f}j "
                    f"(besoin ≥{seuils_w['engagement_min']:.0f}min "
                    f"ou ≥{seuils_w['engagement_jours']:.0f}j)"
                )
                week_parts.append((False, detail))

        if sr["ok_cloture"]:
            week_parts.append((True, "Clôture"))
        else:
            week_parts.append((False, f"Clôture ({sr['social'] or 'non renseigné'})"))

        _bilan(f"Score de la semaine : {sr['score_semaine']:.0f}/100", week_parts)


# ── Historique ────────────────────────────────────────────────────────────────


def _render_history() -> None:
    with db_session() as conn:
        rows = conn.execute("""
            SELECT week_start, week_label, mode_actif, is_frozen, score_semaine
            FROM semaines_audit
            ORDER BY week_start DESC LIMIT 13
        """).fetchall()
        freezes = conn.execute("SELECT date_debut, date_fin, raison FROM system_freezes").fetchall()
    if not rows:
        return
    try:
        import pandas as pd

        records = [dict(r) for r in rows]
        for r in records:
            week_start = r.pop("week_start")
            # Colonne texte homogène : mélanger nombres et « freeze » casse la conversion Arrow
            score = r["score_semaine"]
            r["score_semaine"] = None if score is None else f"{score:g}"
            if r.pop("is_frozen"):
                week_end = (
                    datetime.date.fromisoformat(week_start) + datetime.timedelta(days=6)
                ).isoformat()
                raison = next(
                    (
                        f["raison"]
                        for f in freezes
                        if week_start <= f["date_fin"] and week_end >= f["date_debut"]
                    ),
                    None,
                )
                r["mode_actif"] = f"Pause ({raison[:40]})" if raison else "Pause"
                r["score_semaine"] = "freeze"

        df = pd.DataFrame(records).rename(
            columns={
                "week_label": "Semaine",
                "mode_actif": "Mode",
                "score_semaine": "Score",
            }
        )
        st.dataframe(df, use_container_width=True, hide_index=True)
    except Exception:
        for r in rows:
            score = "freeze" if r["is_frozen"] else r["score_semaine"]
            st.text(f"{r['week_label']} | {r['mode_actif']} | S:{score}")


# ── Feuillet de l'accueil ─────────────────────────────────────────────────────


def _forme(tsb: float) -> str:
    """Mêmes zones que la courbe de Vigueur."""
    for seuil, texte in ((20, "très reposée"), (5, "fraîche"), (-10, "neutre"), (-30, "optimale")):
        if tsb >= seuil:
            return texte
    return "à risque, charge élevée"


def _lignes_du_jour() -> list[tuple[str, bool]]:
    """(texte, alerte) : rang, forme, première tâche de second-brain, synchro en échec."""
    aujourd_hui = today_local().isoformat()
    with db_session() as conn:
        jour = conn.execute(
            "SELECT rank, score_6 FROM v_progression_quotidienne WHERE date_log = ?", (aujourd_hui,)
        ).fetchone()
        charge = conn.execute(
            "SELECT tsb FROM vigueur_entries WHERE tsb IS NOT NULL AND date_entry <= ?"
            " ORDER BY date_entry DESC LIMIT 1",
            (aujourd_hui,),
        ).fetchone()
        echecs = conn.execute(
            "SELECT source FROM sync_checkpoints WHERE statut IN ('erreur', 'delai') ORDER BY source"
        ).fetchall()
    lignes = []
    if jour:
        lignes.append((f"Rang {jour['rank']}, {jour['score_6']} sur 6", False))
    if charge and user_config.pilier_actif("VIGUEUR"):
        lignes.append((f"Forme {_forme(charge['tsb'])}", False))
    export = second_brain.lire()
    tache = next((t for t in export.taches if t["kind"] != "deadline"), None) if export else None
    if tache:
        lignes.append((tache["title"], False))
    if echecs:
        lignes.append((f"Synchro en échec : {', '.join(e['source'] for e in echecs)}", True))
    return lignes


def _a_valider() -> None:
    """Ce qui attend une validation du coach, en tête du feuillet ; disparaît quand tout est traité.

    Chaque ligne ouvre Vigueur → Coach, où l'on relit avant de valider."""
    if not user_config.pilier_actif("VIGUEUR"):
        return
    try:
        attente = coach.validations_en_attente()
    except Exception:  # le feuillet doit s'afficher même si le coach est cassé
        return
    if not attente:
        return
    with st.container(key="a_valider"):
        st.markdown(
            f"<p class='a-valider-titre'>À valider ({len(attente)})</p>", unsafe_allow_html=True
        )
        for i, v in enumerate(attente):
            if st.button(v["texte"], key=f"a_valider_{i}", type="tertiary"):
                pages = st.session_state.get("pages", {})
                st.session_state["vigueur_onglet"] = "Coach"
                if "VIGUEUR" in pages:
                    st.switch_page(pages["VIGUEUR"])


# ── Rendu ─────────────────────────────────────────────────────────────────────


@st.fragment(run_every=60)
def _accueil() -> None:
    """Feuillet et dessin, relus chaque minute tant que la page reste ouverte."""
    actualiser_semaine()
    lundi = today_local() - datetime.timedelta(days=today_local().weekday())
    scores = dessin.scores(lundi.isoformat())

    col_feuillet, col_dessin = st.columns([1, 2.8], gap="small", vertical_alignment="center")
    with col_dessin:
        render_vitruve(scores)
    with col_feuillet, st.container(key="feuillet_jour"):
        st.markdown(f"#### {date_longue(today_local())}")
        _a_valider()
        corps = "".join(
            f"<li{' class=alerte' if alerte else ''}>{escape(texte)}</li>"
            for texte, alerte in _lignes_du_jour()
        )
        st.markdown(f"<ul class='jour'>{corps}</ul>", unsafe_allow_html=True)
        if st.button("Ouvrir le journal", key="ouvrir_journal", type="primary"):
            st.switch_page(st.session_state["pages"]["JOURNAL"])


def render(_cw: dict | None) -> None:
    _accueil()


def render_journal() -> None:
    st.header("Journal")
    tab_analyse, tab_histo, tab_sb = st.tabs(["Semaine", "Historique", "Second brain"])
    with tab_analyse:
        _render_weekly_analysis()
    with tab_histo:
        _render_history()
    with tab_sb:
        vue_second_brain.render()
    render_widget()
