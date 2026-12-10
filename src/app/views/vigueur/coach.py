"""Onglet « Coach » : forme, charge par axe, plan proposé à relire, application, saisies.

Génération et écriture dans l'agenda tournent sur l'hôte (CLI `claude` et `sb`) : les boutons déposent
une demande dans data/ (scripts/handle_coach_request.sh). Saisies et refus : directement en base."""

from __future__ import annotations

import datetime
import json
import subprocess
import time
import uuid
from html import escape
from pathlib import Path

import streamlit as st

from src.core.coach import macro
from src.core.tz import today_local
from src.database.connection import db_session
from src.services import coach

_ROOT = Path(__file__).resolve().parents[4]
REQUETE = _ROOT / "data" / "coach_request.json"
RESULTAT = _ROOT / "data" / "coach_result.json"
PRISE_EN_CHARGE_S = 30
_ACTIONS = {"plan": "Générer un plan", "decharge": "Proposer une décharge"}
_STATUTS = {"faite": "Faite", "arretee": "Arrêtée", "ratee": "Ratée"}


# ── Relais hôte ───────────────────────────────────────────────────────────────


def demander(action: str, plan_id: int | None = None) -> None:
    """Dépose une demande pour l'hôte ; hors conteneur, lance directement le script de l'hôte."""
    REQUETE.parent.mkdir(parents=True, exist_ok=True)
    tmp = REQUETE.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {"nonce": uuid.uuid4().hex, "action": action, "plan_id": plan_id, "le": time.time()}
        )
    )
    tmp.replace(REQUETE)
    if not Path("/.dockerenv").exists():
        subprocess.Popen(  # noqa: S603
            ["bash", str(_ROOT / "scripts" / "handle_coach_request.sh")],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def _etat_relais() -> None:
    if REQUETE.exists():
        try:
            age = time.time() - json.loads(REQUETE.read_text()).get("le", time.time())
        except (OSError, ValueError):
            age = 0
        if age > PRISE_EN_CHARGE_S:
            st.warning(
                "Demande non prise en charge : vérifiez que le service hôte est installé"
                " (sudo bash scripts/systemd/install.sh) et actif"
                " (systemctl status dynastasie-coach.path)."
            )
        else:
            st.caption("Demande transmise à l'hôte…")
        return
    try:
        r = json.loads(RESULTAT.read_text())
    except (OSError, ValueError):
        return
    if r.get("en_cours"):
        st.caption(f"En cours sur l'hôte depuis {r.get('debut', '?')} : {r.get('action')}.")
    else:
        (st.caption if r.get("ok") else st.error)(
            f"Dernière demande ({r.get('action')}, {r.get('fin', '?')}) : {r.get('message', '')}"
        )


# ── Affichage ─────────────────────────────────────────────────────────────────


def _forme(regles: dict) -> None:
    today = today_local()
    with db_session() as conn:
        f = coach.etat_forme(conn, regles, today)
        m = coach.mesures(conn, regles, today)
    phase = macro.phase(regles, today)
    st.markdown(
        f"**Forme : {f['niveau']}**"
        + (f" ({escape(', '.join(f['raisons']))})" if f["raisons"] else "")
        + f" · phase {phase['phase'].replace('_', ' ')}, {phase['semaine']}"
        + (
            f" · readiness locale {f['readiness_locale']} (indicative)"
            if f["readiness_locale"]
            else ""
        )
    )
    if f["inconnues"]:
        st.caption("Inconnu : " + ", ".join(f["inconnues"]) + ".")
    e, fo = m.charge["endurance"], m.charge["force"]
    st.markdown(
        f"Endurance : {e['aigue_7j']} sur 7 j, {e['chronique_hebdo']} par semaine en moyenne"
        f" (ACWR {e['acwr']}) · Force : {fo['aigue_7j']} UA sur 7 j, {fo['chronique_hebdo']}"
        f" en moyenne (ACWR {fo['acwr']}). Unités différentes, jamais additionnées."
    )
    if m.charge["part_charge_estimee"]:
        st.caption(
            f"{m.charge['part_charge_estimee']:.0%} de la charge d'endurance des 28 derniers jours"
            " est estimée par l'allure (FC incomplète)."
        )


def _plan_propose() -> None:
    with db_session() as conn:
        attente = coach.validations_en_attente(conn)
        props = {
            v["id"]: dict(
                conn.execute("SELECT * FROM coach_plans WHERE id = ?", (v["id"],)).fetchone()
            )
            for v in attente
            if v["type"] in ("repli", "plan", "decharge", "echec") and v["id"]
        }
    if not attente:
        st.caption("Rien à valider.")
    for v in attente:
        st.markdown(f"- {escape(v['texte'])}")
    for pid, p in props.items():
        contenu = json.loads(p["contenu_json"] or "{}")
        if p["statut"] == "echec":
            with st.expander(f"Échec du {p['cree_le'][:16]}"):
                st.write(p["message"])
                if st.button("Classer", key=f"coach_classer_{pid}"):
                    coach.ecarter(pid)
                    st.rerun()
            continue
        if p["type"] == "repli":
            s = contenu["seance"]
            st.markdown(
                f"**Repli du jour** pour « {escape(s['titre'])} » : {escape(s.get('fallback', ''))}"
            )
        else:
            st.markdown(
                f"**{'Décharge' if p['type'] == 'decharge' else 'Plan'} du"
                f" {datetime.date.fromisoformat(p['debut']):%d/%m} au"
                f" {datetime.date.fromisoformat(p['fin']):%d/%m}**"
                f" ({p['corrections']} correction(s) demandée(s) au modèle)"
            )
            if contenu.get("justification"):
                st.caption(contenu["justification"])
            for a in contenu.get("alertes", []) + contenu.get("alertes_validateur", []):
                st.markdown(f"- {escape(a)}")
            lignes = [
                {
                    "Jour": f"{datetime.date.fromisoformat(s['date']):%a %d/%m}",
                    "Heure": f"{s['debut']}-{s['fin']}",
                    "Sport": s["sport"],
                    "Rôle": s["role"],
                    "Séance": s["titre"],
                    "Charge": round((contenu.get("charges", {}).get(s["id"]) or [None, 0])[1]),
                    "Détail": s["description"],
                }
                for s in contenu.get("seances", [])
                if s["sport"] != "repos"
            ]
            st.dataframe(lignes, hide_index=True, width="stretch")
            if contenu.get("bilan"):
                st.dataframe(contenu["bilan"], hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        if c1.button("Appliquer dans l'agenda", key=f"coach_appliquer_{pid}", type="primary"):
            demander("appliquer", pid)
            st.rerun()
        if c2.button("Écarter", key=f"coach_ecarter_{pid}"):
            coach.ecarter(pid)
            st.rerun()


def _saisies(regles: dict) -> None:
    today = today_local()
    with db_session() as conn:
        actuelle = coach.douleur(conn, today)
        passees = [
            dict(r)
            for r in conn.execute(
                "SELECT id, date_jour, debut, titre, rpe_prevu FROM coach_seances"
                " WHERE statut = 'prevue' AND date_jour < ? AND date_jour >= ? ORDER BY date_jour, debut",
                (today.isoformat(), (today - datetime.timedelta(days=14)).isoformat()),
            )
        ]
        t = coach.tests(conn, regles, today)
    st.markdown("**Douleur lombaire du jour**")
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    valeur = c1.slider("Douleur (0-10)", 0, 10, actuelle or 0, key="coach_douleur")
    if c2.button("Enregistrer", key="coach_douleur_ok"):
        coach.saisir_douleur(today, valeur)
        st.rerun()

    if passees:
        st.markdown("**Ressenti des séances passées**")
    for s in passees:
        c1, c2, c3, c4 = st.columns([3, 2, 1, 1], vertical_alignment="bottom")
        c1.markdown(
            f"{datetime.date.fromisoformat(s['date_jour']):%a %d/%m} {s['debut']} · {escape(s['titre'])}"
        )
        statut = c2.selectbox(
            "Statut", list(_STATUTS), format_func=_STATUTS.get, key=f"coach_st_{s['id']}"
        )
        rpe = c3.number_input("RPE", 1, 10, int(s["rpe_prevu"] or 5), key=f"coach_rpe_{s['id']}")
        if c4.button("Valider", key=f"coach_ok_{s['id']}"):
            coach.saisir_ressenti(s["id"], statut, rpe)
            st.rerun()

    with st.expander("Tests"):
        if t:
            st.dataframe(
                [
                    {
                        "Test": k,
                        "Valeur": v["valeur"],
                        "Date": v["date"],
                        "Périmé": "oui" if v["perime"] else "",
                    }
                    for k, v in t.items()
                ],
                hide_index=True,
            )
        noms = regles["tests"].get("noms") or ["vma_kmh"]
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1], vertical_alignment="bottom")
        nom = c1.selectbox("Test", noms, key="coach_test_nom")
        jour = c2.date_input("Date", today, key="coach_test_date")
        val = c3.number_input("Valeur (0 : prévu)", 0.0, 10000.0, 0.0, key="coach_test_val")
        if c4.button("Ajouter", key="coach_test_ok"):
            if val > 0:
                coach.saisir_test(nom, jour, val)
            else:  # test posé à la main : le coach ne le reprogramme pas
                coach.prevoir_test(nom, jour)
            st.rerun()


def render_coach() -> None:
    regles = coach.regles()
    if regles is None:
        st.caption(
            "Coach non configuré : copiez config/coach.yaml.example en config/coach.yaml (voir docs/coach.md)."
        )
        return
    _forme(regles)
    st.markdown("#### À valider")
    _plan_propose()
    c1, c2, _ = st.columns([1, 1, 2])
    for col, (action, libelle) in zip((c1, c2), _ACTIONS.items(), strict=True):
        if col.button(libelle, key=f"coach_{action}"):
            demander(action)
            st.rerun()
    _etat_relais()
    st.markdown("#### Saisies")
    _saisies(regles)
