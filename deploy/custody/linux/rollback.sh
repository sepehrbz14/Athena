#!/usr/bin/env bash
set -euo pipefail
if [[ ${EUID} -ne 0 ]]; then
  echo "rollback inspection or execution requires root" >&2
  exit 2
fi
if [[ $# -eq 1 ]]; then
  [[ "$1" == "--dry-run" ]] || { echo "usage: rollback.sh [--dry-run]" >&2; exit 2; }
elif [[ $# -ne 0 ]]; then
  echo "usage: rollback.sh [--dry-run]" >&2
  exit 2
fi
unit=athena-custody-track-b.service
if [[ $# -eq 1 ]]; then
  echo "dry-run: would disable the broker unit and leave all custody roots, audit records, keys, configs, and backups untouched"
  exit 0
fi
if ! command -v systemctl >/dev/null; then
  echo "systemctl unavailable; refusing to claim rollback" >&2
  exit 2
fi
if systemctl is-enabled --quiet "$unit" 2>/dev/null || systemctl is-active --quiet "$unit" 2>/dev/null; then
  systemctl disable --now "$unit"
fi
unit_path="/etc/systemd/system/$unit"
if [[ -f "$unit_path" && ! -L "$unit_path" ]]; then
  rm -- "$unit_path"
fi
systemctl daemon-reload
echo "broker unit rolled back; custody roots, audit records, configuration, and backups were preserved"
