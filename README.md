# MeshAlertHub 3.0
**Społecznościowy panel i bot MeshCore — edycja uniwersalna.** Wydanie 21.12.2026.

Rozwinięcie LubelskiAlertBot: oddzielna instalacja, własna lokalizacja, dowolne kanały,
wiele modeli Companion, publiczny widok stanu i panel administracyjny.
Linux Debian/Ubuntu, fizyczny mini PC lub VM (np. Proxmox). Python 3.10+,
MeshCore Python SDK 2.3.25. Instalacja testowa domyślnie nie nadaje.
Nie jest oficjalnym projektem MeshCore ani oficjalnym systemem alarmowym.

## Instalacja (nowy kreator)
Po rozpakowaniu wydania uruchom w świeżej Debian/Ubuntu VM:
```bash
sudo bash setup.sh
```
Wybierz region, transport, źródła, kanały i panel. Domyślnie nie nadaje.
Podgląd bez zmian: `bash setup.sh --preview`.
Instrukcja publikacji na GitHub i instalacji z jednego linku: **[GITHUB.md](GITHUB.md)**.
Szczegóły kreatora: **[INSTALATOR.md](INSTALATOR.md)**.
Kod Android jest w android/, podpisany APK jest oddzielnym plikiem wydania.

## Funkcje
- USB (CDC/UART), BLE (BlueZ) lub TCP Companion w LAN/VPN; automatyczny reconnect.
- Polska: IMGW meteo/hydro, regionalny JSON/XML RSO, monitoring publicznych
  komunikatów RCB, opcjonalny import RCB/RSO i modem SMS. Wszystkie 16 województw,
  dowolny wybór powiatów, jawne aliasy; źródła można włączać i wyłączać.
- Świat: pogoda/prognoza Open-Meteo dla własnych aliasów i współrzędnych,
  źródła własne JSON/XML według struktury panelu. Gotowe źródła ostrzeżeń dotyczą Polski.
- SQLite, deduplikacja, kolejka komend, przerwy między nadawaniem, historia czatów,
  Public tylko RX, kanały i komendy per kanał, ręczne wiadomości.
- Stan radia, odczyt/zmiana parametrów, Path Hash Size 1/2/3 **bajty** w obsługiwanym
  firmware, kontakty, mapa odsyłająca do zewnętrznego analizatora, telemetria RPT,
  wykresy 24 h i administracja własnymi/autoryzowanymi RPT.
- Responsywny panel WWW, radio online, style, zegar, logi systemd, TLS,
  2FA TOTP, kody odzyskiwania, kontrola sesji i urządzeń, sesja zapamiętana do 24 h,
  kopie zaszyfrowane GPG; bez IPTV.
- Instrukcje poniżej i w osobnych dokumentach. Wszystkie dane i hasła
  powstają na instalacji użytkownika, nie są częścią wydania.

## Pierwsze kroki
1. Przeczytaj START_TUTAJ.md i SPRZET.md.
2. Dostosuj REGION_PROFILE za pomocą configure_region.py (lub pozostaw neutralny profil).
3. Ustaw własną stację, radio i kanały, sprawdź API i radio; dopiero potem DRY_RUN=0.
4. Użyj HTTPS w LAN, a do dostępu z Internetu preferuj VPN. Opcjonalna
   brama HTTPS i 2FA opisane w INTERNET.md i 2FA.md.

### Granice obsługi
Wybór TERYT sprawdzany jest składniowo i względem województwa, nie względem
pełnego aktualnego rejestru powiatów. Kody i aliasy potwierdź w GUS.
IMGW hydro podaje zlewnie, nie granice powiatów. RSO/RCB bywają opisowe;
niejednoznaczne RCB mogą zostać pominięte, a RSO nie zawsze da się określić
do powiatu. Nie traktuj braku alertu w bocie jako braku zagrożeń. Serwisy
publiczne mogą zmienić format, być niedostępne lub opóźniać komunikaty.
RCB nie jest pełną kopią wiadomości SMS. Nie wszystkie regiony sprawdzano na żywo.
Transporty i logikę testowano programowo; poszczególne modele i firmware
wymagają próby na rzeczywistym sprzęcie. Brak automatycznego flashowania radia.
Nie udostępniaj portów Companion ani panelu 8080 do Internetu.

### Migracja
To nowy projekt z niezależnym stanem i usługą mesh-alert-hub.
Nie uruchamiaj go równocześnie ze starym botem na tym samym radiu.
Użyj oddzielnej VM/instalacji i zachowaj działającego LubelskiAlertBot.
Nie kopiuj w ciemno starego pliku ENV, SQLite, certyfikatów ani kluczy.
Pakiet nie posiada automatycznej migracji backupu v2.x; skopiuj tylko jawne
ustawienia regionu, połączenia i kanałów. Radio może zachować własne kanały.
Zachowaj kopię starej VM i starego programu.

## Telefon / tablet
W katalogu android/ znajduje się kod źródłowy i instrukcja aplikacji Android 3.0. Podpisany APK to osobny plik GitHub Release. Przy pierwszym uruchomieniu podaj HTTPS swojego serwera.
