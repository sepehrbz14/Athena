#!/usr/bin/env bash
set -euo pipefail
[[ ${EUID} -eq 0 ]] || { echo "must run as root" >&2; exit 2; }
echo "Rollback is deliberately operator-driven; use backup-restore.md staging steps."
echo "This script will not delete, overwrite, or move any protected package."
