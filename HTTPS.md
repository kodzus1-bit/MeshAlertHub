# HTTPS w MeshAlertHub Universal v2.19

## Co jest potrzebne?

Debian VM i adres IP, pod którym otwierasz panel (np. 192.168.1.50), OpenSSL
(instalowany razem z botem) oraz możliwość dodania zaufanego certyfikatu CA
na komputerze, telefonie lub tablecie. Nie potrzebujesz domeny, publicznego
adresu IP ani przekierowywania portów w routerze.

W tym wariancie tworzysz własny, lokalny urząd certyfikacji (CA) i podpisany
przez niego certyfikat serwera z adresem IP VM w SAN. TLS szyfruje transmisję,
a zaufana CA pozwala przeglądarce potwierdzić tożsamość serwera. Nie ignoruj
ostrzeżeń certyfikatowych. Jeżeli nie chcesz instalować własnej CA na
klientach, innym rozwiązaniem jest własna domena z publicznie zaufanym
certyfikatem i walidacją DNS (np. reverse proxy). Ten pakiet nie konfiguruje
domen i publicznego ACME; wbudowana kontrola Host oczekuje adresów IP.

## 1. Aktualizacja i przygotowanie

Zainstaluj v2.18 zwykłym bash upgrade.sh i systemctl enable --now mesh-alert-hub.
Domyślnie HTTPS jest wyłączony, aby nie odciąć dotychczasowego dostępu HTTP.
Widok ogólny jest dostępny bez logowania tylko z dozwolonej sieci LAN/VPN.
Zaloguj się dotychczasowym hasłem przez przycisk Zaloguj się.

Na VM jako root (su -):
    
    python3 /opt/mesh-alert-hub/setup_https.py 192.168.1.50

Jeżeli przez VPN używasz innego IP samej VM, podaj także ten adres, np.:

    python3 /opt/mesh-alert-hub/setup_https.py 192.168.1.50 10.8.0.17

Nie wpisuj IP telefonu ani serwera VPN, jeśli nie jest to adres, pod którym
otwierasz panel bota. Certyfikat obejmuje maks. 8 lokalnych adresów IPv4.
Skrypt tworzy /etc/mesh-alert-hub-tls/ca.crt, ca.key, server.crt, server.key.
CA jest ważna 10 lat, certyfikat serwera 365 dni. Istniejąca CA jest zachowywana
przy ponownym uruchomieniu, podpisany certyfikat serwera jest odnawiany.
Klucz CA ma prawa root 0600; klucz serwera root:alertbot 0640.
Nie kopiuj ani nie udostępniaj żadnego pliku .key; klucz CA pozwala podpisywać
certyfikaty zaufane przez klientów i musi być chroniony.

## 2. Zaufaj własnej CA na urządzeniach

Na VM skopiuj WYŁĄCZNIE publiczny certyfikat CA do katalogu operator:
    
    install -o operator -g operator -m 0644 /etc/mesh-alert-hub-tls/ca.crt /home/operator/MeshAlertHub-CA.crt
    openssl x509 -in /etc/mesh-alert-hub-tls/ca.crt -noout -fingerprint -sha256

Pobierz plik MeshAlertHub-CA.crt przez WinSCP (SFTP).
Sprawdź odcisk SHA-256 z konsoli VM, porównując go z odciskiem pobranego
certyfikatu przy użyciu zaufanego narzędzia systemowego (nie zwykłego
SHA-256 pliku PEM). Rób to tylko z własną CA wygenerowaną na Twojej VM.
Dodanie CA do zaufanych oznacza zaufanie certyfikatom przez nią podpisanym.
Na Windows importuj CA do magazynu „Zaufane główne urzędy certyfikacji”
bieżącego użytkownika; w systemach mobilnych wybierz instalację certyfikatu CA
i świadomie włącz zaufanie do własnej CA, jeśli system tego wymaga.
Na iOS/iPadOS po instalacji profilu może być konieczne włączenie pełnego zaufania
w Ustawienia → Ogólne → To urządzenie → Ustawienia zaufania certyfikatów.
Nazwy ekranów Android/Windows i ustawienia przeglądarek zależą od wersji.
Możesz usunąć CA ze swoich urządzeń, jeśli przestaniesz z niej korzystać.

## 3. Uruchom HTTPS

Skrypt zapisał WEB_TLS_ENABLED=1 i ścieżki certyfikatu/klucza
w /etc/mesh-alert-hub-web.env, ale nie restartuje usługi.

    systemctl restart mesh-alert-hub
    journalctl -u mesh-alert-hub -n 40 --no-pager

Wejdź na https://192.168.1.50:8080 (lub użyj aktualnego portu, jeśli zmieniono go
w panelu). Nie używaj HTTP na tym samym porcie po włączeniu TLS.
Panel nie potrzebuje dodatkowego portu ani uprawnień root do nasłuchu na 8080.
Nie uruchamia automatycznego przekierowania HTTP→HTTPS.
W sieci VPN używaj tego samego adresu IP VM lub dodatkowego IP z certyfikatu.
Trasy AllowedIPs i zapory muszą nadal przepuszczać port panelu.
Nie wystawiaj portu w Internecie.

Test na VM bez wyłączania weryfikacji certyfikatu, jeżeli curl jest zainstalowany:

    curl --cacert /etc/mesh-alert-hub-tls/ca.crt https://192.168.1.50:8080/api/public-status

HTTPS używa minimum TLS 1.2 i ciaśniejszych ustawień ciasteczka sesji Secure,
HttpOnly, SameSite=Strict. Wymaga prawidłowej CA i dopasowania IP do certyfikatu.
Błędny certyfikat/klucz wyłącza panel WWW (bot może pracować); brak przejścia
na nieszyfrowany HTTP bez świadomej decyzji operatora. Po zmianie portu w panelu
HTTPS nadal działa na nowym porcie. Zmiana portu nie wymaga nowego certyfikatu.

Uwaga: radio online odtwarza przeglądarka, nie serwer. Po włączeniu HTTPS
strumienie HTTP i playlisty HTTP mogą być blokowane lub automatycznie zmieniane
na HTTPS przez przeglądarkę (mixed content). Preferuj źródła HTTPS; nie
wyłączaj zabezpieczeń przeglądarki. Osadzanie analizatora zależy od jego strony.
To niezależne od LoRa i telemetrii.

## 4. Odnawianie, cofnięcie i wyłączenie widoku ogólnego

Przed wygaśnięciem certyfikatu serwera ponownie wykonaj polecenie z aktualnym IP:

    python3 /opt/mesh-alert-hub/setup_https.py 192.168.1.50
    systemctl restart mesh-alert-hub

CA zostanie zachowana, więc nie trzeba jej ponownie importować, o ile nie
zmieniono ani nie skompromitowano CA. Zrób bezpieczną kopię CA i kluczy
na chronionym nośniku; kopia aktualizatora w /root również obejmuje katalog TLS.
W razie kompromitacji CA usuń jej zaufanie na klientach, utwórz nową CA
i certyfikat oraz wymień zaufanie. Nigdy nie przesyłaj plików kluczy w czacie.

Jeżeli HTTPS nie działa, sprawdź journalctl, prawa do pliku klucza,
ważność certyfikatu, IP SAN, zaufanie CA oraz właściwy port. Nie omijaj
ostrzeżeń przeglądarki. Awaryjne, świadome przywrócenie HTTP na konsoli:

    python3 /opt/mesh-alert-hub/setup_https.py --disable
    systemctl restart mesh-alert-hub

Skrypt poprosi o potwierdzenie TAK. Potem otwórz http://192.168.1.50:8080.
HTTP nie chroni hasła, sesji ani wiadomości; nie używaj go w obcej sieci.

Jeśli chcesz ukryć nawet dane ogólne, ustaw WEB_PUBLIC_STATUS=0 w:
    
    nano /etc/mesh-alert-hub-web.env
    systemctl restart mesh-alert-hub

Widok ogólny i jego API przestaną działać dla niezalogowanych.
Pozostałe ustawienia, hasło, historia i kanały pozostają bez zmian.

## Podstawy techniczne

- Python ssl: https://docs.python.org/3/library/ssl.html
- Let’s Encrypt (lokalne nazwy/domena i lokalne certyfikaty):
  https://letsencrypt.org/docs/certificates-for-localhost/
- Secure cookies: https://developer.mozilla.org/en-US/docs/Web/Security/Practical_implementation_guides/Cookies

Testy programowe obejmują rzeczywiste połączenia TLS po lokalnym loopbacku
z weryfikowaną własną CA, Secure cookies, odmowę HTTP i błędnego Origin,
zmianę portu, blokadę prywatnego API i uszkodzony certyfikat. Nie sprawdzono
instalacji zaufania na fizycznych urządzeniach użytkownika.
