#!/usr/bin/env bash
# Optional Debian BlueZ setup. Does not connect/pair or change bot config.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID -eq 0 ]] || { echo "Uruchom jako root"; exit 1; }
apt-get update
apt-get install -y bluez
if getent group bluetooth >/dev/null && id alertbot >/dev/null 2>&1; then
  usermod -aG bluetooth alertbot
fi
systemctl enable --now bluetooth.service
bluetoothctl list
echo 'Sprawdź, czy adapter jest widoczny w VM. Następnie zatrzymaj bota, zeskanuj BLE i ustaw RADIO_TRANSPORT=ble w /etc/mesh-alert-hub.env.'
