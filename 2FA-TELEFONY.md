# MeshAlertHub Universal v2.25 — 2FA i kody QR w panelu
20.12.2026 · Debian 13 / Proxmox · MeshAlertHub

## 1. Aktualizacja istniejącej instalacji

Wgraj **MeshAlertHub-Universal-v2.25.zip** przez WinSCP (SFTP) do
/home/operator na Debianie. Nie usuwaj działającej instalacji. Wybierz chwilę,
w której można przerwać pracę bota. W terminalu:

```bash
su -
cd /home/operator
unzip MeshAlertHub-Universal-v2.25.zip
cd MeshAlertHub-Universal-v2.25
bash upgrade.sh
systemctl enable --now mesh-alert-hub
python3 /opt/mesh-alert-hub/setup_internet.py activate-2fa
systemctl status mesh-alert-hub --no-pager
nginx -t
```

Jeśli 2FA już działa, activate-2fa nie zmienia klucza ani kodów zapasowych —
odświeża konfigurację Nginx (nowe ścieżki API) oraz restartuje usługę.
Jeśli nie działa, konsola wyświetli QR głównego Authenticatora, poprosi o
kod i pokaże dziesięć kodów odzyskiwania. Postępuj zgodnie z 2FA.md.
Nie używaj reset-2fa podczas zwykłej aktualizacji.
Zachowane zostają dotychczasowe ustawienia, baza SQLite, hasło, kanały i
certyfikat publiczny; upgrade.sh tworzy kopię /root/mesh-alert-hub-backup-*.
Upewnij się, że nie ma błędów; jeżeli są, nie otwieraj dodatkowych portów.
Nie zmieniaj MikroTika — nadal tylko 80/443 z WAN.

## 2. Kolejny telefon z osobnym kluczem QR

1. Na komputerze otwórz https://203.0.113.10 (albo panel LAN po HTTPS).
   Zaloguj się. Nie pomijaj ostrzeżeń o certyfikacie; zaufaj wyłącznie
   zweryfikowanemu własnemu certyfikatowi LAN.
2. Przejdź do Ustawienia → Bezpieczeństwo i urządzenia → Aplikacje
   Authenticator (2FA).
3. Wpisz nazwę telefonu, np. „Galaxy S24”. Wpisz obecne hasło administratora
   oraz aktualny sześciocyfrowy kod z już działającego Authenticatora.
   Jeśli użyto go przed chwilą do logowania, poczekaj na następny.
4. Kliknij „Dodaj telefon · wygeneruj QR”.
5. Na nowym telefonie w Google Authenticator wybierz + i skanowanie QR.
   W Microsoft Authenticator wybierz +, „Inne konto” i skanowanie QR.
   Zeskanuj kod ze strony.
6. Wpisz sześć cyfr **z NOWEGO telefonu** w polu potwierdzenia na stronie
   i kliknij „Potwierdź i aktywuj telefon”.
7. QR zniknie, a telefon pojawi się na liście. Poczekaj na kolejny kod
   i przetestuj logowanie nowym telefonem w prywatnym oknie przeglądarki.
   Nie zamykaj dotychczasowej działającej sesji, dopóki test się nie powiedzie.

Kod QR jest jednorazową konfiguracją, nie przepustką do sesji. Zawiera tajny
klucz TOTP. Nie fotografuj go i nie wysyłaj wiadomością. Jest dostępny tylko
dla sesji, która rozpoczęła dodawanie, przez maksymalnie 5 minut.
Potwierdzenie wymaga prawdziwego kodu z nowego klucza; po anulowaniu lub
wygaśnięciu trzeba wygenerować nowy QR. Po pięciu błędach rejestracji
zostanie anulowana (może wcześniej zadziałać limit prób).
Dodawanie odbywa się przez HTTPS, nie zwykłe HTTP.

Jeśli konfigurujesz aplikację i panel na tym samym telefonie, rozwiń
„Nie możesz zeskanować? Pokaż klucz ręczny” i dodaj konto ręcznie jako
TOTP (czasowe), SHA-1, 6 cyfr, okres 30 sekund. Zsynchronizuj czas
automatycznie na telefonie i Debianie.

## 3. Odwołanie telefonu

Na liście użyj „Odwołaj”, potwierdź bieżącym hasłem i świeżym kodem z
pozostałego aktywnego Authenticatora. Klucz wskazanego telefonu przestaje
działać. Unieważniane są związane z nim sesje, zaufanie i automatycznie
wydane certyfikaty powiązane z tym kluczem. Starsze certyfikaty i zaufanie
niepowiązane z konkretnym kluczem (np. z v2.20) odwołuj oddzielnie przez
listę urządzeń. Ręczne certyfikaty z v2.19 odwołuj w konsoli zgodnie z 2FA.md.
Aby odwołać zgubiony telefon z certyfikatem, sprawdź obie listy.
Każdy dodatkowy Authenticator ma osobny losowy sekret; limit: 10 dodatkowych.
Wymiana głównego klucza nadal odbywa się świadomie w konsoli:

```bash
python3 /opt/mesh-alert-hub/setup_internet.py reset-2fa
```

UWAGA: reset głównego klucza unieważnia także wszystkie dodatkowe
Authenticatory, sesje, automatyczne urządzenia oraz poprzednie kody awaryjne.
Ręcznie dopuszczone certyfikaty v2.19 trzeba odwołać osobno, jeżeli zostały
utracone. Po resecie zarejestruj telefony od początku.

## 4. Bezpieczeństwo i zakres

- Publiczna strona zachowuje dostęp bez logowania do ogólnych informacji.
- Publiczne logowanie: hasło + kod TOTP, jednorazowy kod awaryjny, wcześniej
  zaufana przeglądarka albo dopuszczony certyfikat. LAN zachowuje
  dotychczasowy mechanizm hasła; dodawanie kluczy wymaga również TOTP.
- QR jest generowany lokalnie przez qrencode (instalator go dodaje).
  Nie jest wysyłany do zewnętrznego serwisu QR. Odpowiedzi API są no-store.
- Sekrety dodatkowych kluczy są szyfrowane AES-GCM w SQLite kluczem
  pochodzącym od głównego sekretu. To zabezpiecza przed samym odczytem bazy;
  nie jest ochroną przed przejęciem całego serwera lub konta root.
- Przy odtworzeniu zaszyfrowanej kopii recovery.py celowo usuwa stare
  dodatkowe klucze i zaufane urządzenia, żeby nie przywrócić odwołanego dostępu.
  Wykonaj ponowną aktywację i dodaj telefony od początku.
- Nadal zachowane są dotychczasowe funkcje bota, certyfikaty, kod publicznej
  strony oraz kopia awaryjna (START_TUTAJ.md).
- Nie wystawiaj portu 8080, SSH ani panelu Proxmox do Internetu.
- Przed użyciem sprawdź działanie HTTPS i skanowanie QR rzeczywistym telefonem.
