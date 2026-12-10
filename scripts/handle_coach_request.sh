#!/usr/bin/env bash
# Traite une demande du coach déposée par l'onglet Vigueur → Coach dans data/coach_request.json
# (générer, décharge, appliquer). Lancé par dynastasie-coach.path, sur l'hôte : `claude` et `sb` n'existent
# pas dans le conteneur. Même principe que handle_logos_request.sh. Résultat : data/coach_result.json.
set -u

WORKDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REQUEST="$WORKDIR/data/coach_request.json"
RESULT="$WORKDIR/data/coach_result.json"
PYTHON_HOTE="${DYNASTASIS_HOST_PYTHON:-$WORKDIR/env/bin/python}"

[ -f "$REQUEST" ] || exit 0
# Une demande à la fois ; une demande arrivée pendant la précédente attend.
exec 9>"$WORKDIR/data/.coach.lock"
flock 9
[ -f "$REQUEST" ] || exit 0

LIGNE=$(python3 -c '
import json, re, sys
d = json.load(open(sys.argv[1]))
action = d.get("action") if d.get("action") in ("plan", "decharge", "appliquer", "matin") else ""
pid = d.get("plan_id")
print(action, int(pid) if isinstance(pid, int) else "")
' "$REQUEST" 2>/dev/null)
rm -f "$REQUEST"
read -r ACTION PLAN_ID <<< "$LIGNE"

ecrire() {  # en_cours ok message
    python3 - "$ACTION" "$1" "$2" "$3" "$RESULT" <<'PYEOF'
import datetime, json, os, sys
action, en_cours, ok, message, chemin = sys.argv[1:6]
maintenant = datetime.datetime.now().strftime("%d/%m %H:%M")
d = {"action": action, "en_cours": en_cours == "1", "ok": ok == "1", "message": message[-600:]}
d["debut" if d["en_cours"] else "fin"] = maintenant
with open(chemin + ".tmp", "w") as f:
    json.dump(d, f, ensure_ascii=False)
os.replace(chemin + ".tmp", chemin)
PYEOF
}

if [ -z "$ACTION" ]; then
    ecrire 0 0 "Demande illisible."
    exit 0
fi
case "$ACTION" in
    plan) ARGS=(plan) ;;
    decharge) ARGS=(plan --decharge) ;;
    appliquer) ARGS=(appliquer ${PLAN_ID:+"$PLAN_ID"}) ;;
    matin) ARGS=(matin) ;;
esac
ecrire 1 0 ""
SORTIE="$(cd "$WORKDIR" && "$PYTHON_HOTE" main.py coach "${ARGS[@]}" 2>&1 | grep -v '^\[DB\]')"
RC=${PIPESTATUS[0]}
if [ "$RC" -eq 0 ]; then ecrire 0 1 "$SORTIE"; else ecrire 0 0 "$SORTIE"; fi
exit 0
