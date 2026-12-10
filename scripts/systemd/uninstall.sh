#!/usr/bin/env bash
# désactive et supprime les units systemd
# usage : sudo bash scripts/systemd/uninstall.sh

set -e

echo "[1/3] Arrêt et désactivation du timer/watcher…"
systemctl disable --now dynastasie-sync.timer dynastasie-backup.timer dynastasie-second-brain.timer dynastasie-logos.path 2>/dev/null || true
systemctl disable --now dynastasie-coach.path dynastasie-coach-plan.timer dynastasie-coach-matin.timer 2>/dev/null || true
# Anciennes unités de bascule entre machines (retirées) : nettoyées si encore présentes
systemctl disable --now dynastasie-bascule.path 2>/dev/null || true
systemctl disable dynastasie-handoff.service 2>/dev/null || true

echo "[2/3] Suppression des units…"
rm -f /etc/systemd/system/dynastasie-sync.service /etc/systemd/system/dynastasie-backup.service /etc/systemd/system/dynastasie-backup.timer
rm -f /etc/systemd/system/dynastasie-sync.timer
rm -f /etc/systemd/system/dynastasie-second-brain.service /etc/systemd/system/dynastasie-second-brain.timer
rm -f /etc/systemd/system/dynastasie-logos.service /etc/systemd/system/dynastasie-logos.path
rm -f /etc/systemd/system/dynastasie-coach.service /etc/systemd/system/dynastasie-coach.path
rm -f /etc/systemd/system/dynastasie-coach-plan.service /etc/systemd/system/dynastasie-coach-plan.timer
rm -f /etc/systemd/system/dynastasie-coach-matin.service /etc/systemd/system/dynastasie-coach-matin.timer
rm -f /etc/systemd/system/dynastasie-bascule.service /etc/systemd/system/dynastasie-bascule.path
rm -f /etc/systemd/system/dynastasie-handoff.service
rm -f "$(getent passwd "${SUDO_USER:-$(id -un)}" | cut -d: -f6)/.config/autostart/dynastasie-handoff-notify.desktop"

echo "[3/3] Rechargement du daemon…"
systemctl daemon-reload

echo "Timers dynastasie-sync, dynastasie-backup et le watcher dynastasie-logos désinstallés."
