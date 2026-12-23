#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ ${EUID} -ne 0 ]]; then
  echo "must run as root" >&2
  exit 2
fi
prepare_only=0
if [[ $# -eq 2 ]]; then
  [[ "$1" == "--prepare-only" ]] || { echo "invalid option" >&2; exit 2; }
  prepare_only=1
  release_input=$2
elif [[ $# -eq 1 ]]; then
  release_input=$1
else
  echo "usage: install-services.sh [--prepare-only] ROOT_OWNED_RELEASE_DIRECTORY" >&2
  exit 2
fi
release_root="$(realpath -e -- "$release_input")"
[[ -d "$release_root" && ! -L "$release_input" ]] || { echo "release root must be a real directory" >&2; exit 2; }
[[ "$(stat -c %u "$release_root")" == 0 ]] || { echo "release root must be root-owned" >&2; exit 2; }
unsafe="$(find "$release_root" -xdev \( -type f -o -type d \) -perm /022 -print -quit)"
[[ -z "$unsafe" ]] || { echo "release contains group/world-writable code or directories" >&2; exit 2; }
non_root="$(find "$release_root" -xdev \( -type f -o -type d \) ! -uid 0 -print -quit)"
[[ -z "$non_root" ]] || { echo "release contains code or directories not owned by root" >&2; exit 2; }
linked="$(find "$release_root" -xdev -type l -print -quit)"
[[ -z "$linked" ]] || { echo "release contains symlinks" >&2; exit 2; }
[[ -f "$release_root/pyproject.toml" && -f "$release_root/crypto_bot/custody_ipc.py" ]] || { echo "release is missing the custody service package" >&2; exit 2; }
config_file=/etc/athena-custody/track-b-broker.env
[[ -f "$config_file" && ! -L "$config_file" ]] || { echo "install the root-owned Track B EnvironmentFile before enabling the unit" >&2; exit 2; }
[[ "$(stat -c %u "$config_file")" == 0 && "$(stat -c %a "$config_file")" == 600 ]] || { echo "EnvironmentFile must be root:root mode 0600" >&2; exit 2; }
ATHENA_CUSTODY_CONFIG=
ATHENA_CUSTODY_CONFIG_SHA256=
while IFS= read -r line || [[ -n "$line" ]]; do
  [[ -z "$line" || "$line" == \#* ]] && continue
  [[ "$line" == *=* ]] || { echo "invalid EnvironmentFile line" >&2; exit 2; }
  key=${line%%=*}
  value=${line#*=}
  [[ "$value" != *[!A-Za-z0-9_./-]* ]] || { echo "unsafe EnvironmentFile value" >&2; exit 2; }
  case "$key" in
    ATHENA_CUSTODY_CONFIG) [[ -z "$ATHENA_CUSTODY_CONFIG" ]] || exit 2; ATHENA_CUSTODY_CONFIG=$value ;;
    ATHENA_CUSTODY_CONFIG_SHA256) [[ -z "$ATHENA_CUSTODY_CONFIG_SHA256" ]] || exit 2; ATHENA_CUSTODY_CONFIG_SHA256=$value ;;
    *) echo "unexpected EnvironmentFile key" >&2; exit 2 ;;
  esac
done < "$config_file"
[[ "$ATHENA_CUSTODY_CONFIG" = /* && "$ATHENA_CUSTODY_CONFIG_SHA256" =~ ^[0-9a-f]{64}$ ]] || { echo "invalid external config pin" >&2; exit 2; }

if [[ -e /opt/athena-custody ]]; then
  [[ -d /opt/athena-custody && ! -L /opt/athena-custody && "$(stat -c %u /opt/athena-custody)" == 0 && "$(stat -c %a /opt/athena-custody)" == 755 ]] || { echo "unsafe existing /opt/athena-custody root" >&2; exit 2; }
else
  install -d -o root -g root -m 0755 /opt/athena-custody
fi
venv=/opt/athena-custody/venv
if [[ -e "$venv" ]]; then
  [[ -d "$venv" && ! -L "$venv" && "$(stat -c %u "$venv")" == 0 ]] || { echo "unsafe existing custody virtualenv" >&2; exit 2; }
else
  python3 -m venv --system-site-packages "$venv"
fi
"$venv/bin/python" -m pip install "$release_root"
site_packages="$("$venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
install -d -o root -g root -m 0755 "$site_packages/schemas"
for schema in "$release_root"/schemas/*.schema.json; do
  install -o root -g root -m 0644 "$schema" "$site_packages/schemas/"
done
[[ -x "$venv/bin/athena-custody-service" ]] || { echo "installed custody service entrypoint is missing" >&2; exit 2; }
install -o root -g root -m 0644 "$release_root/deploy/custody/linux/systemd/athena-custody-track-b.service" /etc/systemd/system/athena-custody-track-b.service
if command -v systemd-analyze >/dev/null; then
  systemd-analyze verify /etc/systemd/system/athena-custody-track-b.service
fi
runuser -u athena-track-b-broker -- env ATHENA_CUSTODY_CONFIG="$ATHENA_CUSTODY_CONFIG" \
  ATHENA_CUSTODY_CONFIG_SHA256="$ATHENA_CUSTODY_CONFIG_SHA256" "$venv/bin/athena-custody-service" check-config
if [[ "$prepare_only" -eq 1 ]]; then
  echo "Track B service package prepared and config verified; unit was not enabled"
  exit 0
fi
command -v systemctl >/dev/null || { echo "systemd is required to enable the service" >&2; exit 2; }
systemctl daemon-reload
systemctl enable --now athena-custody-track-b.service
systemctl is-active --quiet athena-custody-track-b.service
echo "Track B broker installed and active"
