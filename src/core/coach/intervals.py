"""Séances du plan → séances prévues d'Intervals.icu, synchronisées par Intervals vers la montre.

Le modèle décrit les étapes en données (`etapes`), ce module les écrit dans la syntaxe du constructeur de
séances d'Intervals.icu et les contrôle. Syntaxe : guide « Workout Builder Syntax Quick Guide » du forum
Intervals.icu (ex. `- 500mtr 5:00/km Pace`, `- 10m Z2 HR`, `- 10m 78-82% Pace`, `95% LTHR`, ligne `5x` entourée
de lignes vides, `m` = minutes et `mtr` = mètres, pas de répétitions imbriquées).

L'envoi à la montre (Suunto, Garmin…) est fait par Intervals.icu : réglage « Upload planned workouts ».
"""

from __future__ import annotations

PREFIXE_ID = "dynastasis-coach-"
TYPES = {
    "course": "Run",
    "velo": "Ride",
    "natation": "Swim",
    "brick": "Ride",
    "force": "WeightTraining",
    "calisthenie": "WeightTraining",
    "bras_de_fer": "WeightTraining",
    "work_capacity": "Workout",
}
AVEC_ETAPES = frozenset({"course", "velo", "natation"})
TOLERANCE_MIN = 5


def _mmss(secondes: float) -> str:
    s = round(secondes)
    return f"{s // 60}:{s % 60:02d}"


def _duree(secondes: int) -> str:
    h, reste = divmod(int(secondes), 3600)
    m, s = divmod(reste, 60)
    return "".join(f"{v}{u}" for v, u in ((h, "h"), (m, "m"), (s, "s")) if v) or "0s"


def _cible(c: dict | None, sport: str) -> str:
    if not c or c.get("type") in (None, "libre"):
        return ""
    bas, haut = c.get("bas"), c.get("haut")
    t = c["type"]
    if t == "allure":  # secondes par km (course) ou par 100 m (natation)
        unite = "/100m" if sport == "natation" else "/km"
        plage = _mmss(bas) if haut in (None, bas) else f"{_mmss(bas)}{unite}-{_mmss(haut)}"
        return f"{plage}{unite} Pace"
    plage = f"{bas:g}" if haut in (None, bas) else f"{bas:g}-{haut:g}"
    return {
        "pct_allure_seuil": f"{plage}% Pace",
        "zone_allure": f"Z{plage.replace('-', '-Z')} Pace",
        "zone_fc": f"Z{plage.replace('-', '-Z')} HR",
        "pct_fc_seuil": f"{plage}% LTHR",
        "pct_ftp": f"{plage}%",
    }[t]


def _pas(p: dict, sport: str) -> str:
    quantite = f"{p['distance_m']}mtr" if p.get("distance_m") else _duree(p.get("duree_s") or 0)
    morceaux = [p.get("libelle", "").strip(), quantite, _cible(p.get("cible"), sport)]
    return "- " + " ".join(x for x in morceaux if x)


def texte(seance: dict) -> str:
    """Description Intervals : consignes en texte, puis étapes structurées."""
    lignes = [seance.get("description", "").strip()]
    if seance.get("stop_rule"):
        lignes.append(f"Arrêt : {seance['stop_rule']}")
    lignes.append("")
    for bloc in seance.get("etapes") or []:
        n = bloc.get("repetitions") or 1
        if n > 1:
            lignes += ["", f"{n}x"]
        lignes += [_pas(p, seance["sport"]) for p in bloc["pas"]]
        if n > 1:
            lignes.append("")
    return "\n".join(lignes).strip() + "\n"


def duree_etapes_min(seance: dict) -> float | None:
    """Durée totale des étapes en minutes ; None si une étape en distance n'a pas d'allure absolue."""
    par = 100 if seance["sport"] == "natation" else 1000
    total = 0.0
    for bloc in seance.get("etapes") or []:
        for p in bloc["pas"]:
            c = p.get("cible") or {}
            if p.get("duree_s"):
                s = p["duree_s"]
            elif p.get("distance_m") and c.get("type") == "allure" and c.get("bas"):
                s = p["distance_m"] / par * (c["bas"] + (c.get("haut") or c["bas"])) / 2
            else:
                return None
            total += s * (bloc.get("repetitions") or 1)
    return total / 60


def verifier(seance: dict) -> list[str]:
    """Violations propres aux étapes d'une séance d'endurance."""
    if seance["sport"] not in AVEC_ETAPES or seance["role"] == "repos":
        return []
    nom, etapes = seance["id"], seance.get("etapes") or []
    if not etapes:
        return [f"{nom} : pas d'étapes, la montre ne recevrait rien."]
    v = []
    for bloc in etapes:
        if not bloc.get("pas"):
            v.append(f"{nom} : bloc d'étapes vide.")
        for p in bloc.get("pas", []):
            if bool(p.get("duree_s")) == bool(p.get("distance_m")):
                v.append(f"{nom} : chaque étape a une durée ou une distance, pas les deux.")
            c = p.get("cible") or {}
            if c.get("type") not in (None, "libre") and c.get("bas") is None:
                v.append(f"{nom} : cible {c.get('type')} sans valeur.")
            if c.get("type") == "pct_ftp" and seance["sport"] != "velo":
                v.append(f"{nom} : % FTP réservé au vélo.")
    if v:
        return v
    duree = duree_etapes_min(seance)
    if duree is not None and abs(duree - seance["duree_min"]) > TOLERANCE_MIN:
        v.append(f"{nom} : étapes de {duree:.0f} min pour une séance de {seance['duree_min']} min.")
    return v


def evenement(seance: dict, repli: bool = False) -> dict | None:
    """Séance prévue Intervals.icu (catégorie WORKOUT), ou None si le sport n'y a pas d'équivalent.

    L'heure est dans le nom : les exemples de l'API placent les séances prévues à minuit."""
    type_ = TYPES.get(seance["sport"])
    if type_ is None or seance["role"] == "repos":
        return None
    if repli:
        description = f"Repli (forme du matin) : {seance.get('fallback', '')}\n"
    else:
        description = texte(seance)
    return {
        "category": "WORKOUT",
        "start_date_local": f"{seance['date']}T00:00:00",
        "type": type_,
        "name": f"{seance['debut']} {'Repli · ' if repli else ''}{seance['titre']}"[:90],
        "description": description,
        "moving_time": int(seance["duree_min"]) * 60,
        "external_id": f"{PREFIXE_ID}{seance['id']}",
    }
