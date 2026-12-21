W v2.25: 30 s między zapytaniami i interaktywne wykresy — WYKRESY_RPT.md.

# Telemetria RPT — aktualizacja v2.24

## Co zmieniono

- Lista wyboru RPT pochodzi z bieżącej pamięci Companion, a nie z ograniczonej
  listy diagnostycznej odebranych ogłoszeń. Zapisane repeatery (typ 2)
  są dostępne bez oczekiwania na kolejne ogłoszenie i bez ręcznego skanowania.
  Companion, Room i inne typy kontaktów nie są celami telemetrii RPT.
- Po wejściu do zakładki Telemetria RPT panel wyświetla dostępne kontakty
  i automatycznie prosi o aktualizację pełnej listy. Świeży odczyt (z ostatnich
  30 s) nie jest powtarzany, a trwająca operacja jest współdzielona.
- Przycisk **Odśwież kontakty z radia** wymusza odczyt pełnej pamięci.
  Widać liczbę zapisanych RPT, datę ostatniego pełnego odczytu, postęp i wynik.
  Po zakończeniu listy aktualizują się bez przeładowywania strony.
- Nowe ogłoszenia mogą wywołać kolejny lokalny odczyt w tle, nie częściej
  niż co 30 s. Nie jest to automatyczne dodawanie kontaktów ani skan radiowy.
  Samo usłyszenie ogłoszenia nie oznacza zapisu kontaktu w Companion.
- Po dodaniu lub usunięciu kontaktu w zakładce Kontakty listy się synchronizują.
  Usunięty kontakt nie jest dostępny do odpytywania, choć może nadal być
  widoczny jako usłyszane ogłoszenie na mapie. Dane historyczne i harmonogram
  nie są usuwane automatycznie (można wyłączyć harmonogram osobno).
- Zmiana listy pozostawia aktualnie wybrany repeater, o ile nie usunięto go z radia.
  Interwał odpytywania, historia wykresów i zasady ograniczeń TX bez zmian.

## Aktualizacja

Wgraj ZIP do /home/operator przy pomocy WinSCP, a następnie wykonaj:

    su -
    cd /home/operator
    unzip MeshAlertHub-Universal-v2.25.zip
    cd MeshAlertHub-Universal-v2.25
    bash upgrade.sh
    systemctl enable --now mesh-alert-hub

W tej wersji nie zmieniono listy ścieżek publicznej bramy Nginx względem v2.23.
Nie ma potrzeby ponownego ustawiania certyfikatu, 2FA ani przekierowań portów.
Przechodząc bezpośrednio ze starszej wersji (np. v2.22) uaktualnij konfigurację
istniejącej bramy z aktywnym 2FA:
    python3 /opt/mesh-alert-hub/setup_internet.py activate-2fa

Wejdź do panelu i użyj Ctrl+F5, następnie Telemetria RPT.
Jeżeli nie widzisz swojego repeatera, sprawdź zakładkę Kontakty,
dodaj go do pamięci Companion (jeśli masz właściwy pełny klucz publiczny)
i użyj przycisku odświeżania. Nie wysyła on zapytania LoRa, tylko lokalne
polecenie protokołu USB/BLE do Companion. Czas odczytu zależy od liczby
kontaktów i połączenia. Jeśli radio jest nieosiągalne lub lista nie została
potwierdzona, panel wyświetli informację o tym zamiast potwierdzać sukces.

Testy przeprowadzono na symulowanym Companion z biblioteką MeshCore 2.3.25,
bez fizycznego dostępu do Twojego XIAO.
