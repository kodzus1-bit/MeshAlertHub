# Publikacja i instalacja z jednego linku — MeshAlertHub 3.0

To są pliki gotowe do publikacji, **nie istnieje jeszcze publiczne repozytorium
utworzone przez ten pakiet**. W przykładach zastąp TWOJ-LOGIN rzeczywistym
loginem GitHub (lub organizacją). Tag wydania: **v3.0.0**. Numer oznacza
silnik 3.0.0 wraz z instalatorem.

## 1. Repozytorium
Na https://github.com/new utwórz repo o nazwie MeshAlertHub (na początek
Private, jeżeli chcesz najpierw sprawdzić zawartość). Nie dodawaj z góry README,
.gitignore ani licencji — te pliki/source są w naszym pakiecie, a licencję
własnego kodu wybierzesz sam. Rozważ MIT, jeśli chcesz udostępnić projekt
jako open source; nie nadano jej automatycznie. Zachowaj licencje bibliotek.

Rozpakuj pakiet i wejdź do katalogu **REPOZYTORIUM/MeshAlertHub**. To jedyny
katalog do importu kodu. **Nie wrzucaj całego dysku serwera, kopii
/var/lib, /etc, certyfikatów ani katalogu z kluczem Android.**

Windows z Git/Git Bash lub Linux:
```bash
git init -b main
git add .
git status
git commit -m "Initial MeshAlertHub 3.0 release"
git remote add origin https://github.com/TWOJ-LOGIN/MeshAlertHub.git
git push -u origin main
```
Zaloguj się zgodnie z mechanizmem GitHub (np. przez
Git Credential Manager lub GitHub CLI). Jeśli Git wymaga tożsamości
commita, ustaw własną nazwę i e-mail GitHub (może być noreply).
Zweryfikuj git status i pliki oczekujące przed wypchnięciem. Nigdy nie
wklejaj hasła, tokenu, prywatnego klucza ani kodu 2FA do publicznego pliku.
GitHub: https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github

Jeśli wolisz interfejs Windows, GitHub Desktop może zaimportować katalog
jako lokalne repozytorium i opublikować go. Przed publikacją wybierz
właściwą widoczność i obejrzyj listę plików. Prywatne repozytorium bez
autoryzacji nie udostępni instalatora osobom trzecim. Dopiero gdy jesteś
gotów, ustaw je na Public.

## 2. Wydanie Releases (nie ZIP wygenerowany automatycznie z przycisku Code)
Na stronie repo kliknij Releases → Draft a new release. Utwórz nowy tag
`v3.0.0` z gałęzi main, nadaj tytuł „MeshAlertHub 3.0 — installer”.
Wybierz i załącz z katalogu **RELEASES** następujące pliki bez zmian nazw:
- MeshAlertHub-v3.0.0.zip (cały program do instalacji)
- SHA256SUMS.txt (musi odpowiadać właśnie temu ZIP)
- MeshAlertHub-Android-v3.0.apk (opcjonalna aplikacja, oddzielny plik)

Opublikuj wydanie. Jeśli GitHub udostępnia opcję immutable releases, warto
ją włączyć dla nowych wydań, aby uniknąć podmiany tagu i plików.
Wydanie jako pre-release jest dobrym wyborem do szerokich testów sprzętu.

**Nie używaj automatycznego Source code (zip) jako assetu instalatora.**
Ma inną nazwę/strukturę, a skrypt sprawdza typ i sumę wydania.
GitHub: https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository

## 3. Instalacja w Debianie/Ubuntu przez SSH
Najpierw podstawowe narzędzia (jeśli nie ma curl lub CA):
```bash
sudo apt-get update
sudo apt-get install -y curl ca-certificates
```
Jedna linia do udostępnienia (zastąp TWOJ-LOGIN, zachowaj tag).
```bash
f=$(mktemp) && curl -fsSL "https://raw.githubusercontent.com/TWOJ-LOGIN/MeshAlertHub/v3.0.0/install-online.sh" -o "$f" && sudo bash "$f" --repo TWOJ-LOGIN/MeshAlertHub; rm -f "$f"
```
Jeśli jesteś już root, użyj bash bez sudo. Wersja dla świadomej instalacji:
najpierw pobierz skrypt, obejrzyj jego treść (np. less), a dopiero później
uruchom go jako root. Nie wyłączaj weryfikacji TLS. Instalator pobiera
ZIP i SHA z dokładnego wydania, sprawdza sumę i strukturę, a potem uruchamia
kreator. SHA z tego samego repo sprawdza integralność, **nie jest podpisem**
niezależnym od GitHub ani gwarancją, że kod jest wolny od złośliwych zmian.
Korzystaj wyłącznie z zaufanego repozytorium i konkretnego tagu.

Test pobierania bez zmiany systemu:
```bash
bash install-online.sh --repo TWOJ-LOGIN/MeshAlertHub --version v3.0.0 --verify-only
```
Podgląd kreatora bez zapisu (nie wymaga roota; wymaga terminala SSH):
```bash
bash install-online.sh --repo TWOJ-LOGIN/MeshAlertHub --preview
```

## 4. Kolejne wydanie
Zaktualizuj VERSION, numer wersji silnika, listę release-files.txt (jeśli
doszły nowe pliki), testy, dokumentację i domyślną wersję bootstrap.
Uruchom z katalogu źródłowego:
```bash
python3 build-release.py dist
```
Wynik: ZIP i SHA256SUMS.txt. Skrypt bierze tylko pliki z jawnego manifestu,
a nie całą zawartość działającego serwera. Opublikuj nowy commit, nowy tag
i nowe wydanie. Nie podmieniaj starego, już opublikowanego ZIP-u pod tą samą
nazwą i tagiem. Osobno dołącz APK, jeśli zmieniła się aplikacja.
Aktualizacje istniejącej instalacji: dotychczasowe upgrade.sh po backupie.
Bootstrap i kreator pierwszej instalacji odmawiają nadpisania istniejącego
programu. Nie są automatycznym mechanizmem aktualizacji.

## 5. Po uruchomieniu
W kreatorze wybierzesz województwo albo pracę bez polskich ostrzeżeń;
opcjonalnie powiaty (czterocyfrowe kody TERYT do zweryfikowania w GUS),
miasta pogodowe (alias i współrzędne), źródła, połączenie USB/BLE/TCP,
nazwę stacji, własne kanały hashtag, politykę i komendy, adres i port HTTPS.
Domyślny tryb DRY_RUN=1. Instalacja programuje jedynie wybrane puste sloty
po osobnej zgodzie; nigdy nie nadpisuje zajętych slotów ani nie nadaje na Public.
Kreator próbuje sprawdzić API, potwierdzić radio i zweryfikować panel przez
HTTPS. Słowo AKTYWUJ jest wymagane, aby wyłączyć DRY_RUN po pozytywnych
testach (dla automatycznych alertów musi też działać API). W przeciwnym razie
pozostaje podgląd. Samo uruchomienie instalatora nie wysyła automatycznie alertów.
Panel tworzy lokalny CA, domyślnie prywatny LAN lub loopback; instalator nie
zmienia konfiguracji IP, routera, firewalla, nie otwiera żadnych portów WAN.
Lokalny panel: HTTPS z zaufanym CA; wprowadź kod konfiguracji i własne hasło
na stronie logowania. Nie upubliczniaj kodu. 2FA publicznej bramy i HTTPS
publiczne to oddzielna konfiguracja opisana w INTERNET.md.
W razie przerwania instalacji nie kasuj danych. Sprawdź log, użyj
START_TUTAJ.md do dokończenia ręcznego i nie uruchamiaj kreatora ponownie
w ciemno (odmówi pracy po wykryciu wcześniejszej instalacji).
