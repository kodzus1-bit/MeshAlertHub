# MeshAlertHub 3.0 — English quick start
Community MeshCore bot and web administration panel (currently Polish UI).
This release supports Python 3.10+ on Debian/Ubuntu, local MiniPCs and VMs.
Use a fresh dedicated VM; do not attach the same Companion to two bots.
Configure USB / Bluetooth LE / compatible private IPv4 TCP in
/etc/mesh-alert-hub.env. MeshCore firmware is required; consult the official
flasher for the exact board/variant. See SPRZET.md (hardware guide).

1. Unzip the package, enter MeshAlertHub-v3.0.0 and run sudo bash setup.sh.
2. Run sudo python3 /opt/mesh-alert-hub/configure_region.py.
   Select a Polish voivodeship (blank = no built-in Polish warning sources),
   optional county TERYT codes, area aliases, local county subset, custom
   weather aliases and coordinates (worldwide), weather timezone.
3. Edit /etc/mesh-alert-hub.env. The default DRY_RUN=1 is preview only.
4. Follow START_TUTAJ.md for --check-radio, --check-api and local TLS.
   Open the panel on your server's LAN address, port 8080, with trusted HTTPS.
5. Configure authentication and 2FA, verify your own radio, sources and channels.
   With all initial routes disabled, switch DRY_RUN=0, restart the service,
   then add a manual/test route before enabling broadcast alerts.
6. Manage channels, commands, telemetry, contacts, message archive and logs
   via the authenticated panel. Public channel is receive-only.
7. For remote use prefer WireGuard. Never forward port 8080 or Companion TCP
   to the Internet. Back up the program state with recovery.py.

Weather is worldwide; built-in IMGW/RSO/RCB sources are Polish, and their
availability, scope and timeliness cannot be guaranteed. This is supplementary
community information, not an official emergency system. No physical tests
of every radio or official firmware compatibility guarantee. The project
may be prepared for distribution after the author chooses the license.
