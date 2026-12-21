#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
cd "$(dirname "$0")"
if [[ $EUID -ne 0 ]]; then echo "Uruchom sudo bash install.sh"; exit 1; fi
if systemctl is-active --quiet lubelski-alertbot; then
  echo "Poprzedni bot działa. MeshAlertHub to osobna instalacja; użyj osobnej VM."
  exit 1
fi
if systemctl is-active --quiet mesh-alert-hub; then
  echo "Istniejąca usługa działa. Użyj upgrade.sh."
  exit 1
fi
apt-get update
apt-get install -y python3 python3-venv ca-certificates openssl qrencode ffmpeg gpg usbutils iproute2
python3 -c 'import sys; assert sys.version_info >= (3,10), "Wymagany Python 3.10+"'
if ! id alertbot >/dev/null 2>&1; then
  useradd --system --user-group --no-create-home --shell /usr/sbin/nologin alertbot
fi
if ! id alertlog >/dev/null 2>&1; then
  useradd --system --no-create-home --gid alertbot --shell /usr/sbin/nologin alertlog
fi
install -d -m 0755 /opt/mesh-alert-hub
install -m 0644 bot.py tvheadend_source.py tvheadend_relay.py contacts_admin.py contacts.js iptv.py iptv.js hls.min.js mpegts.js hls.js-LICENSE mpegts.js-LICENSE sources.py alert_sources.py sms_bridge.py diagnostics.py radio_usb.py radio_ble.py radio_tcp.py region_profile.py configure_region.py setup_wizard.py setup_radio.py configure_channels.py webpanel.py gateway_security.py security.js channel_admin.py message_history.py webauth.py webprefs.py rpt_history.py rpt_admin.py web_config.py panel.html panel.css panel.js prefs.js clock.js login.html login.js public.html public.js internet.html internet_public.py journal_reader.py setup_internet.py setup_https.py requirements.txt /opt/mesh-alert-hub/
install -m 0755 import_alert.py recovery.py /opt/mesh-alert-hub/
install -d -m 0755 /opt/mesh-alert-hub/docs
install -m 0644 START_TUTAJ.md INSTALATOR.md HTTPS.md INTERNET.md 2FA.md GITHUB.md SPRZET.md KOMENDY_INSTALACYJNE.txt /opt/mesh-alert-hub/docs/
python3 -m venv /opt/mesh-alert-hub/.venv
/opt/mesh-alert-hub/.venv/bin/pip install -r /opt/mesh-alert-hub/requirements.txt
install -d -o alertbot -g alertbot -m 0750 /var/lib/mesh-alert-hub /var/lib/mesh-alert-hub/inbox
if [[ ! -e /etc/mesh-alert-hub.env ]]; then
  install -m 0640 -o root -g alertbot config.env /etc/mesh-alert-hub.env
fi
install -m 0644 mesh-alert-hub.service mesh-alert-hub-journal.service mesh-alert-hub-acme.service mesh-alert-hub-acme.timer /etc/systemd/system/
install -d -o root -g root -m 0755 /var/www/mesh-alert-hub-public/assets
install -m 0644 internet.html /var/www/mesh-alert-hub-public/index.html
install -m 0644 public.js clock.js panel.css /var/www/mesh-alert-hub-public/assets/
install -m 0644 mesh-alert-hub-sms.service mesh-alert-hub-sms.timer /etc/systemd/system/
install -d -o root -g alertbot -m 0750 /var/lib/mesh-alert-hub-sms
if [[ ! -e /etc/mesh-alert-hub-sms.env ]]; then
  install -m 0600 -o root -g root sms.env /etc/mesh-alert-hub-sms.env
fi
python3 /opt/mesh-alert-hub/web_config.py
chown root:alertbot /etc/mesh-alert-hub-web.env
chmod 0640 /etc/mesh-alert-hub-web.env
install -m 0755 setup-bluetooth.sh reset-web-password.sh /opt/mesh-alert-hub/
systemctl daemon-reload
systemctl enable --now mesh-alert-hub-journal.service
systemctl restart mesh-alert-hub-journal.service
echo 'Instalacja zakończona. Skonfiguruj /etc/mesh-alert-hub.env; następnie systemctl enable --now mesh-alert-hub.'
