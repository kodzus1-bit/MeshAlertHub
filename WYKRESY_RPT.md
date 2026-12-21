# Interaktywne wykresy telemetrii RPT — v2.25

## Co zmieniono

- Na komputerze po najechaniu na kartę wykresu temperatura, napięcie lub
  bateria automatycznie powiększa się (o 20% na większych ekranach;
  mniejsze powiększenie przy węższym oknie). Nie trzeba otwierać osobnej strony.
- Pionowy znacznik podąża za kursorem i przeskakuje do najbliższego
  rzeczywistego pomiaru. Pod wykresem widać datę i godzinę pomiaru
  z sekundami w strefie Europe/Warsaw oraz wartości i jednostki czujników.
  Jeśli kilka czujników było zapisanych w tej samej chwili, widać wszystkie.
- Legenda podaje ostatnią, minimalną i maksymalną wartość w wyświetlanym
  zakresie oraz liczbę próbek. Napięcie jest pokazywane do 3 miejsc po
  przecinku. Nie jest ono przeliczane na zmyślony procent baterii.
- Naciśnięcie wykresu lub przycisku **Powiększ** otwiera duży widok
  szczegółowy z zakresem ostatnich 24 h, 6 h lub 1 h. Na ekranie dotykowym
  można dotykać i przesuwać palcem po powiększonym wykresie w celu wyboru
  pomiaru. Na klawiaturze po ustawieniu fokusu na wykresie strzałki lewo
  i prawo wybierają kolejne próbki. Zamknij lub Esc wraca do panelu.
- Wykresy korzystają z tych samych prawdziwych próbek SQLite z ostatnich 24 h.
  Zmiana zakresu nie zwiększa częstotliwości pomiarów, nie interpoluje i nie
  wykonuje dodatkowych zapytań do repeatera. Puste odcinki oznaczają brak
  danych. Przy rzadkich próbkach znacznik wskazuje najbliższą rzeczywistą
  próbkę, której czas jest wyraźnie opisany.
- Zachowano żądaną zmianę 120 → 30 s dla blokady kolejnych zapytań
  telemetrycznych, ale wspólny odstęp TX (TX_GAP_SECONDS), zakończenie
  aktywnego zapytania i interwały harmonogramu nadal obowiązują.
- Zakładka IPTV, w tym Tvheadend, jest wyłączona zgodnie z wcześniejszą
  prośbą. Radio online pozostaje bez zmian. Zapisanej playlisty nie kasujemy.
  Stary kod IPTV pozostaje w paczce jako archiwalny moduł, nie jest
  udostępniany przez panel.

## Aktualizacja

Prześlij ZIP do /home/operator np. przez WinSCP:

    su -
    cd /home/operator
    unzip MeshAlertHub-Universal-v2.25.zip
    cd MeshAlertHub-Universal-v2.25
    bash upgrade.sh
    systemctl enable --now mesh-alert-hub

Przy aktualizacji v2.24 nie trzeba ponownie konfigurować HTTPS ani 2FA.
Aby dodatkowo odświeżyć reguły Nginx (wycofać stare ścieżki IPTV), jeżeli
masz już skonfigurowaną publiczną bramę z 2FA, możesz wykonać:

    python3 /opt/mesh-alert-hub/setup_internet.py activate-2fa

Nie resetuj 2FA. Nawet przy starej konfiguracji Nginx backend zwraca
404 dla IPTV oraz jego API. Po aktualizacji odśwież przeglądarkę Ctrl+F5
i wejdź w Telemetria RPT. Harmonogram, układ kanałów, ustawienia hasła
i historia zachowują się tak jak w poprzedniej wersji.

Wykonano testy programowe interakcji na danych syntetycznych. Nie
sprawdzano fizycznego Companion ani konkretnych telefonów użytkownika.
