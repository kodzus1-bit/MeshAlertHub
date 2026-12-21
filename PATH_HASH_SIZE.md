# Path Hash Size — lokalne radio Companion (v2.27.3)

W panelu zalogowanego administratora otwórz **Radio / USB / BLE →
Konfiguracja radia → Ścieżka MeshCore (Path Hash Size)**.

Nie chodzi tu o liczbę bitów ani limit przeskoków. Wybierasz liczbę
bajtów identyfikatora przeskoku, używaną przez Companion w wysyłanych
pakietach (zgodnie z możliwościami firmware).

| Wybór w panelu | Bity | Wartość API MeshCore |
| --- | --- | --- |
| 1 B | 8 | 0 |
| 2 B | 16 | 1 |
| 3 B | 24 | 2 |

Wartość 3 w API jest zarezerwowana; panel jej nie używa.

1. Zaczekaj na pierwszy odczyt DEVICE_INFO (na starcie może potrwać).
2. Sprawdź aktualną wielkość pokazywaną przy ustawieniu i w szczegółach radia.
3. Jeżeli sieć lokalna obsługuje wybraną wielkość, wybierz nową wartość.
4. Kliknij Zapisz wielkość ścieżki i potwierdź.
5. Poczekaj na komunikat "potwierdzono odczytem: 2 B" (lub 1/3 B).
6. Sprawdź z drugim urządzeniem odbiór wiadomości testowej. Jeśli nie działa,
   wróć do poprzedniego ustawienia przez ten sam formularz.

Zakończ aktywną administrację zdalnego RPT lub poczekaj na zakończenie
telemetrii, aby zmienić parametr. Panel nie zmienia ustawień samoczynnie,
nie resetuje radia i nie zmienia kanałów ani częstotliwości. Nie wymusza
zmian w pliku env. Odczyt po reconnect pokazuje faktyczny stan urządzenia.

**Uwaga dotycząca kompatybilności:** większy identyfikator zmniejsza
prawdopodobieństwo kolizji skróconych identyfikatorów, ale zajmuje więcej
miejsca na przeskok, a limit dostępnej długości ścieżki oznacza mniej
możliwych przeskoków. Starsze firmware (1.13 lub wcześniejsze według
dokumentacji MeshCore) może odrzucać wielobajtowe ścieżki. Nie włączaj
wariantów 2/3 B w ciemno na bramie alarmowej. Uzgodnij z lokalnymi RPT.

Jeżeli DEVICE_INFO nie zawiera prawidłowej wartości, panel nie zgaduje,
że jest to 1 B. Blokuje zmianę; sprawdź wersję firmware Companion
(a także repeaterów). Nie aktualizuje firmware. Używa potwierdzonego
API meshcore==2.3.25: send_device_query i set_path_hash_mode(0/1/2).
W przypadku błędu lub rozbieżności ponowny odczyt nie jest przedstawiany
jako sukces. Gdy nie potwierdzono odczytu, sprawdź aktualny stan po
kolejnym odświeżeniu; nie ponawiaj w ciemno. Ta zmiana jest tylko lokalna.

Dokumentacja:
- https://github.com/meshcore-dev/MeshCore/blob/main/docs/companion_protocol.md
- https://github.com/meshcore-dev/MeshCore/blob/main/docs/cli_commands.md
- https://github.com/meshcore-dev/meshcore-ha/blob/main/docs/docs/cli-commands.md
