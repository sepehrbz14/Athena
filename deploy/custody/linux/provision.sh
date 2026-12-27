#!/usr/bin/env bash
set -euo pipefail
script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)"
if [[ ${EUID} -ne 0 ]]; then
  echo "must run as root on the dedicated Ubuntu host" >&2
  exit 2
fi
exec python3 "$script_dir/provision.py" "${1:-/etc/athena-custody/provision.json}"
