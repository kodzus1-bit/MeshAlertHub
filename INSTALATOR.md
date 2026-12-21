# MeshAlertHub — instalator interaktywny
Kreator świeżej instalacji w SSH, Debian/Ubuntu z systemd.
Dla działającego już bota zrób snapshot / backup i korzystaj z osobnej VM.
Nie jest konwerterem LubelskiAlertBot ani instalatorem firmware.

Po rozpakowaniu lokalnego wydania:
```bash
sudo bash setup.sh
```
Tryb próbny, bez zapisu:
```bash
bash setup.sh --preview
```

Etapy:
1. Województwo, opcjonalne powiaty (TERYT GUS), miasta i aliasy Open-Meteo.
2. Companion USB (port auto lub by-id), BLE (adres MAC i PIN), TCP (prywatny IP i port).
3. IMGW-M/H, RSO, RCB, zaufany lokalny import. SMS pozostaje wyłączony do
   skonfigurowania modemu.
4. Opcjonalne własne hashtagowe kanały, slot, rodzaj przekazu, dobór komend.
5. Adres LAN HTTPS albo loopback, port 1024–65535, interwały.
6. Podsumowanie i potwierdzenie instalacji. Instaluje pakiety, bibliotekę
   meshcore, systemd, generuje lokalny CA i zapisuje osobny profil i trasy.
7. Test API, opcjonalny test radia i osobna zgoda na zajęcie pustych slotów.
8. Uruchomienie panelu w trybie DRY_RUN, sprawdzenie HTTPS, opcjonalne
   bezpieczne przełączenie do trybu aktywnego przez słowo AKTYWUJ.

W trybie LAN serwer nasłuchuje na IPv4, odrzuca klientów spoza dozwolonych
sieci i korzysta z TLS; nie przekierowuj portu 8080 ani portu TCP radia na
Internet. Loopback jest dostępny przez tunel SSH. CA.crt importuj w kliencie
dopiero po weryfikacji odcisku; nie ujawniaj żadnego pliku .key.
Po pierwszym uruchomieniu:
```bash
grep '^WEB_SETUP_CODE=' /etc/mesh-alert-hub-web.env
systemctl status mesh-alert-hub --no-pager
journalctl -u mesh-alert-hub -f
```
Kod pozwala ustawić hasło. Traktuj go jako sekret, nie wklejaj do zgłoszeń.

Ograniczenia: wybór powiatu wymaga wpisania kodu GUS; nie ma wbudowanej
pełnej listy wszystkich powiatów. Wybór źródeł i aliasów nie gwarantuje
pełnej dystrybucji ostrzeżeń. API i modele firmware należy zweryfikować
na rzeczywistym urządzeniu. Nie instalujemy firmware ani nie zmieniamy
parametrów radiowych. Nie nadawaj na uzgodnionych grupach bez zgody
społeczności.
