#!/usr/bin/env bash
set -euo pipefail
[[ ${EUID} -eq 0 ]] || { echo "run as root to exercise actual identities" >&2; exit 2; }
cfg=${1:-/etc/athena-custody/provision.env}
# shellcheck disable=SC1090
source "$cfg"
runuser -u athena-track-a -- test -r "$TRACK_A_ROOT/.athena-root-marker"
! runuser -u athena-track-b-research -- test -r "$TRACK_A_ROOT/.athena-root-marker"
! runuser -u athena-track-b-custodian -- test -r "$TRACK_A_ROOT/.athena-root-marker"
! runuser -u athena-general-research -- test -r "$TRACK_A_ROOT/.athena-root-marker"
runuser -u athena-track-b-research -- test -r "$TRACK_B_ROOT/.athena-root-marker"
! runuser -u athena-track-a -- test -r "$TRACK_B_ROOT/.athena-root-marker"
! runuser -u athena-general-research -- test -r "$TRACK_B_ROOT/.athena-root-marker"
! runuser -u athena-track-b-research -- test -w "$TRACK_B_ROOT/.athena-root-marker"
! runuser -u athena-track-b-custodian -- test -r "$BACKUP_ROOT/.athena-root-marker"
! runuser -u athena-track-a -- test -r "$BACKUP_ROOT/.athena-root-marker"
! runuser -u athena-track-b-research -- test -r "$BACKUP_ROOT/.athena-root-marker"
echo "actual identity permission checks passed; this checks OS ACLs only, not broker grants or WORM"
