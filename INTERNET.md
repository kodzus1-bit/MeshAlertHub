NOWOŚĆ v2.20: logowanie z dowolnego urządzenia przez 2FA, automatyczne wydawanie certyfikatów, odwoływanie urządzeń i historia. Aktualizacja i aktywacja: patrz 2FA.md. Wszystkie wcześniejsze instrukcje mTLS obowiązują przed aktywacją 2FA.

# Publiczny IPv4, HTTPS i administracja — MeshAlertHub v2.19

To opcjonalna brama internetowa na **dedykowanej VM Debian**, oddzielona od
lokalnego panelu. Standardowa aktualizacja NIE instaluje ani nie włącza Nginx,
nie otwiera firewalli i nie przekierowuje żadnego portu.
Włącz ją dopiero po przeczytaniu instrukcji i wykonaniu kopii zapasowej.

## Architektura

Internet -> Nginx (HTTPS 443):
- / i /status: tylko statyczny widok ogólny.
- /api/public-status: wyłącznie migawka do odczytu w /run/mesh-alert-hub-public.
  Nie jest proxy do procesu bota. W razie braku świeżej migawki widok nie pokazuje
  starych danych jako aktualnych.
- /login, /admin, /logi oraz dokładnie wymienione ścieżki administracyjne:
  Nginx wymaga ważnego certyfikatu klienta podpisanego oddzielną lokalną CA,
  którego odcisk jest dopuszczony. Dopiero wtedy proxy do lokalnego panelu
  na 127.0.0.1. Bot nadal wymaga własnego hasła i sesji.
- Pozostałe ścieżki: niedostępne. Pierwsze ustawienie hasła nie jest dostępne
  przez bramę. Żądania publiczne nie docierają do radia.
- Nginx ogranicza tempo i liczbę połączeń, rozmiar danych, czasy oczekiwania,
  używa TLS 1.2/1.3, a zdalne ciasteczka sesyjne mają Secure.
- Port LAN jest zamrożony, gdy brama aktywna, aby nie zepsuć proxy.
  Proxy do 127.0.0.1 może używać HTTP lub lokalnego HTTPS zależnie od ustawień.
  Tylko przy tej ścieżce loopback nie weryfikujemy certyfikatu lokalnego;
  zakładamy zaufaną VM. Osobny losowy sekret bramy, adres loopback i dokładny
  Host są dodatkowo sprawdzane przez bota. Nagłówki klienta do zaufania
  nie są przekazywane w celu omijania ACL.
- Certyfikat publiczny serwera i CA certyfikatów klientów to dwie różne rzeczy.
  Odwiedzający stronę NIE instalują Twojej CA. Administrator importuje własną
  tożsamość P12. Nginx może pytać o certyfikat podczas zestawiania TLS.
  Brak certyfikatu nie blokuje zwykłego widoku; blokuje logowanie/administrację.
- W razie utraty certyfikatu urządzenia odbierz mu dostęp. Odcisk P12 + poprawna
  weryfikacja CA są wymagane niezależnie od hasła administratora. Nie udostępniaj
  CA, kluczy, tokenu bramy, haseł ani pliku P12 w czacie.

Nie jest to gwarancja całkowitego bezpieczeństwa. Aktualizuj Debiana, OpenSSL,
Nginx, Certbot i bota oraz monitoruj ruch. Izoluj VM od niezaufanych usług.
Wciąż zaleca się administrację przez WireGuard, ale ten wariant umożliwia
administrację z Internetu przez mTLS + hasło.
Nie wystawiaj portu lokalnego panelu (8080 lub zmieniony), SSH, Proxmox 8006,
USB/BLE ani innych usług. Szczególnie ważne: na routerze NIE przekierowuj
portu 8080 do bota. Nie używaj DMZ hosta ani UPnP.

## 1. Wymagania i router

- Stały publiczny IPv4 przypisany przez operatora. Nie używaj 10.x, 192.168.x,
  172.16–31.x ani CGNAT 100.64/10 jako publicznego adresu. Nie musisz kupować domeny.
- VM 192.168.1.50, dostęp root przez konsolę/SSH w LAN.
- Dotychczasowy panel powinien działać i mieć ustawione hasło.
- Dedykowana VM: instalator używa Nginx, odmawia instalacji w obecności innych
  aktywnych vhostów lub plików conf.d. Wyłącza standardowe dowiązanie default
  Nginx, ale pozostawia jego plik. Nie uruchamiaj go na współdzielonym serwerze.
- Router i zapory Debian/Proxmox: przekieruj wyłącznie TCP 443 na 443 VM oraz
  TCP 80 na 80 VM. Port 80 tylko walidacja ACME/redirect na 443. Nie obsługuje
  strony administracyjnej przez HTTP. Publiczny certyfikat IP Let's Encrypt
  działa z HTTP-01 na porcie 80; ten port musi być dostępny również przy
  automatycznych odnowieniach. Jeśli operator blokuje 80 lub chcesz otworzyć
  WYŁĄCZNIE 443, potrzebne jest inne rozwiązanie ACME (np. zgodny klient
  TLS-ALPN-01, ciągła automatyzacja i odpowiednie wsparcie IP); nie jest
  częścią tej paczki. Bez ważnego certyfikatu NIE wystawiaj panelu.

## 2. Instalacja

Standardowo zaktualizuj bota do v2.19, włącz usługę i sprawdź LAN.
Nginx i Certbot będą instalowane dopiero przez poniższe polecenie.
Certbot z Debiana 13 stable (4.0) nie obsługuje wymaganej opcji IP.
Skrypt instaluje Certbot >=5.4,<6 w osobnym rootowym venv
/opt/mesh-alert-hub-acme, nie zmienia środowiska Pythona bota.
Wymagany jest dostęp do repozytoriów Debian, PyPI i Let's Encrypt.

Na konsoli root w VM, mając przygotowane przekierowania portów web, wpisz:

    read -rp "Publiczny IPv4: " PUBLIC_IP
    read -rp "E-mail ACME: " ACME_EMAIL
    python3 /opt/mesh-alert-hub/setup_internet.py enable "$PUBLIC_IP" "$ACME_EMAIL"

Skrypt tworzy konfigurację HTTP tylko do walidacji, uzyskuje certyfikat
Let's Encrypt z profilem shortlived, konfiguruje port 443, uruchamia test nginx -t
przed przeładowaniem i włącza timer odnowień. Nie ignoruj błędów; jeśli ACME
odrzuci walidację, konfiguracja nie wystawia administracji HTTPS bez certyfikatu.
Sprawdź, czy router, firewall i operator pozwalają na walidację TCP 80.
Zrestartuj bota:

    systemctl restart mesh-alert-hub
    systemctl status mesh-alert-hub --no-pager
    systemctl status nginx --no-pager
    systemctl status mesh-alert-hub-acme.timer --no-pager
    nginx -t

Nie publikuj wyjścia nginx -T ani pliku env: zawierają sekret bramy.
Wejdź z telefonu na sieci komórkowej na https://TWÓJ_PUBLICZNY_IP.
Sprawdź ważny certyfikat, brak ostrzeżeń, widok ogólny i brak dostępu do
/logi oraz /login bez certyfikatu klienta (HTTP 403). Upewnij się, że
port lokalny panelu nie odpowiada z sieci komórkowej. W LAN nadal używaj
dotychczasowego adresu i portu; jeżeli na routerze nie ma hairpin NAT,
publiczny adres może nie działać z własnego Wi-Fi.

## 3. Otwórz dostęp administratora na konkretnym urządzeniu

Na VM root:
    
    python3 /opt/mesh-alert-hub/setup_internet.py client moj-pc

Wpisz mocne hasło pliku P12 (minimum 12 znaków, inne niż hasło bota).
Skrypt tworzy certyfikat klienta ważny 365 dni i pozwala na jego odcisk w Nginx.
Plik /root/mesh-alert-hub-moj-pc.p12 zawiera prywatny klucz klienta
zabezpieczony hasłem. Aby pobrać go przez SFTP użytkownika operator:

    install -o operator -g operator -m 0600 /root/mesh-alert-hub-moj-pc.p12 /home/operator/mesh-alert-hub-moj-pc.p12

Pobierz plik WinSCP po SFTP, zaimportuj jako certyfikat osobisty/tożsamość
do systemu lub przeglądarki (na telefonie jako certyfikat klienta). NIE jest
to certyfikat CA do globalnego zaufania, nie instaluj go jako zaufaną CA.
Użyj podanego hasła P12. W przeglądarce wybierz certyfikat, jeśli zapyta.
Wejdź na https://TWÓJ_PUBLICZNY_IP, kliknij Zaloguj się, podaj hasło bota.
Usuń transferowe kopie P12 z VM po bezpiecznym imporcie. Jedno P12 na urządzenie,
nie współdziel tego samego certyfikatu. Jeżeli przeglądarka pamięta odmowę
wybrania certyfikatu, zamknij/otwórz przeglądarkę lub wyczyść stan TLS.
Odmowa 403 bez certyfikatu jest oczekiwanym zabezpieczeniem.

Dla telefonu utwórz oddzielny certyfikat:

    python3 /opt/mesh-alert-hub/setup_internet.py client moj-telefon

Odebranie dostępu utraconemu urządzeniu:
    
    python3 /opt/mesh-alert-hub/setup_internet.py revoke moj-telefon

Zmiana odcisku wymaga ponownego połączenia; po przeładowaniu Nginx stare
połączenia mogą przez krótki czas jeszcze trwać, dlatego w sytuacji pilnej
zrestartuj nginx i zmień hasło administratora. W razie skompromitowania CA
wyłącz bramę i wymień CA oraz certyfikaty. Kopia zapasowa CA i konfiguracji
musi być chroniona offline; klucz CA klienta pozostaje root-only.

## 4. Automatyczne odnawianie publicznego certyfikatu IP

Certyfikat IP Let's Encrypt jest ważny około 160 godzin (nie 90 dni).
Timer mesh-alert-hub-acme.timer sprawdza odnowienie co 6 godzin
(z krótkim losowym opóźnieniem). Po odnowieniu Certbot sprawdza nginx -t
i przeładowuje Nginx. NIE wyłączaj portu 80 na czas działania tej metody.
Sprawdzanie:

    systemctl list-timers mesh-alert-hub-acme.timer
    journalctl -u mesh-alert-hub-acme.service -n 50 --no-pager
    /opt/mesh-alert-hub-acme/bin/certbot certificates

Odnawianie jest konieczne i zależne od dostępności ACME, IP oraz portu 80.
Jeżeli certyfikat wygaśnie, przeglądarka ma odmówić połączenia; nie omijaj
ostrzeżeń. Systemd nie konfiguruje powiadomień e-mail o błędach odnowienia.
Monitoruj timer i ważność certyfikatu. Nie przełączaj bramy na HTTP.

## 5. Wyłączenie bramy

Na root:

    python3 /opt/mesh-alert-hub/setup_internet.py disable
    systemctl restart mesh-alert-hub

Usuń przekierowania 80/443 z routera i reguły publiczne w zaporze. Lokalny
panel i WireGuard nadal działają. Przy aktywnej bramie zmiana protokołu
lokalnego panelu lub portu jest zablokowana — wyłącz bramę, dokonaj zmian
i ponownie skonfiguruj ją tym samym IP.

## 6. Logi bota

Nowa zakładka **Logi** po zalogowaniu: ostatnie 250 wpisów z dziennika
mesh-alert-hub.service, odświeżane co trzy sekundy, z poziomem błędu,
filtrem tekstu, wstrzymaniem i automatycznym przewijaniem.
Czytnik (alertlog) ma izolowaną usługę i grupę systemd-journal; wykonuje
wyłącznie polecenie journalctl ze stałą nazwą usługi i ograniczoną liczbą
wpisów. Użytkownik procesu bota NIE jest dodany do systemd-journal.
Jednostka zapisuje zredukowaną migawkę w /run/mesh-alert-hub-journal,
dostępną dla grupy alertbot. Logi nie są zwracane przez publiczne API
i nie są publikowane przez Nginx jako pliki statyczne.

    systemctl status mesh-alert-hub-journal --no-pager
    journalctl -u mesh-alert-hub-journal -n 40 --no-pager
    journalctl -u mesh-alert-hub -f

To podgląd odświeżany co 3 s, nie terminal z możliwością wykonywania poleceń.
Historia zależy od retencji journald i ostatnich 250 wpisów; filtrowanie nie
kasuje dziennika. W logach mogą być informacje prywatne. Nie publikuj ich.

## Weryfikacja i źródła

Kod testowano programowo, w tym odrzucanie podszycia się pod bramę, logowanie
z poprawnym sekretem, CSRF, Secure cookie, prywatne API logów, generowanie
konfiguracji Nginx i filtrowanie danych publicznych. Nginx, wydanie certyfikatu
Let's Encrypt, router i urządzenia fizyczne nie zostały uruchomione/testowane
w środowisku użytkownika. Instalator każdorazowo wymaga nginx -t na VM.
Źródła:
- https://letsencrypt.org/2026/03/11/shorter-certs-certbot
- https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability
- https://letsencrypt.org/docs/challenge-types/
- https://packages.debian.org/en/trixie/web/certbot
- https://nginx.org/en/docs/http/ngx_http_ssl_module.html
- https://nginx.org/en/docs/http/ngx_http_limit_req_module.html
