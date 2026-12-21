#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
umask 077
cd "$(dirname "$0")"
if [[ $EUID -ne 0 ]]; then echo "Uruchom sudo bash upgrade.sh"; exit 1; fi
if [[ ! -f /etc/mesh-alert-hub.env ]]; then
  echo "Nie ma istniejącej konfiguracji. Użyj install.sh"; exit 1
fi
echo "Zatrzymanie bota; zachowuje konfigurację, kanały i stan nadawania."
systemctl stop mesh-alert-hub
sms_active=0
if systemctl is-active --quiet mesh-alert-hub-sms.timer; then
  sms_active=1
  systemctl stop mesh-alert-hub-sms.timer
fi
systemctl stop mesh-alert-hub-sms.service 2>/dev/null || true
backup="$(mktemp -d /root/mesh-alert-hub-backup-XXXXXXXX)"
cp -a /etc/mesh-alert-hub.env "$backup/"
if [[ -f /etc/mesh-alert-hub-web.env ]]; then cp -a /etc/mesh-alert-hub-web.env "$backup/"; fi
if [[ -d /etc/mesh-alert-hub-tls ]]; then cp -a /etc/mesh-alert-hub-tls "$backup/"; fi
if [[ -d /etc/mesh-alert-hub-gateway ]]; then cp -a /etc/mesh-alert-hub-gateway "$backup/"; fi
if [[ -d /etc/mesh-alert-hub-device-ca ]]; then cp -a /etc/mesh-alert-hub-device-ca "$backup/"; fi
mkdir -p "$backup/nginx"
for path in /etc/nginx/sites-available/mesh-alert-hub-gateway /etc/nginx/sites-enabled/mesh-alert-hub-gateway /etc/nginx/conf.d/mesh-alert-hub-gateway.conf; do
  if [[ -e "$path" || -L "$path" ]]; then cp -a --parents "$path" "$backup/nginx/"; fi
done
if [[ -f /etc/mesh-alert-hub-sms.env ]]; then cp -a /etc/mesh-alert-hub-sms.env "$backup/"; fi
cp -a /var/lib/mesh-alert-hub "$backup/"
if [[ -d /var/lib/mesh-alert-hub-sms ]]; then cp -a /var/lib/mesh-alert-hub-sms "$backup/"; fi
mkdir -p "$backup/program" "$backup/systemd"
for unit in mesh-alert-hub.service mesh-alert-hub-journal.service mesh-alert-hub-acme.service mesh-alert-hub-acme.timer mesh-alert-hub-sms.service mesh-alert-hub-sms.timer; do
  if [[ -f /etc/systemd/system/$unit ]]; then cp -a "/etc/systemd/system/$unit" "$backup/systemd/"; fi
done
find /opt/mesh-alert-hub -maxdepth 1 -type f -exec cp -a {} "$backup/program/" \;
echo "Kopia zapasowa: $backup"
bash install.sh
if [[ "$sms_active" == 1 ]]; then systemctl start mesh-alert-hub-sms.timer; fi
echo "Gotowe. Bot jest zatrzymany. Sprawdź konfigurację i radio, następnie świadomie uruchom usługę."
