#!/usr/bin/env bash
# Bootstrap from an explicitly selected, versioned GitHub release.
# Recommended: download the pinned script, inspect, then execute as root.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
main() {
    local repo="" version="v3.0.0" verify_only=0 preview=0 dir base asset
    while (($#)); do
        case "$1" in
            --repo) [[ $# -ge 2 ]] || { echo "Brakuje --repo OWNER/REPO" >&2; return 2; }; repo="$2"; shift 2;;
            --version) [[ $# -ge 2 ]] || return 2; version="$2"; shift 2;;
            --verify-only) verify_only=1; shift;;
            --preview) preview=1; shift;;
            --help|-h) echo "install-online.sh --repo OWNER/REPO [--version v3.0.0] [--verify-only|--preview]"; return 0;;
            *) echo "Nieznana opcja: $1" >&2; return 2;;
        esac
    done
    [[ "$repo" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$ && "${repo#*/}" != "." && "${repo#*/}" != ".." ]] ||
        { echo "Ustaw --repo LOGIN_GITHUB/MeshAlertHub (nie URL)." >&2; return 2; }
    [[ "$version" =~ ^v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$ ]] ||
        { echo "Podaj dokładny tag, np. v3.0.0." >&2; return 2; }
    [[ "$verify_only" == 0 || "$preview" == 0 ]] || { echo "Wybierz tylko jedną opcję." >&2; return 2; }
    if [[ "$verify_only" == 0 && "$preview" == 0 && $EUID -ne 0 ]]; then
        echo "Instalację uruchom jako root (sudo bash install-online.sh …)" >&2; return 1
    fi
    if [[ "$verify_only" == 0 ]] && ! (: </dev/tty) 2>/dev/null; then
        echo "Kreator wymaga terminala SSH (ssh -t)." >&2; return 1
    fi
    command -v curl >/dev/null || { echo "Zainstaluj curl i ca-certificates." >&2; return 1; }
    if ! command -v python3 >/dev/null; then
        if [[ "$verify_only" == 1 || "$preview" == 1 ]]; then echo "Wymagany python3." >&2; return 1; fi
        local answer
        read -r -p "Zainstalować python3 z repozytorium systemu? [t/N] " answer </dev/tty
        [[ "$answer" == t || "$answer" == tak ]] || return 1
        apt-get update && apt-get install -y python3 ca-certificates
    fi
    dir="$(mktemp -d)"
    # Keep directory private, including on interruption. No predictable temporary file.
    CLEANUP_DIR="$dir"; trap 'rm -rf -- "$CLEANUP_DIR"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    asset="MeshAlertHub-${version}.zip"
    base="https://github.com/${repo}/releases/download/${version}"
    echo "Pobieram wydanie $repo / $version (HTTPS)."
    curl -fLSs --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 15 --max-time 120 --max-filesize 104857600 "$base/$asset" -o "$dir/$asset"
    curl -fLSs --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 15 --max-time 45 --max-filesize 65536 "$base/SHA256SUMS.txt" -o "$dir/SHA256SUMS.txt"
    python3 - "$dir" "$version" <<'PY'
import hashlib, pathlib, re, stat, sys, zipfile
d=pathlib.Path(sys.argv[1]); version=sys.argv[2]; name=f"MeshAlertHub-{version}.zip"
archive=d/name
sums=(d/"SHA256SUMS.txt").read_text(encoding="ascii")
matches=[m.group(1).lower() for line in sums.splitlines()
         if (m:=re.fullmatch(r"([0-9a-fA-F]{64}) [ *]"+re.escape(name),line))]
if len(matches)!=1: raise SystemExit("Brak jednoznacznej sumy SHA-256 ZIP.")
if archive.stat().st_size>100*1024*1024: raise SystemExit("Za duże archiwum.")
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
if digest!=matches[0]: raise SystemExit("Niezgodna suma SHA-256 — nic nie uruchomiono.")
# Allow only the expected root and ordinary regular files, no traversal or symlinks.
expected=f"MeshAlertHub-{version}"
with zipfile.ZipFile(archive) as z:
    items=z.infolist()
    if not 1<=len(items)<=5000 or sum(x.file_size for x in items)>200*1024*1024:
        raise SystemExit("Nieprawidłowy rozmiar archiwum.")
    names=set()
    for x in items:
        p=pathlib.PurePosixPath(x.filename); parts=x.filename.rstrip("/").split("/")
        mode=(x.external_attr>>16)&0o170000
        if not parts or parts[0]!=expected or any(k in ("",".","..") for k in parts) or "\\" in x.filename or "\x00" in x.filename or x.filename in names or mode not in (0,stat.S_IFREG,stat.S_IFDIR) or x.flag_bits&1:
            raise SystemExit("Niedozwolony element archiwum.")
        names.add(x.filename)
    if f"{expected}/setup.sh" not in names or f"{expected}/VERSION" not in names:
        raise SystemExit("Niekompletne wydanie.")
    if z.read(f"{expected}/VERSION").decode("ascii").strip()!=version:
        raise SystemExit("Niezgodna wersja w pliku VERSION.")
    if z.testzip() is not None: raise SystemExit("Uszkodzony ZIP.")
    z.extractall(d)
print("SHA-256 i struktura wydania: OK.")
PY
    if [[ "$verify_only" == 1 ]]; then
        echo "Tryb weryfikacji: nic nie zainstalowano."
        return 0
    fi
    local args=()
    if [[ "$preview" == 1 ]]; then args=(--preview); fi
    # The script may be piped, but the menu always reads the controlling terminal.
    bash "$dir/MeshAlertHub-$version/setup.sh" "${args[@]}" </dev/tty
}
main "$@"
