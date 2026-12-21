# MeshAlertHub Android 3.0
Oddzielna, podpisana aplikacja dla Android 7.0+ (API 24), telefony i tablety.
Nowy identyfikator org.meshalert.hub: instaluje się obok starszej aplikacji.
Przy pierwszym uruchomieniu wpisz własny adres HTTPS serwera MeshAlertHub.
Bez zapisanego adresu aplikacja nie łączy się z serwerem. Obsługuje trwałe
cookies WebView, powiększenie, orientację, 2FA, opcjonalny certyfikat
klienta z Android KeyChain i zapamiętaną sesję według limitu serwera.
Nie ma wbudowanego bota, powiadomień push ani pracy offline.
Połączenia TLS wymagają właściwego, zaufanego certyfikatu. Aplikacja ufa
systemowym CA oraz CA samodzielnie zainstalowanym przez użytkownika w Androidzie
(to świadoma decyzja dla lokalnych serwerów); instaluj tylko własne, zweryfikowane
CA, nie omijaj błędów TLS. Nie wprowadzaj adresów HTTP.

Build: standard Android SDK platform 35 / build-tools 35, ECJ 3.39.
Ustaw zmienne opisane w build-cli.sh. Do własnego wydania utwórz własny klucz
podpisu (alias meshalerthub); nie publikuj jego hasła ani pliku klucza.
Gotowy APK podpisano dedykowanym kluczem wydania; nie dołączono klucza.
APK zweryfikowano narzędziem apksigner, testy klas Endpoint/DisplayPolicy
uruchamiane na JVM. Nie sprawdzono fizycznego telefonu w tej sesji.
