# Kontakty Companion — v2.22

W panelu po zalogowaniu otwórz **Kontakty → Odczytaj z radia**.
Wynik pochodzi z pełnego odczytu pamięci Companion przez bibliotekę
MeshCore 2.3.25. Pojemność pokazuje się, jeśli urządzenie ją raportuje.
Działa dla Companion USB i Bluetooth; bot musi być połączony i nie może
być w DRY_RUN. Operacja jest kolejkowana, a panel pokazuje postęp.
Nie odłączaj urządzenia przy zapisie. W razie błędu odczytaj listę jeszcze raz.

## Sprzątanie

Wyszukaj nazwę lub pełny klucz, sortuj według nazwy, najstarszego advertu
lub najdłuższej zapisanej trasy, zaznacz maksymalnie 20 kontaktów i kliknij
„Usuń zaznaczone”. Potwierdź operację. Panel po zapisie ponownie odczytuje
pamięć i sprawdza wynik. W razie częściowego błędu nie ponawiaj w ciemno:
odśwież listę i zaznacz pozostałe. Nie usuwaj ważnych RPT bez sprawdzenia.
Usuwanie nie zmienia kluczy kanałów, nie nadaje pakietów do sieci i nie
usuwa węzła z cudzych urządzeń. Automatyczny advert może ponownie dodać
kontakt. Zapisaną trasę traktuj jako informację pomocniczą, nie odległość
ani aktualną liczbę przeskoków ogłoszenia.

## Dodawanie

Wpisz nazwę (do 31 bajtów UTF-8), pełny klucz publiczny 64 znaki HEX,
typ: Companion, Repeater lub Room. Nie wpisuj prywatnego klucza.
Kliknij „Dodaj do radia”; istniejący kontakt nie jest nadpisywany.
Kontakt ręczny początkowo nie ma zapamiętanej trasy ani ostatniego advertu.
W przypadku pełnej pamięci usuń najpierw inne pozycje.
Ręczne dodanie nie gwarantuje fizycznej łączności z tym węzłem.

## Ograniczanie automatycznego dodawania

Jeśli firmware wspiera limit (Companion v1.14.0+ według obsługi protokołu
biblioteki; niektóre buildy mogą się różnić), panel pokaże ustawienie:
- -1: bez limitu
- 0: bezpośrednio
- 1: maksymalnie jeden przeskok
- itd., maksymalnie 63.

Warto spróbować najpierw 1–2 przeskoków. Nie jest to filtr kilometrów; nawet
bezpośredni sygnał może pochodzić z daleka. Zmiana zachowuje pozostałe flagi
automatycznego dodawania i nie usuwa już zapisanych kontaktów. Jeżeli funkcja
jest niewidoczna, firmware jej nie raportuje. Nie zmieniaj firmware w ciemno;
sprawdź instrukcję odpowiedniego wydania dla Twojej płytki.
Wszystkie operacje są lokalnymi komendami do Companion (nie wysyłają
wiadomości LoRa), z ręcznym potwierdzeniem usuwania. Nie wprowadzono
automatycznego kasowania według wieku ani trasy.
