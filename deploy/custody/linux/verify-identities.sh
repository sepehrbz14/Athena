#!/usr/bin/env bash
set -euo pipefail
script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)"
if [[ ${EUID} -ne 0 ]]; then
  echo "run as root to exercise the real provisioned identities" >&2
  exit 2
fi
exec python3 "$script_dir/tests/identity_probe.py" "${1:-/etc/athena-custody/provision.json}"
