# MeshAlertHub v2.26 — wygląd i zapamiętywanie hasła

## Aktualizacja istniejącej instalacji (Debian 13, Proxmox)

Wgraj ZIP do /home/operator i wykonaj w konsoli:

```bash
su -
cd /home/operator
unzip MeshAlertHub-Universal-v2.26.zip
cd MeshAlertHub-Universal-v2.26
bash upgrade.sh
systemctl enable --now mesh-alert-hub
systemctl status mesh-alert-hub --no-pager
```

Aktualizator zachowuje konfigurację, bazę danych, ustawienia wyglądu,
kanały, źródła, hasło, 2FA i certyfikaty. Nie trzeba ponownie aktywować 2FA
ani konfigurować Nginx, MikroTika lub TLS na działającej instalacji v2.25.
Po wdrożeniu odśwież stronę (Ctrl+F5 na PC). Dotychczasowy jasny lub ciemny
motyw pozostaje wybrany; nowe ustawienia domyślnie mają wartości
„automatyczny akcent” i „klasyczny styl”.

## Ustawienia → Wygląd panelu

- Motyw: ciemny, jasny, granatowy, leśny, fioletowy, grafitowy, piaskowy, kontrastowy.
- Akcent: automatyczny wg motywu, miętowy, niebieski, cyjan, bursztynowy, fioletowy, różowy, czerwony.
- Styl: klasyczny, nowoczesny (zaokrąglenia i cienie), kompaktowy (więcej danych na ekranie PC), techniczny (kwadratowe karty, cyfry i nawigacja o stałej szerokości znaków), komfortowy (większe odstępy i elementy).
- Zmiana listy wyboru daje natychmiastowy podgląd. Kliknij **Zapisz wygląd**, aby zmiana była trwała.
- **Przywróć domyślny wygląd** ustawia podgląd ciemnego, klasycznego motywu z automatycznym akcentem; zapisz, jeśli chcesz go zachować.
- Opuszczenie ustawień bez zapisania anuluje podgląd. Nie trzeba restartować bota.
- Wygląd jest globalny: po odświeżeniu lub kolejnym pobraniu stanu zmienia się także strona publiczna oraz ekran logowania. Zapis trwały w web-preferences.json; przeglądarka pamięta lokalnie wyłącznie trzy nazwy wyborów, by ograniczyć migotanie kolorów.
- Stopka pod stroną podaje nazwę MeshAlertHub, datę polską (Europe/Warsaw) i rodzaj widoku. W panelu administracji widoczna jest wersja.

## Logowanie → Zapamiętaj hasło w przeglądarce

Na osobistym, zaufanym telefonie lub komputerze otwórz panel przez zaufane
HTTPS (na przykład https://203.0.113.10, jeśli ten adres i certyfikat wciąż
obowiązują). Wpisz hasło i kod 2FA, zaznacz checkbox zapamiętania hasła,
a następnie zaloguj się i zaakceptuj ewentualną propozycję menedżera haseł.

Hasło nie trafia do localStorage, sessionStorage, dodatkowego pliku ani
do nowego API bota. Jest przekazywane, jak wcześniej, przez formularz HTTPS
do weryfikacji. Po udanym logowaniu, jeśli przeglądarka obsługuje
PasswordCredential, panel prosi jej menedżer haseł o zapis.
W innych przeglądarkach pozostają standardowe pola automatycznego
uzupełniania oraz wbudowana funkcja zapisywania haseł. To przeglądarka
decyduje o zapisie, wyświetleniu pytania i uzupełnianiu; checkbox nie może
wymusić zapisu w każdej przeglądarce. Wyłączenie checkboxa nie usuwa
wcześniejszych zapisów z menedżera haseł.

Nie jest to zapamiętanie sesji ani zaufanego urządzenia. 2FA, wygasanie sesji,
blokady prób oraz certyfikaty działają nadal. Pole „Zapamiętaj to urządzenie
przez 30 dni” dotyczy osobno zaufania 2FA. Kod TOTP nigdy nie jest zapisywany
jako hasło przez nową funkcję. Nie zapisuj hasła na cudzym lub publicznym
urządzeniu; usuń zapis w menedżerze haseł przeglądarki, jeśli nie jest potrzebny.

Przy braku autouzupełniania sprawdź ustawienia menedżera haseł
Chrome/Samsung Internet/Firefox/Safari. Przeglądarka zwykle rozróżnia
adres lokalny i publiczny oraz porty. Nie wyłączaj weryfikacji HTTPS.
