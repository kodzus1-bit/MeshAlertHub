#!/usr/bin/env bash
# Resets panel credentials only; never removes alerts.sqlite.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID -eq 0 ]] || { echo "Uruchom jako root"; exit 1; }
read -r -p "Zresetować hasło WWW i wylogować wszystkie sesje? [tak/N] " confirm
[[ "$confirm" == tak ]] || exit 1
# Root-owned trusted config, same state directory as bot.
STATE_DIR=/var/lib/mesh-alert-hub
source /etc/mesh-alert-hub.env
[[ "$STATE_DIR" == /* && -d "$STATE_DIR" ]] || { echo "Nieprawidłowy STATE_DIR"; exit 1; }
systemctl stop mesh-alert-hub
python3 /opt/mesh-alert-hub/web_config.py --reset
chown root:alertbot /etc/mesh-alert-hub-web.env
chmod 0640 /etc/mesh-alert-hub-web.env
rm -f -- "$STATE_DIR/web-auth.json"
systemctl start mesh-alert-hub
echo "Nowy kod jednorazowy (nie udostępniaj):"
grep '^WEB_SETUP_CODE=' /etc/mesh-alert-hub-web.env
