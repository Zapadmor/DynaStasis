#!/usr/bin/env bash
# installe les units systemd (synchronisation, sauvegarde, export second-brain, synchro Logos, coach) et active timers/path
# usage : sudo bash scripts/systemd/install.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[1/5] Copie des units systemd…"
REPO_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
RUN_USER="${SUDO_USER:-$(id -un)}"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
sed -e "s|__USER__|$RUN_USER|" -e "s|__WORKDIR__|$REPO_DIR|" \
    "$SCRIPT_DIR/dynastasie-sync.service" > /etc/systemd/system/dynastasie-sync.service
sed -e "s|__USER__|$RUN_USER|" -e "s|__WORKDIR__|$REPO_DIR|" \
    "$SCRIPT_DIR/dynastasie-backup.service" > /etc/systemd/system/dynastasie-backup.service
sed -e "s|__USER__|$RUN_USER|" -e "s|__WORKDIR__|$REPO_DIR|" -e "s|__HOME__|$RUN_HOME|" \
    "$SCRIPT_DIR/dynastasie-logos.service" > /etc/systemd/system/dynastasie-logos.service
sed -e "s|__WORKDIR__|$REPO_DIR|" \
    "$SCRIPT_DIR/dynastasie-logos.path" > /etc/systemd/system/dynastasie-logos.path
sed -e "s|__USER__|$RUN_USER|" -e "s|__WORKDIR__|$REPO_DIR|g" -e "s|__HOME__|$RUN_HOME|g" \
    "$SCRIPT_DIR/dynastasie-second-brain.service" > /etc/systemd/system/dynastasie-second-brain.service
cp "$SCRIPT_DIR/dynastasie-second-brain.timer" /etc/systemd/system/
for unit in dynastasie-coach.service dynastasie-coach-plan.service dynastasie-coach-matin.service; do
    sed -e "s|__USER__|$RUN_USER|" -e "s|__WORKDIR__|$REPO_DIR|g" -e "s|__HOME__|$RUN_HOME|g" \
        "$SCRIPT_DIR/$unit" > "/etc/systemd/system/$unit"
done
sed -e "s|__WORKDIR__|$REPO_DIR|" "$SCRIPT_DIR/dynastasie-coach.path" > /etc/systemd/system/dynastasie-coach.path
cp "$SCRIPT_DIR/dynastasie-coach-plan.timer" "$SCRIPT_DIR/dynastasie-coach-matin.timer" /etc/systemd/system/
cp "$SCRIPT_DIR/dynastasie-sync.timer"   /etc/systemd/system/
cp "$SCRIPT_DIR/dynastasie-backup.timer" /etc/systemd/system/

echo "[2/5] Rechargement du daemon systemd…"
systemctl daemon-reload

echo "[3/5] Activation + démarrage des timers et du watcher Logos…"
systemctl enable --now dynastasie-sync.timer dynastasie-backup.timer dynastasie-second-brain.timer dynastasie-logos.path
# Coach : seulement si config/coach.yaml existe (sans lui, les commandes échouent proprement)
if [ -f "$REPO_DIR/config/coach.yaml" ]; then
    systemctl enable --now dynastasie-coach.path dynastasie-coach-plan.timer dynastasie-coach-matin.timer
fi

echo "[4/5] État :"
systemctl status dynastasie-sync.timer dynastasie-backup.timer dynastasie-second-brain.timer dynastasie-logos.path --no-pager

echo ""
echo "[5/5] Prochain déclenchement :"
systemctl list-timers 'dynastasie-*' --no-pager
