# MeshAlertHub 3.0 – zdalna administracja repeaterami MeshCore

## Aktualizacja Debiana (Proxmox VM)

Rozpakuj ZIP obok starej wersji i użyj istniejącego instalatora. Zaloguj się do
Debiana, nie do hosta Proxmox. Jako root:

```bash
cd /home/operator/MeshAlertHub-v3.0
bash upgrade.sh
systemctl enable --now mesh-alert-hub
systemctl status mesh-alert-hub --no-pager
journalctl -u mesh-alert-hub -n 40 --no-pager
```

Skrypt zachowuje konfigurację, stan bota, historię, 2FA i zapisane ustawienia,
wykonuje kopię zapasową. Nie zmieniaj bramy HTTPS/NAT ani konfiguracji radia.
Odśwież panel (Ctrl+F5 na PC; w aplikacji Android zamknij/otwórz widok).
Aplikacja Android używa tego samego panelu z serwera, nie potrzeba nowego APK.

## Korzystanie

1. Wejdź do panelu po HTTPS i zaloguj się swoim kontem. Przy dostępie publicznym
   obowiązuje dotychczasowe 2FA/certyfikat.
2. Otwórz **Telemetria RPT → Administracja RPT**.
3. Jeżeli nie ma kontaktu, naciśnij Odśwież kontakty lub dodaj go w Kontakty.
4. Wybierz własny repeater (nazwa + początek klucza publicznego).
5. Wpisz jego hasło administratora, nie hasło do WWW, i wybierz **Zaloguj do RPT**.
6. Czekaj na potwierdzenie uprawnień ADMIN. Gość, niepełna odpowiedź i błędny
   identyfikator nie wystarczą. Zależnie od kolejki może to zająć ponad minutę.
7. Najpierw odczytaj wersję i nazwę. Wybierz kolejne parametry.
8. Aby edytować, wybierz parametr i wpisz wartość, potwierdź dokładny RPT.
   Otrzymanie tekstowej odpowiedzi nie oznacza jeszcze zmiany — odczytaj ten
   sam parametr ponownie. Nie ponawiaj w ciemno, gdy odpowiedź nie dotarła.
9. Zakończ lokalną sesję administracyjną, aby przywrócić harmonogram telemetrii.

## Obsługiwane funkcje

| Odczyt | Zmiana |
| --- | --- |
| Wersja firmware, zegar, nazwa, repeat, radio, moc TX, pozycja, interwały ADVERT | Nazwa (ASCII 1–30 znaków), lokalny ADVERT 10–240 min, flood ADVERT 1–24 h |

Zakres edycji to celowo konserwatywne ograniczenie panelu, nie pełne zakresy
firmware. Pozostawiono bez zmian ustawienia częstotliwości, LoRa, mocy, ACL,
haseł, restart i wyłączanie repeatera — nie można przypadkowo stracić dostępu
radiowego. Nie ma dowolnej konsoli CLI ani poleceń powłoki.

## Bezpieczeństwo i ograniczenia

- Tylko autoryzowany panel HTTPS, wyłącznie zapisane repeaterowe kontakty.
- Logowanie ręczne, hasło przechodzi przez istniejący HTTPS i radio MeshCore;
  nie jest zapisywane przez ten moduł w plikach, SQLite ani historii.
- Sesja panelu RPT trwa maksymalnie 10 minut i jest przypisana do sesji
  przeglądarki. Rozłączenie Companion, restart, błąd lub timeout ją unieważnia.
  Wylogowanie kończy lokalne uprawnienie do wysyłania CLI, nie kasuje ACL RPT.
- Jedna operacja RPT naraz, 30 s przerwy po zakończeniu zapytania oraz
  dotychczasowy wspólny odstęp TX; alarmy i wiadomości nadal działają.
  Podczas sesji wstrzymany jest harmonogram i ręczna telemetria, aby nie
  pomieszać odpowiedzi. Interwały telemetrii po zakończeniu pozostają bez zmian.
- Odpowiedź CLI identyfikuje sześciobajtowy prefiks nadawcy, typ CLI i tekst.
  Nie ma niezależnego identyfikatora żądania, spóźniona odpowiedź z tego samego
  węzła może być niejednoznaczna. Moduł odrzuca zbieżne prefiksy znanych
  kontaktów, nie ponawia automatycznie i nie uznaje MSG_SENT za odpowiedź RPT.
- Odpowiedzi zależą od wersji firmware, rzeczywistego zasięgu, konfiguracji
  ACL oraz aktualnego stanu radia. Starszy firmware niepotwierdzający bitu
  administratora nie będzie dopuszczony. Nie przeprowadzono testu RF z
  fizycznym repeaterem; najpierw sprawdź odczyt u siebie.
- Dokumentacja MeshCore: https://github.com/meshcore-dev/MeshCore/wiki/Repeater-&-Room-Server-CLI-Reference
  Biblioteka Python: meshcore 2.3.25 (send_login_sync, send_cmd, CONTACT_MSG_RECV).

## Poprawka v2.27.2

Status odświeża się w tle bez blokowania pola hasła. Wybierz kontakt ręcznie.
Jeśli trwa inne zapytanie, możesz wpisać hasło; przycisk logowania uaktywni się
po zakończeniu operacji i wymaganym odstępie TX. Możesz ręcznie odświeżyć stan.
Zmiana kontaktu lub jego usunięcie czyści hasło, aby nie wysłać go do innego RPT.
