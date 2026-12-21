W v2.25 IPTV jest wyłączone, a wykresy RPT są interaktywne (WYKRESY_RPT.md).

NOWOŚĆ v2.20: logowanie z dowolnego urządzenia przez 2FA, automatyczne wydawanie certyfikatów, odwoływanie urządzeń i historia. Aktualizacja i aktywacja: patrz 2FA.md. Wszystkie wcześniejsze instrukcje mTLS obowiązują przed aktywacją 2FA.

# MeshAlertHub Universal v2.19 — panel WWW

Panel nie potrzebuje dodatkowego serwera WWW ani bibliotek HTTP. Działa w tym samym
procesie co bot; nie otwiera drugiej sesji Companion. Jeśli nie uda się uruchomić portu WWW,
bot nadal działa. Plik konfiguracyjny panelu jest osobny.

## 1. Aktualizacja na istniejącej VM (Debian 13, Proxmox)

Prześlij ZIP przez WinSCP (SFTP, 192.168.1.50, port 22, operator, /home/operator).
W PuTTY po zalogowaniu:
    
    su -
    cd /home/operator
    unzip MeshAlertHub-Universal-v2.25.zip
    cd MeshAlertHub-Universal-v2.25
    bash upgrade.sh
    bash -c 'set -a; source /etc/mesh-alert-hub.env; set +a; /opt/mesh-alert-hub/.venv/bin/python /opt/mesh-alert-hub/bot.py --check-radio'
    systemctl enable --now mesh-alert-hub
    journalctl -u mesh-alert-hub -n 30 --no-pager

Aktualizator zachowuje bazę, ustawienia kanałów oraz DRY_RUN; po aktualizacji
bot pozostaje zatrzymany aż do polecenia start. Kolejka RAM znika przy restarcie.
Na świeżej VM użyj install.sh i kroków konfiguracji kanałów w README.

## 2. Pierwsze otwarcie panelu — bez SSH

Na konsoli VM w Proxmox (root) odczytaj kod jednorazowy:

    grep '^WEB_SETUP_CODE=' /etc/mesh-alert-hub-web.env

W przeglądarce komputera lub telefonu w tej samej sieci otwórz:

    http://192.168.1.50:8080

1. Kliknij Zaloguj się na widoku ogólnym, a na ekranie konfiguracji wpisz wartość kodu (bez nazwy WEB_SETUP_CODE=).
2. Użytkownik to admin. Wybierz własne hasło (12–128 znaków) i powtórz je.
3. Kliknij „Ustaw hasło i zaloguj się”. Panel otworzy się automatycznie.
4. Od tej pory używasz tylko swojego hasła. Stary kod nie pozwoli ponownie ustawić hasła.

Kod inicjalizacji jest generowany losowo przez instalator. Od v2.9
aktualizacja z v2.8 zastępuje wcześniejszy WEB_PASSWORD kodem jednorazowym
i włącza nasłuch LAN, zachowując istniejący port i ustawienie WEB_ENABLED.
Jeśli wcześniej ręcznie wyłączono panel, ustaw WEB_ENABLED=1.
Ponowna instalacja v2.11 zachowuje kod i konfigurację, a hasło pozostaje w pliku
stanu web-auth.json, zapisane jako PBKDF2-HMAC-SHA256 z 600 000 iteracji
i losową solą (nie jako tekst jawny). Nie udostępniaj kodu ani kopii pliku.
Sesje są w RAM (szczegóły: SESJE.md), wygasają po ustawionym czasie bezczynności (domyślnie 30 min, z opcją „Pozostań zalogowany” 1440 min), maksymalnie po 12 h (zwykła sesja) lub 24 h (zapamiętana) lub restarcie, i mają cookie HttpOnly/SameSite.
Po pięciu próbach logowania/konfiguracji/zmiany hasła na minutę z danego IP
panel zwraca blokadę na resztę minuty. Jest też globalny limit 30 prób/min.
Przycisk „Wyloguj” unieważnia bieżącą sesję. Zmiana hasła w panelu
unieważnia wszystkie wcześniejsze sesje i tworzy nową dla bieżącej przeglądarki.

## 3. Sieć lokalna i bezpieczeństwo

Domyślna konfiguracja /etc/mesh-alert-hub-web.env:

    WEB_ENABLED=1
    WEB_BIND=0.0.0.0
    WEB_PORT=8080
    WEB_ALLOWED_NETWORKS=192.168.1.0/24,127.0.0.0/8

Od v2.15 dodatkowo domyślnie dopuszczane są wszystkie prywatne adresy IPv4 RFC1918.
Zakresy bazowe WEB_ALLOWED_NETWORKS nadal obowiązują. W panelu można wyłączyć szeroką regułę oraz dodać podsieci LAN/VPN; szczegóły w sekcji 13.
Panel sprawdza realny adres IP klienta, ignoruje nagłówki X-Forwarded-For
i akceptuje Host będący adresem IP z dozwolonego zakresu (lub localhost).
Wchodź przez adres IP, nie przez nazwę hosta lub domenę.
Nie pozwalaj na 0.0.0.0/0. Przy innym porcie wpisz go w adresie przeglądarki.
Jeśli Proxmox/VM ma aktywny firewall, dopuść TCP 8080 tylko z zaufanej
podsieci administracyjnej (dla domyślnej konfiguracji 192.168.1.0/24).

**HTTP nie szyfruje hasła, kodu ani sesji.** W v2.18 dostępny jest opcjonalny HTTPS — zobacz HTTPS.md. Panel tylko dla zaufanej sieci
lokalnej, nie dla gości, otwartych Wi-Fi i internetu. Nie przekierowuj portu
8080 na routerze. W razie potrzeby bezpieczniejszego dostępu użyj VPN lub
odpowiednio skonfigurowanego HTTPS w swojej sieci; HTTPS wbudowany w v2.18 wymaga konfiguracji zgodnie z HTTPS.md.
Ograniczenia adresów IP nie zastępują szyfrowania. Wbudowany serwer jest
przeznaczony dla kilku lokalnych użytkowników, nie do publicznego hostingu.

    nano /etc/mesh-alert-hub-web.env
    systemctl restart mesh-alert-hub

Wyłączenie panelu: WEB_ENABLED=0 i restart. WEB_BIND=127.0.0.1 ogranicza
do loopback. Dane logowania przechowywane oddzielnie od bazy alertów.

### Zapomniane hasło

Na konsoli root:

    bash /opt/mesh-alert-hub/reset-web-password.sh

Potwierdź wpisując tak. Skrypt zatrzyma usługę, wygeneruje nowy kod,
usunie wyłącznie web-auth.json (nie bazę alertów), uruchomi usługę i
wyświetli nowy kod. Wejdź ponownie w przeglądarce, ustaw nowe hasło.
Restart usuwa oczekujące komendy z RAM, tak jak wcześniej.

## 4. Dane i ich interpretacja

- Stan USB, model, firmware, nazwa, częstotliwość, BW, SF, CR, moc.
- Czas pracy radia z firmware (uptime_secs), osobno czas procesu bota.
- RX/TX pakiety, flood/direct, czas w eterze, RSSI/SNR, tło szumu i błędy.
- Napięcie raportowane przez firmware (mV przeliczone na V); nie zawsze jest to
  wiarygodny stan naładowania akumulatora, szczególnie przy zasilaniu USB.
- Temperatura wyłącznie z lokalnej telemetrii CayenneLPP typu temperature,
  z potwierdzonym prefiksem klucza własnego radia. Może być temperatura czujnika
  otoczenia, nie procesora. Jeśli firmware XIAO/Heltec nie udostępnia czujnika,
  panel pokaże „Brak danych”. Nie zastępujemy temperatury radia temperaturą VM.
- Liczniki bota per kanał: RX, przyjęte komendy, fragmenty zaakceptowane przez radio
  (nie potwierdzenie dostarczenia odbiorcy). Kolejka FIFO, pojemność i odstępy.
- Stan źródeł IMGW, RSO, RCB, import i SMS jeśli aktywne. Zero wpisów nie oznacza
  braku zagrożeń. Błąd źródła jest widoczny oddzielnie od ostatniego poprawnego odczytu.
- Wykres RSSI do 40 próbek z RAM; dane diagnostyczne nie są archiwizowane w SQLite.
- Panel odświeża widok co 5 s; odczyty sprzętowe co około 60 s po zakończeniu
  poprzedniego cyklu, mogą trwać dłużej przy braku odpowiedzi. Niedostępne odczyty
  są oznaczone kreską. Przy DRY_RUN=1 radio nie jest otwierane, panel pokazuje tylko bota.

## 5. Zmiana ustawień

Panel pozwala zmieniać nazwę (do 31 bajtów UTF-8), moc (0 do min(22, max sprzętu)
dBm) oraz parametry częstotliwość/BW/SF/CR. Zmiana wymaga potwierdzenia, trafia do
jednej kolejki administracyjnej i następuje między fragmentami TX. Odczyt SELF_INFO
po zmianie porównuje wartości. Niepotwierdzony wynik nie oznacza, że sprzęt niczego
nie zmienił; sprawdź stan i nie ponawiaj w ciemno. Po rozłączeniu żądanie nie jest
ponawiane automatycznie. Panel nie udostępnia kluczy, nie zmienia PIN, nie resetuje radia
ani nie uruchamia dowolnego CLI. Zarządzanie kanałami i ręczne wiadomości opisano niżej.

Celowo ograniczono cały sygnał do 869,400–869,650 MHz (BW 62,5/125/250 kHz,
SF 7–12, CR 5–8). To ograniczenie aplikacji, nie certyfikat zgodności z przepisami.
Odpowiedzialność za zgodność częstotliwości, mocy z anteną, czasu nadawania i lokalnych
ustawień sieci pozostaje po stronie operatora. Zmiana parametrów może odciąć węzeł
od reszty sieci. Używaj przy uzgodnionych ustawieniach.

## 6. Diagnostyka

    systemctl status mesh-alert-hub --no-pager
    journalctl -u mesh-alert-hub -f
    ss -ltn | grep ':8080'
    ls -l /dev/serial/by-id/

Panel jest częścią bota: gdy proces zostanie zatrzymany, WWW również nie działa.
Przy odłączeniu USB/BLE panel pozostaje aktywny i pokazuje offline; bot ponawia połączenie.
Nie uruchamiaj niezależnych skryptów korzystających z tego samego USB/BLE, gdy bot działa.

## 7. Zarządzanie kanałami i wysyłanie wiadomości (v2.11)

W zakładce „Zarządzanie kanałami” kliknij „Odczytaj sloty radia”.
Panel pyta urządzenie o sloty (do 40, zależnie od firmware) i pokazuje nazwy,
wolne oraz niedostępne sloty. Klucze nie są przekazywane do przeglądarki.
Odczyt może potrwać; status operacji widnieje w sekcji konfiguracji.

Dodawanie:
1. Wybierz wolny slot (np. 6, jeżeli rzeczywiście jest wolny) lub istniejący kanał.
2. Wpisz nazwę dokładnie jak na telefonie. Dla nowych hashtagów używaj małych
   liter ASCII, cyfr, _ i -, np. #zamosc. MeshCore wylicza klucz z dokładnej
   nazwy, więc wielkość liter ma znaczenie. Hashtag nie jest prywatnym kanałem.
3. Wybierz tryb automatycznych alertów, a niezależnie zaznacz poszczególne komendy (v2.14).
4. Potwierdź. Dla pustego slotu bot tworzy hashtag na radiu, sprawdza
   nazwę i standardowy klucz, potem aktywuje trasę. Istniejący kanał musi
   mieć dokładnie tę samą nazwę. Zajęte sloty nie są nadpisywane.
   Prywatny kanał można dodać tylko już skonfigurowany na urządzeniu
   (np. przez aplikację MeshCore), panel nie tworzy ani nie ujawnia jego klucza.

Tryb „Wyłączone” nie przesyła automatycznych alertów, ale odpowiada na wskazane komendy.
Tryb alertów regionalnych może uruchomić nadawanie bieżących, jeszcze
nienadanych komunikatów na nowym kanale — wybierz świadomie. Filtry
obszaru i limity nadawania z dotychczasowego bota pozostają. Reguły komend można edytować.
Kanał #emergency można aktywować wyłącznie w dotychczasowej konfiguracji
administracyjnej, poza panelem. Jest niedostępny dla ręcznych wiadomości.

Wyłączenie: kliknij „Wyłącz” przy aktywnym kanale. Bot przestaje na
nim odpowiadać i nadawać nowe fragmenty; fragment już w trakcie
nadawania może być przyjęty przez radio. Klucz i nazwa pozostają w radiu.
Można wyłączyć wszystkie kanały, monitoring nadal działa.
Zmiana zapisuje listę w STATE_DIR/web-routes.json (domyślnie
/var/lib/mesh-alert-hub/web-routes.json), bez restartu. Od pierwszej
zmiany plik ten zastępuje listę tras z config.env; inne ustawienia env
pozostają aktywne. Powrót do listy z env: zatrzymaj bota, zrób kopię
web-routes.json i przenieś ten plik poza STATE_DIR, sprawdź kanały
--check-radio, uruchom usługę. Nie usuwaj alerts.sqlite ani web-auth.json.
Upgrade zachowuje stan, w tym listę kanałów, hasło i bazę alertów.

## 8. Wiadomości własne

W sekcji „Wyślij własną wiadomość” wybierz aktywny kanał, wpisz tekst
(maks. 350 bajtów UTF-8, pojedynczy wiersz), kliknij „Nadaj wiadomość”
i potwierdź. Na radiu wiadomość pojawi się od nazwy bota z prefiksem
[INFO operatora], aby odróżnić tekst własny od komunikatów urzędowych.
Dłuższa wiadomość może zostać podzielona na ponumerowane fragmenty.

Kolejka ręczna przechowuje maksymalnie 20 wiadomości wraz z aktualnie
nadawaną. FIFO wewnątrz kolejki ręcznej, współdzielony lock i TX_GAP_SECONDS
z automatycznymi odpowiedziami oraz alertami. Nie oznacza to, że każdy
kolejny fragment będzie nadany dokładnie po określonej liczbie sekund.
Panel pokazuje status i liczbę fragmentów przyjętych przez radio, nie
potwierdzenie odbioru przez telefon. Historia 50 statusów, bez treści,
w RAM. Niepotwierdzonych wiadomości nie ponawia automatycznie.
Przy odłączeniu USB, wyłączeniu kanału lub restarcie oczekujące ręczne
wiadomości są anulowane (fragment w toku mógł już zostać nadany).
DRY_RUN=1 blokuje nadawanie ręczne i zapis kanału do radia.

## 9. Companion USB / Bluetooth i lista komend (v2.11)

Nowe sekcje panelu: wybór aktywnego kanału i pełna lista faktycznie
dozwolonych komend z opisem, oraz podgląd połączenia i portów USB.
Tryb RADIO_TRANSPORT=usb (domyślnie) lub ble jest konfigurowany w pliku env.
Przycisk ponownego połączenia nie resetuje sprzętu ani procesu bota.
Oczekujące ręczne wiadomości są anulowane przy rozłączeniu.
Instrukcja Bluetooth, Proxmox, BlueZ, skanowania i PIN: COMPANION_BLUETOOTH.md.

## 10. Podstrony i wiadomości (v2.12)

Nowe menu działa również na telefonie. Bezpośrednie adresy po zalogowaniu:

- http://192.168.1.50:8080/ — pulpit, skrót stanu bota, liczniki kanałów.
- http://192.168.1.50:8080/radio — USB/BLE, pomiary, parametry i reconnect.
- http://192.168.1.50:8080/kanaly — odczyt slotów, dodawanie i wyłączanie kanałów.
- http://192.168.1.50:8080/wiadomosci — odebrane i nadane wiadomości oraz nadawanie własnych.
- http://192.168.1.50:8080/komendy — dostępne komendy per kanał.
- http://192.168.1.50:8080/alerty — status źródeł alertów.
- http://192.168.1.50:8080/ustawienia — hasło i usuwanie historii wiadomości.

W Wiadomościach wybierz kanał, kierunek RX/TX lub wpisz szukaną treść/nadawcę.
Najnowsza strona odświeża się co około 5 sekund podczas otwartego widoku.
Starsze strony można przeglądać bez automatycznego przeskakiwania.
RX pokazuje nadawcę według tekstu MeshCore (nie potwierdzoną tożsamość),
czas lokalnego odebrania przez bota, kanał, treść, RSSI, SNR, hops (o ile
udostępni je firmware), a TX — fragment przyjęty przez radio, nie dowód
dostarczenia do odbiorcy. Dłuższe nadane komunikaty mogą mieć kilka wpisów.
Zachowano kolejkę manualną i oznaczenie [INFO operatora].

Historia zaczyna się po uruchomieniu v2.12. To tylko pakiety kanałowe
rzeczywiście dostarczone do bota przez Companion, nie pełne archiwum mesh
ani cała historia z telefonów. Dotyczy Public (od v2.14) oraz aktywnych kanałów (także tylko
ręcznych, a jeśli jawnie aktywowano #emergency — jego odbioru również).
Przy DRY_RUN=1 radio nie jest otwierane, więc nowych RX/TX nie będzie.
Prywatne DM, surowe ramki, klucze i nieaktywne kanały nie są zapisywane.
Powtórne RX o identycznym kanale, nadawcy, treści i znanym znaczniku czasu
w ciągu 15 minut nie tworzą nowego wpisu. Przy braku znacznika nie zgadujemy
duplikatów. Nie uwierzytelniamy nadawcy na podstawie wyświetlanej nazwy.

Baza: STATE_DIR/messages.sqlite (domyślnie /var/lib/mesh-alert-hub/messages.sqlite).
To osobny plik SQLite (0600), zapisany lokalnie jako tekst jawny w bazie.
Nie jest szyfrowany na dysku. Tylko zalogowany administrator może odczytać
historię z API. Domyślna retencja 7 dni, od v2.14 bez limitu liczby wpisów — starsze
wpisy usuwa się przy zapisie i odczycie oraz co 10 minut podczas pracy bota.
Parametry w /etc/mesh-alert-hub.env:

    MESSAGE_HISTORY_ENABLED=1
    MESSAGE_HISTORY_DAYS=7
    MESSAGE_HISTORY_LIMIT=0

Ustaw ENABLED=0, aby wyłączyć nowe zapisy i odczyt z WWW (nie usuwa natychmiast
starych danych). Dni: 1–30, limit: 0 (bez limitu liczby) albo 100–10000. Restart bota po zmianie env.
W Ustawieniach przycisk „Usuń całą historię wiadomości” działa na tej bazie,
nie na alerts.sqlite ani web-auth.json. Nie usuwa kopii zapasowych ani
wiadomości z cudzych urządzeń. Wyłączenie kanału nie kasuje starszej historii.

Nie publikuj panelu w internecie. Hasło zabezpiecza dostęp, ale HTTP
przesyła dane bez szyfrowania. Używaj zaufanego LAN; pamiętaj, że w
kopii zapasowej katalogu stanu znajdują się również treści rozmów.

## 11. Operacje kanałów i zmiana portu (v2.13)

W Kanaly wybierz „Odczytaj sloty radia”, wybierz wolny slot, wpisz nazwę
hashtagu małymi literami, ustaw tryb i kliknij Dodaj kanał. Pasek pokazuje
rzeczywiste etapy: kolejka, odczyt slotu, zapis w radiu, odczyt kontrolny,
zapis konfiguracji. Dopiero po sukcesie strona przeładuje się automatycznie.
Błąd pozostaje widoczny (np. zajęty slot, rozłączenie, błędny klucz).
Nie nadpisuje zajętych slotów ani nie usuwa klucza przy wyłączeniu.
Zmiana nie czeka już na cały odstęp między transmisjami; nadal czeka na
bieżącą operację protokołu, więc nie przerywa wysyłanego fragmentu.
Skanowanie odświeża listę bez przeładowywania formularza.

W Ustawienia → Port panelu WWW wpisz np. 8090 i potwierdź.
Bot najpierw sprawdza możliwość otwarcia nowego portu, zapisuje go w pliku
`/var/lib/mesh-alert-hub/web-port` (domyślny STATE_DIR), zamyka stary
port i włącza nowy bez restartowania radia. Przeglądarka przechodzi na nowy
adres; istniejące hasło i sesja pozostają ważne. Jeśli port zajęty, panel
pozostaje na starym adresie. Niektóre porty mogą być blokowane przez
przeglądarkę lub zaporę; sprawdź firewall Debian/Proxmox przed zmianą.
Nie wystawiaj portu do Internetu. Zmiana jest zachowywana po restarcie i
aktualizacji; ustawienie w web-port ma pierwszeństwo przed WEB_PORT.
Przy niedostępnym zapisanym porcie bot próbuje portu z WEB_PORT.

Awaryjny powrót do portu z konfiguracji (domyślnie 8080) przez konsolę VM:
    su -
    rm -f /var/lib/mesh-alert-hub/web-port
    systemctl restart mesh-alert-hub
    journalctl -u mesh-alert-hub -n 40 --no-pager

## 12. Edycja kanałów, Public tylko RX i archiwum czatów (v2.14)

Kanały → Edytuj przy zwykłym aktywnym kanale. Wybierz rodzaj automatycznych
alertów (lub Wyłączone) i osobno zaznacz poszczególne komendy.
Możesz kopiować zestaw komend z innego kanału, zaznaczyć wszystkie lub żadne.
Tryb alertów nie ogranicza już jawnie wybranego zestawu komend. Przykład:
#test, Wyłączone, zaznaczone !test, !pogoda, !prognoza. Zapis trwały w
web-routes.json, bez zapisu klucza radiowego, restartu ani wyłączania kanału.
Po sukcesie strona odświeża się. Nazwa i slot istniejącego kanału są tylko
do odczytu (zmiana nazwy hashtagu zmienia klucz); nową nazwę dodaj jako nowy
kanał na wolnym slocie. Edycja anuluje stare oczekujące odpowiedzi/nadawania
dla zmienionej trasy; fragment już w radiu może jeszcze zostać nadany.
Nie zmieniono ograniczeń #emergency, kolejek ani TX_GAP_SECONDS.
Stare zestawy komend są zachowane do pierwszego jawnego zapisu edycji.

Public: bot przy łączeniu odczytuje slot 0 i włącza wyłącznie odbiór, gdy
radio potwierdzi nazwę Public. Nie tworzy ani nie nadpisuje slotu.
Public oraz slot 0 nie mogą być użyte do nadawania alertu, odpowiedzi ani
ręcznej wiadomości, również w starej konfiguracji. Nie pojawia się na
liście kanałów nadawania. Status odczytu znajduje się na stronie Kanały.
Jeśli nie został potwierdzony, sprawdź konfigurację Companion w radiu.
Public nie jest prywatny; zapisujemy tylko rzeczywiście odebrane wiadomości.

- /wiadomosci: skrzynka domyślnie pokazuje nieprzeczytane RX; odznaczenie
  filtra pozwala zobaczyć również przeczytane i TX. Licznik w menu.
- /historia: osobna podstrona archiwum czatów, domyślnie wszystkie wpisy z
  ostatnich 7 dni. Filtry kanału (w tym Public), kierunku, treści i odczytu.
- „Oznacz jako przeczytaną” lub „Oznacz widoczne jako przeczytane” zapisuje
  stan odczytu w SQLite. Wpis znika z filtra nieprzeczytanych, ale nie jest
  kasowany z archiwum. Stan odczytu jest wspólny dla administratora panelu.
- Przy migracji wcześniejsze RX bez informacji o odczycie są nieprzeczytane.
- Po 7 dniach od odebrania/nadania wpis jest usuwany, także gdy jest
  nieprzeczytany. SQLite ponownie używa wolnych stron. Aktualizator ustawia
  MESSAGE_HISTORY_ENABLED=1, MESSAGE_HISTORY_DAYS=7, MESSAGE_HISTORY_LIMIT=0,
  aby nie usuwać wcześniej z powodu liczby wiadomości. Uważaj na rozmiar
  bazy przy dużym ruchu, kopie zapasowe zachowują dane niezależnie od retencji.
- Nie odzyskuje starszych pakietów, które nie dotarły do bota. Nie zapisuje
  DM. Dane jawne na dysku, panel tylko w zaufanym LAN.


## 13. Zegar, ustawienia LAN/WireGuard, radio online i telemetria (v2.15)

Zegar na logowaniu i pulpicie pokazuje czas Europe/Warsaw z zegara przeglądarki.
W menu Ustawienia → Dostęp LAN / WireGuard i sesja można zmienić motyw,
czas bezczynności osobno dla zwykłej sesji i opcji „Pozostań zalogowany”
(zwykła 1–720 minut, domyślnie 30, maks. 12 h; zapamiętana 1–1440,
domyślnie 1440, maks. 24 h),
dopuszczenie wszystkich prywatnych IPv4 oraz dodatkowe podsieci IPv4.
Domyślnie dostęp mają RFC1918: 10.0.0.0/8, 172.16.0.0/12 i 192.168.0.0/16.
Dodatkowe zakresy mogą być prywatne lub CGNAT, z maską /16–/32.
Panel wciąż wymaga hasła. Nie udostępniaj portu w Internecie.
Ustawienia zapisują się w web-preferences.json. Bazowe WEB_ALLOWED_NETWORKS
z pliku env są dodatkową listą, nie zastępują ustawień panelu.

WireGuard: wpisz w przeglądarce adres VM 192.168.1.50 z aktualnym portem panelu.
Klient musi mieć trasę do 192.168.1.50 (AllowedIPs) przez tunel, serwer VPN musi
przekazywać ruch i zapory Debian/Proxmox muszą dopuścić port TCP panelu
z zaufanej sieci VPN. Sam bot nie zmieni tych ustawień. W razie problemu
porównaj połączenie LAN i VPN, sprawdź log systemd (odrzucony adres IP).
Nie odblokowuj publicznych adresów ani nie wyłączaj całej zapory.

Radio online: przejdź do zakładki Radio online, dodaj HTTP/HTTPS URL strumienia
lub importuj plik M3U (maks. 64 KB, 20 stacji), wybierz stację, kliknij Odtwórz.
Zapisane zostają adresy, nazwy, wybór i głośność, nie plik audio. Opcja automatycznego
startu podejmuje próbę po zalogowaniu; przeglądarka może wymagać kliknięcia.
Radio gra w przeglądarce, NIE przez LoRa. Import playlisty URL wymaga zgody CORS
serwera; w razie problemu pobierz i zaimportuj plik zawierający pełne adresy HTTP/HTTPS.
Obsługa kodeków/HLS i zgodność z HTTPS zależą od przeglądarki.

Mapa RPT: można spróbować wyświetlić analizator https://analyzer.marwoj.net/
lub otworzyć go osobno; integracja nie udaje niezależnego API ani lokalnej mapy.
Osadzanie i dostępność zależą od strony zewnętrznej. Lista znanych RPT pochodzi
z kontaktów i ogłoszeń; nie potwierdza dostępności ani przebiegu połączeń.

Telemetria RPT — krok po kroku:
1. Wybierz zakładkę Telemetria RPT i znany, zapisany kontakt repeatera.
2. Wykonaj ręczny odczyt Status i telemetria. Opcjonalne hasło jest jednorazowe,
   nie jest zapisywane. Odczyt zależy od uprawnień, zasięgu i funkcji firmware.
3. W Automatyczne odpytywanie RPT wybierz repeater, interwał np. 15 minut,
   zakres Status i telemetria, kliknij Zapisz / włącz monitorowanie.
4. Możesz osobno zmieniać interwał każdego repeatera lub usunąć harmonogram.
   Maks. 8 RPT, minimum 5 minut; ustaw tylko potrzebne odczyty, żeby nie zaśmiecać mesh.
   Odpytywanie nie jest gwarantowane dokładnie co wskazany czas: wspólny odstęp
   30 s między zapytaniami, dostępność radia, priorytet komend i wiadomości oraz
   współdzielenie radia z alertami mogą zwiększać odstępy. Brak automatycznego
   ponownego logowania hasłem; harmonogram wymaga dostępnych uprawnień odczytu.
5. W Wykresy ostatnich 24 godzin wybierz RPT. Dane narastają od pierwszego
   udanego pomiaru: temperatura °C, napięcie czujników V i bateria V (status bat).
   Nie każda stacja udostępnia czujniki. Brak pomiaru nie jest zerem. Nie obliczamy
   sztucznego procentu baterii z napięcia, ponieważ zależy on od typu akumulatora.
   Pomiary są przechowywane lokalnie przez 24 h, a historia czatów nadal 7 dni.
   Pliki: rpt-schedule.json i rpt-telemetry.sqlite w katalogu stanu.

W wersji 2.15 kod testowano z biblioteką MeshCore 2.3.25 i symulacjami.
Nie przeprowadzono prób RF na fizycznych repeaterach, rzeczywistego odtwarzania
strumienia ani testu osadzania analizatora w przeglądarce na urządzeniu użytkownika.

## 14. Zarządzanie źródłami alertów (v2.16)

Zaloguj się i przejdź do **Źródła alertów**. Przy każdym źródle widać
stan, adres, czas ostatniego odczytu i liczbę pasujących alertów.
Przycisk Włącz/Wyłącz zapisuje ustawienia bez restartu; panel pokazuje postęp
i odczytuje potwierdzony stan. Włączenie może spowodować nadanie bieżących
alertów, których bot jeszcze nie nadawał. Zachowana jest baza deduplikacji.
Wyłączenie usuwa dane źródła z aktywnego cache i blokuje kolejne fragmenty
automatycznych alertów. Wiadomości już przekazane radiu nie mogą być cofnięte.
Nie usuwa historii oraz nie zatrzymuje osobnej usługi importu SMS/modemu.
Przełączenie importu lokalnego dotyczy obu typów (RCB i RSO).
Jeśli radio jest offline, odczyt nastąpi po wznowieniu sesji bota (w DRY_RUN
działa niezależnie od radia); trwające pobranie może zakończyć się wcześniej.
Na kolejnym odczycie widoczne będą świeże dane lub stan błędu.

Ustawienia utrwala plik /var/lib/mesh-alert-hub/alert-sources.json (0600).
Po pierwszej zmianie zastępuje wartości RSO_ENABLED, RCB_WEB_ENABLED i SMS_ENABLED
w zakresie odczytu przez bota. Dotychczasowe wartości env służą jako domyślne
przed pierwszym zapisem. Nie edytuj pliku podczas pracy bota.
Uszkodzony plik wyłącza źródła do świadomej ponownej konfiguracji w panelu.
Kopia zapasowa aktualizatora obejmuje katalog stanu.

### Własne źródła

Dodaj nazwę, publiczny adres HTTPS i format JSON lub XML. Nowe źródło jest
WYŁĄCZONE; świadomie włącz je przyciskiem po sprawdzeniu formatu i wiarygodności.
Maksymalnie 8 źródeł. Możesz je wyłączać lub usuwać, natomiast oficjalne źródła
są stałe (można wyłączyć, nie usunąć). Własne źródło nie jest automatycznie
uznawane za oficjalne RCB / IMGW / RSO i nie jest wysyłane na trasę Emergency.
Na zwykłych trasach zachowane jest filtrowanie obszaru i deduplikacja.
Dane pochodzące z różnych źródeł mogą opisywać to samo zdarzenie.

Własny feed musi zwracać ścisły format poniżej, nie dowolne HTML, RSS, CAP lub
API innego producenta. Adres publiczny HTTPS na porcie 443; brak przekierowań,
prywatnych IP, loginu w URL i proxy. Nie używaj tokenów ani haseł w adresie.
Dopasowane adresy DNS są weryfikowane i przypięte do połączenia TLS.
Odpowiedź do 512 kB, maksymalnie 100 wpisów, niekompresowana.
JSON jest listą obiektów o polach teryt (lista kodów tekstowych), issued,
expires (daty ISO 8601), title, text. XML wymaga UTF-8 i elementów jak poniżej.
Ważne wyłącznie rekordy aktywne, nie z przyszłości ani przeterminowane.
Kod 06 = woj. lubelskie, 0663 = Lublin, 0609 = pow. lubelski,
0620 = pow. zamojski, 0618 = pow. tomaszowski. Siedmiocyfrowe TERYT
pasują po prefiksie powiatu. Daty poniżej są wyłącznie przykładem formatu.

JSON:
```json
[
  {
    "teryt": ["0618"],
    "issued": "2026-12-20T10:00:00+01:00",
    "expires": "2026-12-20T18:00:00+01:00",
    "title": "Przykładowy komunikat",
    "text": "Przykład struktury własnego źródła."
  }
]
```

XML:
```xml
<alerts>
  <alert>
    <teryt><code>0618</code></teryt>
    <issued>2026-12-20T10:00:00+01:00</issued>
    <expires>2026-12-20T18:00:00+01:00</expires>
    <title>Przykładowy komunikat</title>
    <text>Przykład struktury własnego źródła.</text>
  </alert>
</alerts>
```

Przy niepoprawnym formacie lub błędzie pobierania panel zgłosi błąd i nie
będzie nadawać poprzednich danych własnego źródła. W DRY_RUN można sprawdzić
wzorzec bez nadawania LoRa. Testy są programowe, nie potwierdzają działania
dowolnego zewnętrznego API lub fizycznego radia.

## 15. Poprawka nawigacji (v2.17)

W v2.15 i v2.16 trzy istniejące widoki (Radio online, Mapa RPT, Telemetria RPT)
nie występowały w JavaScriptowej liście dozwolonych podstron, przez co wybór
zakładki prowadził na pulpit. V2.17 odczytuje listę ścieżek z menu HTML; sprawdza,
czy istnieje odpowiadający widok i aktualizuje adres, tytuł i zaznaczenie menu.
Po aktualizacji odśwież przeglądarkę (Ctrl+F5, na telefonie zamknij/otwórz kartę).
Możesz również użyć bezpośrednich adresów (przy domyślnym porcie):
- http://192.168.1.50:8080/odtwarzacz
- http://192.168.1.50:8080/mapa
- http://192.168.1.50:8080/telemetria

Jeżeli podstrony widać, ale dźwięk nie gra, sprawdź bezpośredni URL strumienia,
obsługę kodeka i kliknij Odtwórz (przeglądarka może blokować autoplay).
Jeżeli analizator nie pozwala na osadzenie, użyj Otwórz analizator.
Jeżeli nie ma kontaktów RPT, dodaj je w aplikacji MeshCore do Companion
(lub poczekaj na ogłoszenia i odczyt kontaktów). Tylko zapisane kontakty RPT
mogą być odpytywane; wykresy gromadzą rzeczywiste udane pomiary z 24 godzin.

Testy programowe weryfikują nawigację wszystkich 11 zakładek w modelu DOM
oraz rzeczywiste odpowiedzi HTTP lokalnego panelu, odtwarzacz i żądania
telemetrii w symulacji. Nie potwierdzają fizycznego RF, odtwarzania konkretnego
zewnętrznego strumienia ani osadzania zewnętrznej mapy.

## 16. Widok ogólny bez logowania i HTTPS (v2.18)

Pod adresem / niezalogowany użytkownik widzi datę/godzinę, stan radia,
czas pracy bota, ostatnią temperaturę i napięcie jego własnego urządzenia,
oraz stan i liczbę aktywnych wpisów oficjalnych IMGW, RSO i RCB.
Brak danych nie jest równoważny brakowi alertów. Pulpit odświeża się co 10 s.
Zaloguj się przyciskiem Zaloguj się (/login). Po zalogowaniu / pokazuje
dotychczasową administrację. Przycisk Widok ogólny (/status) otwiera publiczny
pulpit także podczas sesji, a Wyloguj powraca na stronę ogólną.
Dane historyczne, treści alertów i czatów, kontakty i telemetria RPT,
parametry radia, kanały, wiadomości, konfiguracja sieci i źródeł są prywatne.
Oddzielne API /api/public-status zawiera ściśle ograniczone pola, a prywatne
endpointy nadal wymagają sesji. Oba widoki podlegają kontroli LAN/WireGuard.
Ustaw WEB_PUBLIC_STATUS=0 i zrestartuj bota, aby wyłączyć widok ogólny.

HTTPS jest opcjonalne i domyślnie wyłączone w aktualizacji. Kompletną procedurę
generowania i zaufania CA, uruchomienia HTTPS, odnawiania i powrotu do HTTP
opisuje plik HTTPS.md. Nie ignoruj ostrzeżeń certyfikatowych.

## 17. Brama internetowa i logi (v2.19)

Nginx jest opcjonalny, domyślnie wyłączony. Publiczne IP bez domeny obsługuje
oddzielna konfiguracja w INTERNET.md (mTLS + hasło administratora).
Logi są w zakładce Logi; odczyt ostatnich 250 wpisów z usługi bota co 3 s,
pauza, filtr poziomu/tekstu, przewijanie. Bez logowania nie udostępnia się
dziennika. Nie przekierowuj portu LAN bezpośrednio na routerze.
Pulpit administracyjny ma teraz adres /admin; / w LAN zachowuje zgodność,
w Internecie zawsze jest widokiem ogólnym.
