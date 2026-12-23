#!/usr/bin/env python3
"""Exercise real Linux directory and file permissions under provisioned UIDs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

USERS = (
    "athena-track-a", "athena-track-b-custodian", "athena-track-b-broker",
    "athena-track-b-research", "athena-custody-admin", "athena-general-research",
)


def run_as(user: str, root: Path, mode: str) -> subprocess.CompletedProcess[str]:
    script = r"""
import os, pathlib, sys, uuid
root = pathlib.Path(sys.argv[1])
mode = sys.argv[2]
marker = root / '.athena-custody-root'
if mode == 'read':
    marker.read_bytes()
elif mode == 'denied':
    denied = 0
    try:
        os.listdir(root)
    except OSError:
        denied += 1
    try:
        marker.read_bytes()
    except OSError:
        denied += 1
    try:
        with marker.open('ab') as stream:
            stream.write(b'x')
    except OSError:
        denied += 1
    renamed = root / ('.renamed-probe-' + uuid.uuid4().hex)
    try:
        marker.rename(renamed)
        renamed.rename(marker)
    except OSError:
        denied += 1
    try:
        marker.unlink()
        marker.write_text('athena-custody-root:v1:restored-by-probe\\n')
    except OSError:
        denied += 1
    probe = root / ('.permission-probe-' + uuid.uuid4().hex)
    try:
        probe.mkdir()
        (probe / 'file').write_text('x')
        (probe / 'file').unlink()
        probe.rmdir()
    except OSError:
        denied += 1
    if denied != 6:
        raise SystemExit(3)
elif mode == 'read-only':
    os.listdir(root)
    marker.read_bytes()
    denied = 0
    try:
        with marker.open('ab') as stream:
            stream.write(b'x')
    except OSError:
        denied += 1
    try:
        marker.rename(root / ('.renamed-probe-' + uuid.uuid4().hex))
    except OSError:
        denied += 1
    try:
        marker.unlink()
    except OSError:
        denied += 1
    try:
        (root / ('.permission-probe-' + uuid.uuid4().hex)).mkdir()
    except OSError:
        denied += 1
    if denied != 4:
        raise SystemExit(3)
elif mode == 'mutate':
    probe = root / ('.permission-probe-' + uuid.uuid4().hex)
    probe.mkdir(mode=0o700)
    original = probe / 'original'
    original.write_text('before')
    original.write_text('after')
    renamed = probe / 'renamed'
    original.rename(renamed)
    renamed.unlink()
    probe.rmdir()
else:
    raise SystemExit(4)
"""
    return subprocess.run(["runuser", "-u", user, "--", "python3", "-c", script,
                           str(root), mode], text=True, capture_output=True)


def expect(user: str, root: Path, mode: str, allowed: bool) -> None:
    result = run_as(user, root, mode)
    if (result.returncode == 0) != allowed:
        raise RuntimeError(f"permission probe mismatch for {user} {mode} {root}: {result.stderr}")


def main() -> int:
    if os.geteuid() != 0:
        raise SystemExit("run as root to verify actual OS identities")
    config_path = Path(sys.argv[1])
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    roots = {
        "track_a": Path(cfg["track_a_root"]),
        "track_b": Path(cfg["track_b_root"]),
        "quarantine": Path(cfg["quarantine_root"]),
        "backup": Path(cfg["backup_root"]),
    }
    for user in USERS:
        subprocess.run(["id", user], check=True, stdout=subprocess.DEVNULL)
    positives = {
        "athena-track-a": "track_a",
        "athena-track-b-broker": "track_b",
        "athena-track-b-custodian": "quarantine",
        "athena-custody-admin": "backup",
    }
    for user, domain in positives.items():
        expect(user, roots[domain], "read", True)
        expect(user, roots[domain], "mutate", True)
    expect("athena-track-b-broker", roots["quarantine"], "read-only", True)
    denied = {
        "athena-track-a": ("track_b", "quarantine", "backup"),
        "athena-track-b-custodian": ("track_a", "track_b", "backup"),
        "athena-track-b-broker": ("track_a", "backup"),
        "athena-track-b-research": ("track_a", "track_b", "quarantine", "backup"),
        "athena-custody-admin": ("track_a", "track_b", "quarantine"),
        "athena-general-research": ("track_a", "track_b", "quarantine", "backup"),
    }
    for user, domains in denied.items():
        for domain in domains:
            expect(user, roots[domain], "read", False)
            expect(user, roots[domain], "denied", True)
    print("directory traversal, read, create, modification, rename, and delete probes passed under actual Linux identities")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
