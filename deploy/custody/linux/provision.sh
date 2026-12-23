#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ ${EUID} -eq 0 ]] || { echo "must run as root on the dedicated VM" >&2; exit 2; }
cfg=${1:-/etc/athena-custody/provision.env}
[[ -f "$cfg" && ! -L "$cfg" ]] || { echo "missing/unsafe config" >&2; exit 2; }
# shellcheck disable=SC1090
source "$cfg"
: "${REPO_ROOT:?}" "${TRACK_A_ROOT:?}" "${TRACK_B_ROOT:?}" "${BACKUP_ROOT:?}"
for p in "$REPO_ROOT" "$TRACK_A_ROOT" "$TRACK_B_ROOT" "$BACKUP_ROOT"; do
  [[ "$p" = /* && "$p" != "/" && ! -L "$p" ]] || { echo "absolute non-symlink roots required" >&2; exit 2; }
done
[[ -d "$REPO_ROOT" ]] || { echo "repository path missing" >&2; exit 2; }
case "$TRACK_A_ROOT/" in "$REPO_ROOT/"*) echo "Track A inside repository" >&2; exit 2;; esac
case "$TRACK_B_ROOT/" in "$REPO_ROOT/"*) echo "Track B inside repository" >&2; exit 2;; esac
[[ "$TRACK_A_ROOT" != "$TRACK_B_ROOT" && "$TRACK_A_ROOT" != "$BACKUP_ROOT" && "$TRACK_B_ROOT" != "$BACKUP_ROOT" ]] || exit 2
command -v setfacl >/dev/null && command -v findmnt >/dev/null || { echo "acl/util-linux required" >&2; exit 2; }
for p in "$TRACK_A_ROOT" "$TRACK_B_ROOT" "$BACKUP_ROOT"; do
 if [[ -e "$p" ]]; then
   [[ -d "$p" ]] || { echo "non-directory root refused: $p" >&2; exit 2; }
   if [[ -n "$(find "$p" -mindepth 1 -maxdepth 1 -print -quit)" && ! -f "$p/.athena-root-marker" ]]; then
     echo "nonempty unmarked root refused: $p" >&2; exit 2
   fi
 fi
done
[[ "$(findmnt -n -o MAJ:MIN -T "$TRACK_A_ROOT")" != "$(findmnt -n -o MAJ:MIN -T "$BACKUP_ROOT")" ]] || { echo "backup must be on a separate filesystem" >&2; exit 2; }
[[ "$(findmnt -n -o MAJ:MIN -T "$TRACK_B_ROOT")" != "$(findmnt -n -o MAJ:MIN -T "$BACKUP_ROOT")" ]] || { echo "backup must be on a separate filesystem" >&2; exit 2; }
groupadd --force athena-custody-admin
groupadd --force athena-track-a
groupadd --force athena-track-b
groupadd --force athena-general-research
ensure_user() {
 local n=$1 g=$2
 if ! id "$n" >/dev/null 2>&1; then useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid "$g" "$n"
 else
   [[ "$(getent passwd "$n" | cut -d: -f7)" = /usr/sbin/nologin ]] || { echo "unexpected shell for $n" >&2; exit 2; }
   usermod --gid "$g" --home /nonexistent "$n"
 fi
}
ensure_user athena-track-a athena-track-a
ensure_user athena-custody-admin athena-custody-admin
ensure_user athena-general-research athena-general-research
ensure_user athena-track-b-custodian athena-track-b
ensure_user athena-track-b-research athena-track-b
install -d -o root -g athena-track-a -m 0550 "$TRACK_A_ROOT"
install -d -o athena-track-b-custodian -g athena-track-b -m 0750 "$TRACK_B_ROOT"
install -d -o root -g athena-custody-admin -m 0750 "$BACKUP_ROOT"
setfacl -b "$TRACK_A_ROOT" "$TRACK_B_ROOT" "$BACKUP_ROOT"
setfacl -m u::r-x,g::r-x,o::--- "$TRACK_A_ROOT"
setfacl -m u::rwx,g::r-x,o::---,u:athena-track-b-research:r-x,m::rwx,d:u::rwx,d:g::r-x,d:u:athena-track-b-research:r-x,d:m::rwx,d:o::--- "$TRACK_B_ROOT"
setfacl -m u::rwx,g::r-x,o::--- "$BACKUP_ROOT"
for pair in "$TRACK_A_ROOT:root:athena-track-a" "$TRACK_B_ROOT:athena-track-b-custodian:athena-track-b" "$BACKUP_ROOT:root:athena-custody-admin"; do
 IFS=: read -r p u g <<< "$pair"; touch "$p/.athena-root-marker"; chown "$u:$g" "$p/.athena-root-marker"; chmod 0440 "$p/.athena-root-marker"
done
echo "root ACLs and identities provisioned; no data copied or replaced"
