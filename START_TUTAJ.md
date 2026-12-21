# Pierwsza instalacja MeshAlertHub 3.0

Zalecane: Debian 12/13 lub Ubuntu 24.04 LTS, czysta VM/mini PC, dostęp root,
Internet do instalacji pakietów, własne radio z firmware MeshCore Companion.
Przed zmianami zrób snapshot. W Proxmox przekaż wybrane USB do VM, nie całe
urządzenia z portów produkcyjnych. Ustal stały adres VM (np. rezerwacja DHCP).
Polecenia poniżej wykonaj przez konsolę VM lub SSH jako root (su -).
Adres 192.168.1.50 jest wyłącznie przykładem.

## 1. Instalacja
    apt-get update
    apt-get install -y unzip
    unzip MeshAlertHub-v3.0.0.zip
    cd MeshAlertHub-v3.0.0
    bash install.sh

Instalator nie uruchamia nadawania; instaluje użytkownika usługi, venv,
pliki i dziennik. Nie uruchamiaj obok wcześniejszej wersji na tym samym radiu.

## 2. Własny region i radio
    python3 /opt/mesh-alert-hub/configure_region.py
    python3 /opt/mesh-alert-hub/configure_region.py --show
    nano /etc/mesh-alert-hub.env

Alternatywnie importuj szablon z folderu profiles/ poleceniem
    python3 /opt/mesh-alert-hub/configure_region.py --import-json profiles/mazowieckie.example.json

W kreatorze wybierz województwo (Enter = bez polskich alertów), powiaty,
jednoznaczne nazwy i aliasy, miasta pogodowe z ich współrzędnymi,
opcjonalny lokalny podzbiór powiatów oraz strefę czasową pogody.
Pusta lista powiatów oznacza całe województwo. Dla filtrów lokalnych trzeba
wybrać konkretne powiaty i local_codes. Ustaw TEST_LOCATION na nazwę stacji.
Domyślnie DRY_RUN=1 i nie ma kanałów nadawczych. USB auto lub konkretne
/dev/serial/by-id/..., BLE oraz TCP opisano w SPRZET.md.

## 3. Testy bez nadawania
    systemctl stop mesh-alert-hub
    set -a
    source /etc/mesh-alert-hub.env
    set +a
    /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --list-usb
    /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --check-radio
    runuser -u alertbot -g alertbot -G dialout -- /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --check-api

Test API zweryfikuje włączone źródła; odczytaj treść i obszary ostrzeżeń.

## 4. Panel WWW i kanały
Najpierw skonfiguruj lokalny TLS (HTTPS.md); wpisz swój adres LAN, zamiast
adresu przykładowego:
    python3 /opt/mesh-alert-hub/setup_https.py 192.168.1.50
    systemctl enable --now mesh-alert-hub
    systemctl status mesh-alert-hub --no-pager
    journalctl -u mesh-alert-hub -n 40 --no-pager

Zaimportuj **wyłącznie publiczny certyfikat CA** /etc/mesh-alert-hub-tls/ca.crt
do zaufanych certyfikatów klienta, sprawdź odcisk SHA256 na konsoli. Nigdy
nie kopiuj kluczy .key. Otwórz HTTPS pod adresem swojej VM, port 8080.
W pierwszej konfiguracji użyj kodu z pliku /etc/mesh-alert-hub-web.env
(WEB_SETUP_CODE) i ustaw mocne hasło. Włącz 2FA zgodnie z 2FA.md.
W trybie DRY_RUN nie ma aktywnego połączenia radiowego. Zanim dodasz kanał
w panelu, sprawdź, że INITIAL_CHANNEL_ENABLED=0, MULTI_CHANNEL=0,
TEST_CHANNEL_ENABLED=0 i EMERGENCY_ENABLED=0. Następnie ustaw DRY_RUN=0
i zrestartuj bota: nie będzie skonfigurowanych tras TX. W sekcji Kanały
dodaj swój kanał i dobierz politykę oraz komendy; zacznij od manual/test.
Przejrzyj źródła, zanim wybierzesz politykę automatycznych alertów.
Public pozostaje tylko do odbioru. Slot zależy od pojemności firmware,
nie nadpisuj istniejących kanałów; sprawdź dopasowanie nazwy i klucza.

## 5. Nadawanie
Gdy źródła i radio są poprawne, w /etc/mesh-alert-hub.env ustaw DRY_RUN=0.
    systemctl restart mesh-alert-hub
    journalctl -u mesh-alert-hub -f

Jeżeli Panel w trybie DRY_RUN nie potwierdzi zapisu kanałów, ustaw
INITIAL_CHANNEL_ENABLED=1, CHANNEL i CHANNEL_NAME na własny już istniejący
kanał, a dla brakującego wolnego slotu w zatrzymanym bocie uruchom
configure_channels.py w tym samym środowisku co --check-radio. Skrypt
nie nadaje, nie nadpisuje zajętych slotów. Następnie restart i weryfikacja.
Nie włączaj emergency bez zasad uzgodnionych z lokalną społecznością.

## 6. Backup
    python3 /opt/mesh-alert-hub/recovery.py backup /root/mesh-alert-hub-backup.tar.gz.gpg
    python3 /opt/mesh-alert-hub/recovery.py verify /root/mesh-alert-hub-backup.tar.gz.gpg

Kopię zaszyfrowaną przechowuj poza VM, a hasło oddzielnie. Przywracanie na
czystej instalacji v3.0, po przygotowaniu nowej sieci i radia:
    python3 /opt/mesh-alert-hub/recovery.py restore /root/mesh-alert-hub-backup.tar.gz.gpg

Przeczytaj komunikaty przywracania; przed nadawaniem sprawdź lokalizację,
kanały i radio. Kopia systemu (Proxmox vzdump) jest uzupełnieniem kopii programu.
Nie przesyłaj backupu z hasłami ani osobistych kluczy na grupę.
