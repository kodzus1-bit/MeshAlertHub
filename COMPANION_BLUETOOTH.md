# MeshAlertHub v2.11 — MeshCore Companion Bluetooth LE i USB

USB pozostaje domyślny. Nowa wersja obsługuje także BLE przez
MeshCore.create_ble(address=..., pin=..., auto_reconnect=False) w przypiętej
bibliotece meshcore==2.3.25. Bot sam nadzoruje sesję i reconnect; nie używa
dodatkowego klienta USB/BLE i nigdy nie przełącza się sam na inne radio.
Potrzebne jest zgodne firmware Companion Bluetooth (BLE) dla konkretnej
płytki. Samo sparowanie urządzenia z systemem nie zmienia firmware
Companion USB na Bluetooth. Nie jest to Bluetooth Classic/SPP ani KISS.

Źródła:
- https://github.com/meshcore-dev/meshcore_py/blob/main/README.md
- https://github.com/meshcore-dev/MeshCore/blob/main/docs/companion_protocol.md
- https://flasher.meshcore.io/
- https://packages.debian.org/trixie/bluez

## A. Aktualizacja istniejącej VM

    su -
    cd /home/operator
    unzip MeshAlertHub-Universal-v2.19.zip
    cd MeshAlertHub-Universal-v2.19
    bash upgrade.sh

Zachowuje obecny USB, konfigurację, bazę i hasło panelu. Jeśli nadal chcesz
nadawać z radia USB, wystarczy uruchomić usługę:

    systemctl enable --now mesh-alert-hub

## B. Bluetooth w Proxmox

1. Na fizycznym serwerze Proxmox podłącz adapter Bluetooth USB albo użyj
   wbudowanego adaptera, jeśli jest widoczny jako urządzenie USB.
2. W Proxmox wybierz VM Debian > Hardware > Add > USB Device > wybierz
   adapter Bluetooth. To adapter Bluetooth, a nie samo radio MeshCore.
   Wcześniej na Twojej VM widoczny był Intel Bluetooth 8087:0a2b; sprawdź,
   czy nadal jest dostępny. Nie przekazuj tego samego adaptera dwóm VM.
3. Urządzenie MeshCore z firmware Companion Bluetooth musi mieć zasilanie
   i być w zasięgu adaptera. Po zmianie firmware może być konieczne
   odtworzenie ustawień LoRa, kanałów i kluczy; wykonaj kopię przed zmianą.
4. Odłącz aplikację MeshCore od tego radia na telefonie, zanim bot przejmie
   połączenie. Nie zakładaj, że firmware obsługuje dwa równoczesne połączenia.

Na Debianie jako root:

    bash /opt/mesh-alert-hub/setup-bluetooth.sh
    lsusb
    bluetoothctl list
    bluetoothctl power on
    bluetoothctl show

Skrypt instaluje BlueZ, uruchamia bluetooth.service i dodaje alertbot do
grupy bluetooth, jeśli istnieje. Nie zmienia konfiguracji transportu.
Jeśli bluetoothctl list nie pokazuje adaptera, popraw passthrough/sterownik.
Jeżeli BLE nie działa jako użytkownik usługi, sprawdź dostęp D-Bus i grupy
zgodnie z polityką systemu; nie uruchamiaj całego bota jako root w obejściu
problemu. Adapter może wymagać właściwego pakietu firmware z Debiana.

## C. Wyszukanie radia BLE

    systemctl stop mesh-alert-hub
    runuser -u alertbot -- /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --list-ble

Skan 10 sekund, bez nawiązywania połączenia. Kandydat to urządzenie,
które reklamuje UART BLE/NUS lub ma nazwę z MeshCore — nie jest to
jeszcze potwierdzenie zgodności. Zanotuj adres MAC swojego radia.
Alternatywnie: bluetoothctl scan on (zatrzymaj przez scan off).
Jeśli adres radia zmienia się, sprawdź jego tożsamość w BlueZ i użyj
adresu widocznego dla sparowanego urządzenia. Bot nie wybiera automatycznie
pierwszego napotkanego kandydata.

## D. Wybór transportu

    nano /etc/mesh-alert-hub.env

Zmień lub dodaj:

    RADIO_TRANSPORT=ble
    BLE_ADDRESS=AA:BB:CC:DD:EE:FF
    BLE_PIN=

Adres powyżej to przykład, nie Twoje radio. Wpisz jego prawdziwy adres.
BLE_PIN pozostaw pusty, jeśli radio jest już sparowane i nie wymaga kodu.
Jeśli radio wymaga passkey, wpisz jego rzeczywisty PIN (1–6 cyfr,
z zachowaniem początkowych zer). PIN nie pojawia się w panelu ani
w repr konfiguracji; nie udostępniaj pliku env ani nie wklejaj PIN-u do czatu.
W razie potrzeby sparuj w bluetoothctl z agentem systemowym i właściwym
PIN-em, a potem rozłącz połączenie testowe przed startem bota.
Usługa działa jako alertbot. Plik /etc/mesh-alert-hub.env powinien
pozostać root:alertbot z uprawnieniami 0640.

    chown root:alertbot /etc/mesh-alert-hub.env
    chmod 0640 /etc/mesh-alert-hub.env

Sprawdź połączenie bez nadawania, jako użytkownik usługi:

    runuser -u alertbot -- bash -c 'set -a; source /etc/mesh-alert-hub.env; set +a; /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --check-radio'

Sprawdzane są protokół Companion (odczyt slotu 0) i nazwy aktywnych kanałów.
Jeśli nowy węzeł nie ma wymaganych kanałów, skonfiguruj je w aplikacji
MeshCore (prywatny klucz tylko z zaufanej kopii) albo uruchom przy
zatrzymanej usłudze configure_channels.py z tą samą konfiguracją env.
Skrypt nie nadpisuje zajętych slotów; nowe hashtag mają klucz standardowy.
Po sprawdzeniu zgodności parametrów radiowych i kanałów:

    systemctl enable --now mesh-alert-hub
    journalctl -u mesh-alert-hub -f

Powrót do USB: zatrzymaj bota, ustaw RADIO_TRANSPORT=usb, RADIO_PORT=auto
lub właściwy by-id, skonfiguruj USB firmware/urządzenie i sprawdź --check-radio.
Bluetooth i USB są alternatywnymi transportami jednego aktywnego
radia. Nie jest to obsługa dwóch radii równocześnie. Celowo nie dodano
niekontrolowanego automatycznego fallbacku, aby nie nadawać z innego węzła.

## E. Panel WWW i komendy

http://192.168.1.50:8080 — w LAN, dotychczasowe hasło admin.
Sekcja „Połączenie Companion USB / Bluetooth” pokazuje wybrany transport,
adres / port, adaptery Bluetooth, stan i czas połączenia, ostatni błąd,
porty USB i przycisk ponownego łączenia. Ponowne połączenie nie restartuje
całego bota ani nie resetuje radia. Przed rozłączeniem blokuje nowe fragmenty
TX, czeka na zakończenie trwającej operacji i uruchamia reconnect z tym
samym wybranym urządzeniem. Oczekujące własne wiadomości są anulowane,
a fragment już nadany nie jest wycofywany. W DRY_RUN nie otwiera radia.
Skan Bluetooth wykonuj z CLI przy zatrzymanym bocie; panel nie skanuje
BLE podczas aktywnego połączenia.

Sekcja „Komendy na kanałach” pobiera listę z tego samego filtra, który
decyduje o realnych odpowiedziach w MeshCore. Zmiana trybu lub wyłączenie
komend zmienia listę w panelu; !pomoc zwraca te same dopuszczone komendy.
Kolejkowanie oraz funkcje v2.10 nadal działają przez USB i BLE.

## F. Ograniczenia testów

140 testów programowych, w tym 8 nowych; faktyczne BLE, parowanie i
adapter Proxmox nie były dostępne do testu sprzętowego. Sprawdzono sygnaturę
rzeczywistej biblioteki i symulowano połączenie, błędny protokół, brak
fallbacku, skan, walidację, reconnect oraz listę komend. Kompatybilność
z konkretnym firmware i sterownikiem wymaga próby na VM użytkownika.
