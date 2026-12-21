# MeshAlertHub Universal v2.21 — logowanie z Internetu

> Dla nowych telefonów po aktywacji 2FA korzystaj z panelu. Patrz **2FA-TELEFONY.md**.

## Aktualizacja działającej wersji v2.19 / v2.20 (Debian 13, Proxmox)

Wgraj ZIP do /home/operator. W terminalu Debiana, jako root (su -):

```bash
cd /home/operator
unzip MeshAlertHub-Universal-v2.25.zip
cd MeshAlertHub-Universal-v2.25
bash upgrade.sh
systemctl enable --now mesh-alert-hub
systemctl status mesh-alert-hub --no-pager
```

Instalator zachowuje ustawienia, SQLite, hasło, kanały, CA i certyfikat Let's Encrypt,
timer ACME i dotychczasowe przekierowania. Kopia zapasowa w /root. Nie trzeba
ponawiać zamówienia certyfikatu publicznego. Przed aktywacją 2FA nadal obowiązuje
mTLS + hasło z v2.19. **Nie przekierowuj portu LAN (np. 8080), SSH ani Proxmox.**

Upewnij się, że działają lokalny panel i adres publiczny oraz że masz aktywne hasło
administrator(a). Zainstaluj aplikację Google Authenticator lub Microsoft Authenticator.
Następnie:

```bash
python3 /opt/mesh-alert-hub/setup_internet.py activate-2fa
```

Skrypt instaluje qrencode (jeśli nie ma), pokazuje QR w terminalu, prosi o aktualny
kod, generuje 10 jednorazowych kodów odzyskiwania. Dodaj konto jako „Inne”/TOTP
w aplikacji, zeskanuj QR. Zapisz kody awaryjne offline. **Nigdy nie wklejaj do czatu
QR, klucza TOTP, kodów, hasła ani zawartości plików env.** Jeśli okno jest za małe,
skorzystaj z pokazanego klucza do ręcznego dodania konta (czasowe TOTP, 6 cyfr,
30 sekund). Po potwierdzeniu skrypt restartuje bota i przeładowuje konfigurację
Nginx. Przy pierwszym logowaniu poczekaj na następny kod (ten użyty do aktywacji
nie jest akceptowany ponownie). Jeśli skrypt przerwie się po zapisaniu konfiguracji,
ponów activate-2fa; nie generuje od nowa sekretu.

Sprawdź:
```bash
nginx -t
systemctl status mesh-alert-hub --no-pager
systemctl list-timers mesh-alert-hub-acme.timer --all --no-pager
```

Z telefonu (sieć komórkowa lub poprawnie skonfigurowany WireGuard) otwórz
https://203.0.113.10, na dole kliknij **Zaloguj się**. Adres w instrukcji jest
adresem istniejącego wdrożenia; kod nie jest na sztywno powiązany z nim.
Wejdź na /login z przeglądarki bez certyfikatu. Podaj hasło bota i sześciocyfrowy
kod z aplikacji. Jeśli zaznaczysz „Zapamiętaj”, przeglądarka dostanie
token drugiego czynnika ważny 30 dni (nadal wymaga hasła). Nie zaznaczaj na
cudzym urządzeniu. Certyfikat ręczny v2.19 lub certyfikat automatyczny ważny
i nieodwołany również może być drugim czynnikiem; nie jest wymagany kod,
ale zawsze wymagane jest hasło. W razie problemu z wyborem certyfikatu
zamknij przeglądarkę i spróbuj ponownie.

## Automatyczne wydawanie certyfikatów, bez SSH i WinSCP

Po pierwszym logowaniu kodem 2FA na nowym urządzeniu panel otwiera ustawienia
bezpieczeństwa. W Ustawienia → Bezpieczeństwo i urządzenia wybierz P12 dla
Android/Windows albo profil .mobileconfig dla iOS/iPadOS. Nadaj unikalne hasło
pliku (minimum 12 znaków) i naciśnij „Wydaj i pobierz certyfikat”.
Jeśli od ostatniego potwierdzenia TOTP upłynęło 5 minut, wpisz nowy kod.
Kody nie mogą być użyte powtórnie — zaczekaj na zmianę kodu.
Certyfikat jest generowany automatycznie dla bieżącego urządzenia,
ważny rok, zastępuje poprzedni automatyczny certyfikat urządzenia.
Instalacja to ręczny krok systemowy: Windows → Osobisty/bieżący użytkownik,
Android → VPN/aplikacje, iOS → pobrany profil w Ustawieniach. Profil iOS
nie zawiera hasła ani dodatkowego zaufanego głównego CA; jest niepodpisany,
pobrany z własnego HTTPS. Safari może zapisać go do Plików — otwórz go tam,
jeżeli nie pojawi się informacja o profilu. Nie włączaj pełnego zaufania dla CA.
Przeglądarki nie pozwalają stronie samoczynnie i bez potwierdzenia instalować
tożsamości klienta. Możesz zostać przy haśle i 2FA bez żadnej instalacji certyfikatu.

Użytkownik nieznany/niezalogowany nie ma dostępu do wydawania certyfikatów.
Nie wydajemy certyfikatów na podstawie samego wejścia, hasła, kodu awaryjnego
ani tokenu zapamiętanego urządzenia bez świeżego potwierdzenia TOTP.
Klucz klienta powstaje w prywatnym katalogu tymczasowym i jest usuwany po
wygenerowaniu zaszyfrowanego P12. Nie zapisuj pliku i hasła w chmurze razem.

## Sesje, urządzenia, historia

Ustawienia → Bezpieczeństwo i urządzenia pokazuje aktywne sesje, IP, User-Agent,
ostatnie logowanie, zapamiętanie, certyfikat oraz ostatnie 100 prób logowania
z historii (do 2000 wpisów/90 dni). „Wyloguj i odwołaj” usuwa sesje, token oraz
certyfikat wydany z panelu. Dotychczasowe certyfikaty ręczne odwołujesz dodatkowo
poleceniem `python3 /opt/mesh-alert-hub/setup_internet.py revoke moj-pc`.
Stary ręcznie wydany certyfikat nie jest certyfikatem automatycznym.
Historia i urządzenia dotyczą logowań przez publiczną bramę. LAN/VPN nadal
działa według poprzedniego ACL i hasła. Sesje przeglądarki z Internetu są
odrębne od sesji LAN. Automatyczne wylogowanie po bezczynności ustawiasz
w Ustawieniach (zwykła sesja: 1–720 minut, domyślnie 30; „Pozostań zalogowany”:
1–1440 minut, domyślnie 1440, patrz SESJE.md); maksymalnie odpowiednio
12 i 24 godziny od logowania, restart bota wylogowuje
sesje, ale nie unieważnia zapamiętania urządzenia. Hasło zawsze wymagane przy
nowym logowaniu. Zmiana hasła unieważnia sesje oraz zapamiętane certyfikaty
automatyczne; internetowa zmiana hasła wymaga świeżego TOTP.

Limity prób: 5/min na IP, 20 nieudanych/15 min na IP, 30/min globalnie,
plus dotychczasowe limity Nginx. Limity mogą czasowo zablokować także
prawdziwego właściciela; LAN i root pozostają dostępne. Zaufane urządz. i
certyfikaty są alternatywnymi drugimi czynnikami, TOTP nie chroni przed
wszystkimi atakami phishingowymi. Plik sekretu TOTP jest chroniony praw Unix
(root i grupa alertbot), nie szyfrowany odrębnym HSM. Nie udostępniaj kopii
/var/lib/mesh-alert-hub ani /etc/mesh-alert-hub-device-ca.

## Awaryjny dostęp

Kod odzyskiwania wpisz w pole kodu 2FA. Jest jednokrotny, hasło nadal wymagane.
Kody mają wysoką entropię, przechowujemy tylko skróty. Jeśli utracisz telefon
i kody, użyj lokalnego SSH/root (LAN/WireGuard, nie publiczny SSH):

```bash
python3 /opt/mesh-alert-hub/setup_internet.py reset-2fa
```

Potwierdź RESET, ponownie zeskanuj QR, zachowaj nowe kody. Reset unieważnia
automatyczne sesje, zaufane urządzenia i wydane w panelu certyfikaty
poprzedniego 2FA; ręczne certyfikaty odwołuj oddzielnie. Nie resetuj 2FA
bez konieczności.

## Co się zmieniło w ochronie

W v2.19 Nginx odrzucał wszystkie żądania administracyjne bez certyfikatu.
Po aktywacji v2.20 przekazuje zamknięty zestaw ścieżek do zaplecza przez loopback
i sekret bramy: logowanie z każdego urządzenia jest możliwe, ale wszystkie
dane i akcje administracyjne wymagają sesji uzyskanej hasłem + drugim czynnikiem.
Jest to celowe rozszerzenie powierzchni ataku. Bez 2FA konfiguracja pozostaje
w starym trybie mTLS, a nie w trybie publicznego hasła. Publiczna strona nadal
statyczna; usunięto górny link logowania w LAN i na publicznej stronie.

W przypadku wycofywania wersji **najpierw** przywróć konfigurację Nginx v2.19
lub wyłącz publiczną bramę, potem przywracaj kod i env. Nie zostawiaj Nginx
v2.20 w trybie MFA z kodem v2.19 (starsze zaplecze nie rozumie nowej bramy).
Zapisane kopie zawierają dane wrażliwe i muszą pozostać dostępne tylko root.

## Zakres weryfikacji

Testy programowe w tym pakiecie nie zastępują testu na Twoim Debianie z Nginx,
Certbotem i rzeczywistymi przeglądarkami telefonu. Sprawdź najpierw zwykłe
logowanie (bez certyfikatu), następnie logowanie ze starym certyfikatem,
odwołanie sesji i instalację P12/profilu iOS na własnym urządzeniu.
