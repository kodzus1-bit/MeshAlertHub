#!/usr/bin/env bash
# Local, interactive new installation; use --preview without root.
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo "Najpierw zainstaluj python3: apt-get install -y python3" >&2
  exit 1
fi
exec python3 ./setup_wizard.py "$@"
