"""Vérifie un plan contre les règles, les créneaux et les budgets. Le modèle propose, ce module décide.

`valider` rend deux listes : les violations (le plan est refusé) et les alertes (le plan passe, l'utilisateur
est prévenu). Un plancher de volume n'est bloquant que s'il est atteignable avec le matériel et les plafonds ;
sinon aucun plan ne pourrait être accepté.
"""

from __future__ import annotations

import datetime
import math
from collections import defaultdict

from src.core.coach import charge_prevue, intervals
from src.core.coach.creneaux import est_libre
from src.core.coach.macro import en_date
from src.core.coach.piscine import dans_ouverture
from src.core.coach.sports import ENDURANCE, FORCE, disponible

SANS_PLANCHER = ("affutage", "recuperation")
CRENEAU_UTILE = datetime.timedelta(minutes=30)
TOLERANCE = 1.05
NATATION_KM_H = 3.0  # sert seulement à juger si un plancher est atteignable


def _dt(s: dict, cle: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(f"{s['date']}T{s[cle]}")


def km_reference(charge: dict) -> float:
    """Volume de course de départ : dernière semaine ou moyenne sur 4, pour repartir après une décharge."""
    km = [s["course_km"] for s in charge["semaines"]]
    return max(km[0], sum(km) / len(km))


def budgets(charge: dict, semaines: list[dict], regles: dict) -> list[dict]:
    """Plafonds de chaque semaine de la fenêtre, transmis au modèle puis vérifiés."""
    c = regles["charge"]
    ref, out = km_reference(charge), []
    for s in semaines:
        f = min(c["facteurs_mesocycle"][s["semaine"]], c["acwr_max"])
        km_max = ref * (1 + c["progression_volume_course_max"]) + 1 if ref else None
        out.append(
            {
                "semaine": s["semaine"],
                "phase": s["phase"],
                "plafond_endurance": round(charge["endurance"]["chronique_hebdo"] * f),
                "plafond_force": round(charge["force"]["chronique_hebdo"] * f),
                "course_km_max": round(km_max, 1) if km_max else None,
            }
        )
    return out


def capacite(ctx: dict, regles: dict, w: int) -> int:
    """Séances possibles dans la semaine `w` : un jour avec un créneau libre d'au moins 30 min en offre une,
    deux si le biquotidien est permis cette semaine-là. Les jours d'objectif ne comptent pas."""
    debut = en_date(ctx["fenetre"]["debut"]) + datetime.timedelta(days=7 * w)
    i = regles["intensite"]
    par_jour = (
        min(2, i["max_seances_par_jour"])
        if ctx["budgets"][w]["semaine"] in i["biquotidien_autorise_semaines"]
        else 1
    )
    courses = {str(o["date"]) for o in regles["objectifs"] if o.get("date")}
    n = 0
    for k in range(7):
        jour = (debut + datetime.timedelta(days=k)).isoformat()
        libres = ctx["creneaux"].get(jour, {}).get("libres", [])
        longs = [
            a for a, b in libres
            if (datetime.datetime.fromisoformat(f"{jour}T{b}")
                - datetime.datetime.fromisoformat(f"{jour}T{a}")) >= CRENEAU_UTILE
        ]  # fmt: skip
        if longs and jour not in courses:
            n += min(par_jour, len(longs) if par_jour > 1 else 1)
    return n


def conflit_creneaux(ctx: dict, regles: dict, w: int) -> str | None:
    """Raison pour laquelle la sortie longue plafonnée et le minimum de force lourde ne tiennent pas
    ensemble dans la semaine `w`, faute de créneaux ; None s'ils tiennent. Ils deviennent alors des alertes."""
    part = regles["charge"]["sortie_longue_max_pct_km_semaine"]
    courses = math.ceil(1 / part - 1e-9)  # 30 % : il faut au moins 4 courses
    force = regles["planchers_volume"]["toutes_phases"]["force_lourde_seances_min"]
    dispo = capacite(ctx, regles, w)
    if dispo < courses + force:
        return (
            f"{dispo} séance(s) possible(s) dans les créneaux, il en faudrait {courses + force}"
            f" ({courses} courses pour la sortie longue à {part:.0%}, {force} de force lourde)"
        )
    return None


def planchers(ctx: dict, regles: dict, w: int) -> tuple[dict, str | None]:
    """(planchers de la semaine `w`, raison s'ils sont hors d'atteinte)."""
    b = ctx["budgets"][w]
    p = regles["planchers_volume"].get(f"phase_{b['phase']}")
    if not p or b["semaine"] == "S4":
        return {}, None
    materiel, t = regles["athlete"]["materiel"], ctx["taux"]
    for cle, sport in (("velo_h_min", "velo"), ("natation_km_min", "natation")):
        if p.get(cle) and not disponible(sport, materiel):
            return p, f"matériel absent pour : {sport}"
    conflit = conflit_creneaux(ctx, regles, w)
    if conflit:
        return p, conflit
    if b["course_km_max"] and p.get("course_km_min", 0) > b["course_km_max"]:
        return p, f"progression de course limitée à {b['course_km_max']} km"
    heures = (
        p.get("course_km_min", 0) * (ctx["charge"]["course_min_par_km"] or 6) / 60
        + p.get("velo_h_min", 0)
        + p.get("natation_km_min", 0) / NATATION_KM_H
    )
    if b["plafond_endurance"] and heures * t["facile_par_h"] > b["plafond_endurance"] * TOLERANCE:
        return p, (
            f"il faudrait une charge d'environ {heures * t['facile_par_h']:.0f},"
            f" plafond {b['plafond_endurance']}"
        )
    return p, None


def bilan(seances: list[dict], t: charge_prevue.Taux, debut: datetime.date) -> list[dict]:
    """Totaux calculés de chaque semaine du plan."""
    out = []
    for w in (0, 1):
        lundi = debut + datetime.timedelta(days=7 * w)
        sw = [s for s in seances if 0 <= (en_date(s["date"]) - lundi).days < 7]
        charges = defaultdict(float)
        for s in sw:
            axe, valeur = charge_prevue.charge(s, t)
            charges[axe] += valeur
        endu = [s for s in sw if s["sport"] in ENDURANCE]
        duree = sum(s["duree_min"] for s in endu)
        z12 = sum(min(s.get("duree_z1_z2_min") or 0, s["duree_min"]) for s in endu)

        def km(sport, sw=sw):
            return sum(s.get("distance_km") or 0 for s in sw if s["sport"] == sport)

        out.append(
            {
                "debut": lundi.isoformat(),
                "course_km": round(km("course"), 1),
                "velo_h": round(
                    sum(s["duree_min"] for s in sw if s["sport"] in ("velo", "brick")) / 60, 1
                ),
                "natation_km": round(km("natation"), 1),
                "charge_endurance": round(charges["endurance"]),
                "charge_force": round(charges["force"]),
                "pct_z1_z2": round(z12 / duree, 2) if duree else None,
                "seances_cles": sum(s["role"] == "cle" for s in sw),
                "force_lourde": sum(
                    s["sport"] == "force"
                    and bool(s.get("jambes_lourdes") or (s.get("cibles") or {}).get("pct_1rm"))
                    for s in sw
                ),
            }
        )
    return out


def grosse_seance(s: dict) -> bool:
    """Séance clé ou force lourde : à placer de préférence dans le pic de la journée."""
    return s["role"] == "cle" or (
        s["sport"] == "force"
        and bool(s.get("jambes_lourdes") or (s.get("cibles") or {}).get("pct_1rm"))
    )


def _hors_preference(s: dict, ctx: dict, regles: dict) -> str | None:
    """Alerte quand une grosse séance démarre hors de la plage préférée alors qu'un créneau du jour
    permettait d'y démarrer. Jamais bloquant : la préférence cède aux contraintes."""
    pref = (regles.get("preferences_horaires") or {}).get("grosses_seances")
    if not pref or not grosse_seance(s) or pref[0] <= s["debut"] <= pref[1]:
        return None
    duree = datetime.timedelta(minutes=s["duree_min"])
    for a, b in ctx["creneaux"].get(s["date"], {}).get("libres", []):
        depart = max(a, pref[0])
        fin = datetime.datetime.fromisoformat(f"{s['date']}T{depart}") + duree
        if depart <= pref[1] and f"{fin:%H:%M}" <= b:
            return (
                f"{s['id']} : séance lourde à {s['debut']}, alors qu'un départ à {depart}"
                f" était possible (préférence {pref[0]}-{pref[1]})."
            )
    return None


# Test reconnu à son titre ; seulement pour les séances `role: "test"`.
_MOTS_TEST = {"vma_kmh": ("vameval", "vma"), "fc_max": ("fc max",)}


def _tests(
    seances: list[dict], ctx: dict, regles: dict, debut: datetime.date, semaine
) -> list[str]:
    v = []
    tests, prevus = ctx.get("tests", {}), ctx.get("tests_prevus", {})
    for s in seances:
        if s["role"] != "test":
            continue
        titre = s["titre"].lower()
        for nom, mots in _MOTS_TEST.items():
            if not any(m in titre for m in mots):
                continue
            if nom in prevus:
                v.append(f"{s['id']} : {nom} déjà prévu le {prevus[nom]}, ne pas le refaire.")
            elif nom in tests and not tests[nom]["perime"]:
                v.append(f"{s['id']} : {nom} encore valable ({tests[nom]['date']}).")
    requis = regles.get("tests", {}).get("debut_mesocycle", [])
    if not requis or ctx.get("decharge"):
        return v
    for w, b in enumerate(ctx["budgets"]):
        if b["semaine"] != "S1":
            continue
        # un test fait ou prévu dans la semaine qui précède le cycle compte encore
        depuis = (debut + datetime.timedelta(days=7 * w - 7)).isoformat()
        manquants = [
            n
            for n in requis
            if not (n in tests and tests[n]["date"] >= depuis)
            and not (n in prevus and prevus[n] >= depuis)
        ]
        teste = any(s["role"] == "test" and s["sport"] in FORCE for s in seances if semaine(s) == w)
        if manquants and not teste:
            v.append(
                f"S1 du mésocycle sans test de force : {', '.join(manquants)} à mesurer cette"
                " semaine (séance role test)."
            )
    return v


def _structure(plan: dict, schema: dict) -> list[str]:
    """Champs obligatoires, valeurs d'énumération et dates : le reste du module s'appuie dessus."""
    item = schema["properties"]["seances"]["items"]
    if not isinstance(plan.get("seances"), list) or not plan["seances"]:
        return ["Plan sans séances."]
    v, vus = [], set()
    for i, s in enumerate(plan["seances"]):
        nom = s.get("id") or f"séance n°{i + 1}"
        manquants = [k for k in item["required"] if s.get(k) is None]
        if manquants:
            v.append(f"{nom} : champs manquants ({', '.join(manquants)}).")
            continue
        for k in ("sport", "role"):
            if s[k] not in item["properties"][k]["enum"]:
                v.append(f"{nom} : {k} « {s[k]} » inconnu.")
        try:
            if _dt(s, "fin") <= _dt(s, "debut") and s["sport"] != "repos":
                v.append(f"{nom} : fin avant le début.")
        except ValueError:
            v.append(f"{nom} : date ou heure illisible.")
        mini = item["properties"]["description"].get("minLength", 0)
        if s["sport"] != "repos" and len(s["description"].strip()) < mini:
            v.append(f"{nom} : description trop courte ({mini} caractères au moins).")
        if nom in vus:
            v.append(f"{nom} : identifiant en double.")
        vus.add(nom)
    return v


def valider(plan: dict, ctx: dict, regles: dict, schema: dict) -> tuple[list[str], list[str]]:
    v = _structure(plan, schema)
    if v:
        return v, []
    alertes: list[str] = []
    seances = sorted(
        (s for s in plan["seances"] if s["sport"] != "repos"), key=lambda s: _dt(s, "debut")
    )
    debut, fin = (en_date(ctx["fenetre"][k]) for k in ("debut", "fin"))
    regles_i, regles_e, regles_c = regles["intensite"], regles["enchainements"], regles["charge"]
    h, materiel = regles["athlete"]["horaires"], regles["athlete"]["materiel"]
    courses = {en_date(o["date"]): o for o in regles["objectifs"] if o.get("date")}
    indispos = [
        (en_date(c["debut"]), en_date(c["fin"]), c["id"])
        for c in regles.get("contraintes_connues", [])
        if c.get("debut") and c.get("fin")
    ]

    # 1. Chaque séance : fenêtre, créneau, durée, matériel, jours particuliers
    hors = [s for s in seances if not debut <= en_date(s["date"]) <= fin]
    v += [f"{s['id']} : hors fenêtre." for s in hors]
    seances = [s for s in seances if s not in hors]
    for s in seances:
        jour = en_date(s["date"])
        if s["debut"] < h["plus_tot"] or s["fin"] > h["plus_tard_fin"]:
            v.append(f"{s['id']} : hors plage horaire {h['plus_tot']}-{h['plus_tard_fin']}.")
        if not est_libre(s, ctx["creneaux"]):
            v.append(f"{s['id']} : {s['debut']}-{s['fin']} n'est dans aucun créneau libre.")
        reel = (_dt(s, "fin") - _dt(s, "debut")).total_seconds() / 60
        if abs(reel - s["duree_min"]) > 5:
            v.append(f"{s['id']} : durée {s['duree_min']} min, mais {reel:.0f} min de créneau.")
        if not disponible(s["sport"], materiel):
            v.append(f"{s['id']} : matériel absent pour {s['sport']}.")
        if s["sport"] == "natation":
            plages = ctx["creneaux"].get(s["date"], {}).get("piscine")
            if not dans_ouverture(s, plages):
                ouvert = ", ".join(f"{a}-{b}" for a, b in plages) or "fermée"
                v.append(f"{s['id']} : piscine {ouvert} ce jour-là.")
        alerte = _hors_preference(s, ctx, regles)
        if alerte:
            alertes.append(alerte)
        marques = ctx["creneaux"].get(s["date"], {}).get("marques", [])
        if "examen" in marques and (s["role"] == "cle" or s["duree_min"] > 40):
            v.append(f"{s['id']} : jour d'examen, 40 min faciles au plus.")
        if jour in courses:
            v.append(f"{s['id']} : jour de l'objectif {courses[jour]['id']}, aucune séance.")
        for a, b, nom in indispos:
            if a <= jour <= b and s["role"] == "cle":
                v.append(f"{s['id']} : pas de séance clé pendant {nom}.")
        if s["role"] == "cle" and not (s.get("stop_rule") and s.get("fallback")):
            v.append(f"{s['id']} : séance clé sans règle d'arrêt ou sans repli.")
        v += intervals.verifier(s)
    for a, b in zip(seances, seances[1:], strict=False):
        if _dt(b, "debut") < _dt(a, "fin"):
            v.append(f"{a['id']} et {b['id']} se chevauchent.")

    def semaine(s: dict) -> int:
        return (en_date(s["date"]) - debut).days // 7

    # 2. Séances par jour
    par_jour = defaultdict(list)
    for s in seances:
        if s["sport"] != "mobilite":
            par_jour[s["date"]].append(s)
    for j, ss in par_jour.items():
        sem = ctx["budgets"][semaine(ss[0])]["semaine"]
        if len(ss) > regles_i["max_seances_par_jour"]:
            v.append(f"{j} : {len(ss)} séances (maximum {regles_i['max_seances_par_jour']}).")
        elif (
            len(ss) == 2
            and sem not in regles_i["biquotidien_autorise_semaines"]
            and not any(s["sport"] == "brick" for s in ss)
        ):
            permis = ", ".join(regles_i["biquotidien_autorise_semaines"])
            v.append(f"{j} : deux séances, permis seulement en {permis} (semaine {sem}).")

    # 3. Séances clés
    cles = [s for s in seances if s["role"] == "cle"]
    for w in (0, 1):
        cw = [s for s in cles if semaine(s) == w]
        if len(cw) > regles_i["max_seances_cles_semaine"]:
            v.append(
                f"Semaine {w + 1} : {len(cw)} séances clés"
                f" (maximum {regles_i['max_seances_cles_semaine']})."
            )
        if sum(s["sport"] == "course" for s in cw) > regles_i["max_seances_cles_course_semaine"]:
            v.append(f"Semaine {w + 1} : trop de séances clés de course.")
    ecart = regles_i["ecart_min_h_entre_seances_cles"]
    for a, b in zip(cles, cles[1:], strict=False):
        if _dt(b, "debut") - _dt(a, "fin") < datetime.timedelta(hours=ecart):
            v.append(f"{a['id']} → {b['id']} : moins de {ecart} h entre deux séances clés.")

    # 4. Jambes lourdes et lombaires
    delai = regles_e["jambes_lourdes_avant_seance_cle_h"]
    douleur = ctx["forme"]["douleur_lombaire"] or 0
    for s in seances:
        texte = f"{s['titre']} {s['description']}".lower()
        if (
            douleur
            >= regles_e["souleve_terre_conventionnel"]["interdit_si_douleur_lombaire_sup_ou_egal"]
            and "soulevé de terre" in texte
            and "trap" not in texte
        ):
            v.append(f"{s['id']} : soulevé de terre conventionnel interdit (douleur lombaire).")
        if not s.get("jambes_lourdes"):
            continue
        if douleur >= regles["forme"]["douleur_lombaire_rouge"]:
            v.append(f"{s['id']} : pas de jambes lourdes avec une douleur de {douleur}/10.")
        for k in cles:
            d = _dt(k, "debut") - _dt(s, "fin")
            if k["sport"] in ENDURANCE and datetime.timedelta(0) <= d < datetime.timedelta(
                hours=delai
            ):
                v.append(f"{s['id']} : jambes lourdes moins de {delai} h avant {k['id']}.")
        for d, o in courses.items():
            jours = (d - en_date(s["date"])).days
            if 0 <= jours < regles_e["pas_de_jambes_lourdes_avant_course_jours"].get(o["type"], 0):
                v.append(f"{s['id']} : jambes lourdes à J-{jours} de {o['id']}.")

    # 5. Charge et volumes, par semaine
    t = charge_prevue.Taux(**ctx["taux"])
    totaux = bilan(seances, t, debut)
    moyenne_km = sum(s["course_km"] for s in ctx["charge"]["semaines"]) / 4
    for w, (b, tot) in enumerate(zip(ctx["budgets"], totaux, strict=True)):
        nom = f"Semaine {w + 1}"
        for axe in ("endurance", "force"):
            plafond = b[f"plafond_{axe}"]
            if not plafond:
                alertes.append(f"{nom} : pas d'historique {axe}, charge non plafonnée.")
            elif tot[f"charge_{axe}"] > plafond * TOLERANCE:
                v.append(
                    f"{nom} : charge {axe} {tot[f'charge_{axe}']} > plafond {plafond} ({b['semaine']})."
                )
        ref = km_reference(ctx["charge"]) if w == 0 else max(totaux[0]["course_km"], moyenne_km)
        km_max = ref * (1 + regles_c["progression_volume_course_max"]) + 1
        if ref and tot["course_km"] > km_max:
            v.append(f"{nom} : {tot['course_km']} km de course > {km_max:.1f} permis.")
        longue = max(
            (
                s.get("distance_km") or 0
                for s in seances
                if semaine(s) == w and s["sport"] == "course"
            ),
            default=0,
        )
        part = regles_c["sortie_longue_max_pct_km_semaine"]
        conflit = conflit_creneaux(ctx, regles, w)
        if tot["course_km"] > 20 and longue > tot["course_km"] * part + 0.5:
            texte = f"{nom} : sortie longue > {part:.0%} du volume de course"
            if conflit:
                alertes.append(f"{texte} (hors d'atteinte : {conflit}).")
            else:
                v.append(f"{texte}.")
        if tot["pct_z1_z2"] is not None and tot["pct_z1_z2"] < regles_i["pct_temps_z1_z2_min"]:
            v.append(
                f"{nom} : {tot['pct_z1_z2']:.0%} du temps en Z1-Z2, minimum"
                f" {regles_i['pct_temps_z1_z2_min']:.0%}."
            )

        p, raison = planchers(ctx, regles, w)
        for cle, total, unite in (
            ("course_km_min", "course_km", "km de course"),
            ("velo_h_min", "velo_h", "h de vélo"),
            ("natation_km_min", "natation_km", "km de natation"),
            ("force_lourde_seances", "force_lourde", "séance(s) de force lourde"),
        ):
            if tot[total] < p.get(cle, 0):
                texte = f"{nom} : {tot[total]} {unite}, plancher {p[cle]}"
                if raison:
                    alertes.append(f"{texte} (hors d'atteinte : {raison}).")
                else:
                    v.append(f"{texte}.")
        mini = regles["planchers_volume"]["toutes_phases"]["force_lourde_seances_min"]
        if b["phase"] not in SANS_PLANCHER and tot["force_lourde"] < mini:
            texte = f"{nom} : {tot['force_lourde']} séance de force lourde, minimum {mini}"
            if conflit:
                alertes.append(f"{texte} (hors d'atteinte : {conflit}).")
            else:
                v.append(f"{texte}.")

    for s in seances:
        ref = ctx["charge"]["plus_longue_seance_30j_min"].get(s["sport"])
        if ref and s["role"] != "test" and s["sport"] not in FORCE:
            if s["duree_min"] > ref * regles_c["pic_seance_max"]:
                v.append(
                    f"{s['id']} : {s['duree_min']} min > {regles_c['pic_seance_max']} x la plus"
                    f" longue séance récente ({ref} min)."
                )

    # 6. Tests : pas de test déjà valable ou prévu, et maxima de force en S1 de mésocycle
    v += _tests(seances, ctx, regles, debut, semaine)

    # 7. Composantes secondaires
    voulu = regles_e.get("bras_de_fer", {}).get("frequence_semaine", 0) * 2
    if sum(s["sport"] == "bras_de_fer" for s in seances) < voulu:
        alertes.append("Bras de fer : moins d'une séance par semaine (composante C).")
    return v, alertes
