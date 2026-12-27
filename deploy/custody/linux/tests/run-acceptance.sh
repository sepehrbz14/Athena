#!/usr/bin/env bash
set -euo pipefail
script_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)"
repo_root="$(CDPATH='' cd -- "$script_dir/../../../.." && pwd -P)"
for script in "$script_dir/../provision.sh" "$script_dir/../install-services.sh" "$script_dir/../verify-identities.sh" "$script_dir/../rollback.sh" "$script_dir/run-acceptance.sh"; do
  bash -n "$script"
done
if command -v shellcheck >/dev/null; then
  shellcheck "$script_dir/../provision.sh" "$script_dir/../install-services.sh" "$script_dir/../verify-identities.sh" "$script_dir/../rollback.sh" "$script_dir/run-acceptance.sh"
else
  echo "ShellCheck is required for Linux acceptance" >&2
  exit 2
fi
export PYTHONPATH="$repo_root/tests${PYTHONPATH:+:$PYTHONPATH}"
python3 "$script_dir/acceptance.py"
