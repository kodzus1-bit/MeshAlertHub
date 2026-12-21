# MeshCore Companion — zgodność sprzętowa

Nie potrzeba oddzielnego sterownika protokołu dla każdej płytki: biblioteka
MeshCore rozmawia z **firmware Companion**. Linux obsługuje mostki USB,
a BlueZ obsługuje BLE. Nie jest to firmware, nie programuje LoRa i nie jest
klientem Meshtastic, KISS, repeatera lub Room Server.

## Rodziny sprzętu do weryfikacji
Modele poniżej to przykłady spotykanych rodzin sprzętu LoRa; sprawdź w
oficjalnym flasherze https://flasher.meshcore.co.uk/ dokładny wariant i
dostępność obrazu Companion USB/BLE dla swojej płytki. Dostępne transporty
różnią się między modelami. Nie oznacza to potwierdzonego testu fizycznego.

| Rodzina | Typowy sposób połączenia, jeśli obsługuje go firmware |
| --- | --- |
| Seeed XIAO nRF52840 + Wio-SX1262 | USB CDC ACM/BLE |
| Seeed SenseCAP T1000-E | BLE lub odpowiedni obraz USB |
| Heltec WiFi LoRa 32 V3/V4 | USB/UART lub BLE |
| Heltec T114 | USB CDC/BLE |
| RAK WisBlock RAK4631 | USB CDC/BLE |
| LilyGO T-Beam, T-Echo, T-Deck (różne warianty) | UART, CDC albo BLE |
| Station G2 i inne płytki z Companion | transport wskazany przez flasher |
| Companion TCP | wyłącznie zgodne z framingiem MeshCore, prywatny IPv4 |

## USB
Typowe sterowniki w jądrze Linux: cdc_acm, cp210x, ch341, ftdi_sio, pl2303.
Nie pobieraj przypadkowych binarnych sterowników z Internetu.
    lsusb
    ls -l /dev/ttyACM* /dev/ttyUSB*
    ls -l /dev/serial/by-id/

Auto wykrywa wskazówki metadanych USB i potwierdza protokół odczytem.
Jeżeli są dwa radia, modem lub nieznany mostek, **wskaż konkretny port**.
Przy nierozpoznanym urządzeniu użyj stabilnego symlinku z /dev/serial/by-id/.
W Proxmox wybierz passthrough USB danego urządzenia i sprawdź lsusb wewnątrz VM.
Przykład w pliku /etc/mesh-alert-hub.env:
    RADIO_TRANSPORT=usb
    RADIO_PORT=auto
    USB_SERIAL=
Szybkość protokołu Companion USB: 115200. Nie zmieniaj parametrów LoRa bez
uzgodnienia z lokalną siecią. Bot nie zajmuje automatycznie rozpoznanego modemu.

## BLE (opcjonalnie)
    bash /opt/mesh-alert-hub/setup-bluetooth.sh
    systemctl stop mesh-alert-hub
    /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --list-ble
W ENV wybierz RADIO_TRANSPORT=ble, BLE_ADDRESS=<adres MAC z listy>,
opcjonalnie BLE_PIN; użyj procedury COMPANION_BLUETOOTH.md. Nie paruj
jednocześnie aplikacji telefonu i bota do pojedynczego Companion.
W VM potrzebny jest działający adapter Bluetooth przekazany gościowi.

## TCP (nowe)
W ENV:
    RADIO_TRANSPORT=tcp
    TCP_HOST=192.168.1.60
    TCP_PORT=5000
Adres i port przykładowe; wpisz rzeczywistą konfigurację urządzenia.
Obsługiwany jest dostępny endpoint Companion TCP zgodny z SDK MeshCore.
Bot nie uruchamia serwera TCP na radiu, nie obsługuje KISS ani nie
zamienia automatycznie dowolnego terminala szeregowego na Companion.
Tylko prywatny IPv4 LAN/VPN; bez skanowania sieci. TCP może nie szyfrować
ruchu, więc używaj zaufanego LAN/WireGuard, nie wystawiaj portu.
Test --check-radio z START_TUTAJ.md.

## Kompatybilność
Poszczególne komendy, liczba kontaktów/slotów, telemetryczne pola,
administracja RPT i wielkość hash ścieżki zależą od firmware oraz urządzenia.
Nieobsługiwane odczyty/zmiany powinny zgłosić brak obsługi; nigdy nie zakładaj
że każdy model ma czujnik temperatury lub pomiar baterii.
