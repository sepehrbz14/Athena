#!/usr/bin/env python3
"""Privileged, idempotent Linux custody identity and storage provisioning."""
from __future__ import annotations

import grp
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys

GROUPS = (
    "athena-custody-admin", "athena-track-a", "athena-track-b-custodian",
    "athena-track-b-broker", "athena-track-b-research", "athena-general-research",
    "athena-track-b-ipc", "athena-track-b-quarantine",
    "athena-custody-config",
)
USERS = {
    "athena-custody-admin": ("athena-custody-admin", ()),
    "athena-track-a": ("athena-track-a", ()),
    "athena-track-b-custodian": ("athena-track-b-custodian", ("athena-track-b-ipc", "athena-track-b-quarantine")),
    "athena-track-b-broker": ("athena-track-b-broker", ("athena-track-b-ipc", "athena-track-b-quarantine", "athena-custody-config")),
    "athena-track-b-research": ("athena-track-b-research", ("athena-track-b-ipc",)),
    "athena-general-research": ("athena-general-research", ()),
}
GROUP_MEMBERS = {
    "athena-custody-admin": set(),
    "athena-track-a": set(),
    "athena-track-b-custodian": set(),
    "athena-track-b-broker": set(),
    "athena-track-b-research": set(),
    "athena-general-research": set(),
    "athena-track-b-ipc": {"athena-track-b-custodian", "athena-track-b-broker", "athena-track-b-research"},
    "athena-track-b-quarantine": {"athena-track-b-custodian", "athena-track-b-broker"},
    "athena-custody-config": {"athena-track-b-broker"},
}
ROOTS = {
    "track_a_root": ("athena-track-a", "athena-track-a", 0o700, "track-a"),
    "track_b_root": ("athena-track-b-broker", "athena-track-b-broker", 0o700, "track-b"),
    "quarantine_root": ("athena-track-b-custodian", "athena-track-b-quarantine", 0o750, "quarantine"),
    "audit_root": ("athena-track-b-broker", "athena-track-b-broker", 0o700, "audit"),
    "backup_root": ("root", "athena-custody-admin", 0o770, "backup"),
}


def fail(message: str) -> None:
    print("custody provisioning refused: " + message, file=sys.stderr)
    raise SystemExit(2)


def run(*args: str) -> None:
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)


def child(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def safe_path(value: str, label: str, *, must_exist: bool, secure_parent: bool = True) -> Path:
    raw = Path(value)
    if not raw.is_absolute() or raw == Path("/") or ".." in raw.parts:
        fail(label + " must be an absolute non-root path without parent traversal")
    current = Path(raw.anchor)
    for part in raw.parts[1:]:
        current /= part
        try:
            st = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode):
            fail(label + " has a symlinked ancestor")
        if current != raw and not stat.S_ISDIR(st.st_mode):
            fail(label + " ancestor is not a directory")
    if must_exist and not raw.exists():
        fail(label + " parent or root is missing")
    canonical = Path(os.path.abspath(raw))
    if canonical.exists() and not canonical.is_dir():
        fail(label + " is not a directory")
    parent = canonical.parent
    if not parent.exists() or not parent.is_dir():
        fail(label + " parent must already exist and be a directory")
    pst = parent.stat()
    if secure_parent and (pst.st_uid != 0 or stat.S_IMODE(pst.st_mode) & 0o022):
        fail(label + " parent must be root-owned and not group/world writable")
    return canonical


def identity(name: str) -> pwd.struct_passwd:
    try:
        return pwd.getpwnam(name)
    except KeyError:
        fail("required OS user is missing: " + name)


def ensure_identities() -> None:
    for group in GROUPS:
        run("groupadd", "--force", group)
    for group in GROUPS:
        record = grp.getgrnam(group)
        allowed_members = GROUP_MEMBERS[group]
        if not set(record.gr_mem) <= allowed_members:
            fail("pre-existing or unexpected supplementary group membership: " + group)
        primary_users = {row.pw_name for row in pwd.getpwall() if row.pw_gid == record.gr_gid}
        allowed_primary = {user for user, (primary, _extra) in USERS.items() if primary == group}
        if not primary_users <= allowed_primary:
            fail("pre-existing or unexpected primary group membership: " + group)
    for user, (primary, supplementary) in USERS.items():
        try:
            record = pwd.getpwnam(user)
        except KeyError:
            run("useradd", "--system", "--no-create-home", "--home-dir", "/nonexistent",
                "--shell", "/usr/sbin/nologin", "--gid", primary, user)
            record = pwd.getpwnam(user)
        if record.pw_shell != "/usr/sbin/nologin" or record.pw_dir != "/nonexistent" or record.pw_gid != grp.getgrnam(primary).gr_gid:
            fail("pre-existing service identity has unexpected primary group, home, or shell: " + user)
        expected = {primary, *supplementary}
        actual = set(subprocess.check_output(["id", "-Gn", user], text=True).split())
        if actual - expected:
            fail("service identity has unexpected supplementary groups: " + user)
        missing = expected - actual
        if missing:
            run("usermod", "-a", "-G", ",".join(sorted(missing)), user)
        actual = set(subprocess.check_output(["id", "-Gn", user], text=True).split())
        if actual != expected:
            fail("service identity group membership differs from policy: " + user)
    for group in GROUPS:
        record = grp.getgrnam(group)
        if set(record.gr_mem) != GROUP_MEMBERS[group]:
            fail("service group membership differs from policy: " + group)
        primary_users = {row.pw_name for row in pwd.getpwall() if row.pw_gid == record.gr_gid}
        allowed_primary = {user for user, (primary, _extra) in USERS.items() if primary == group}
        if primary_users != allowed_primary:
            fail("service primary-group membership differs from policy: " + group)


def provision_root(path: Path, owner_name: str, group_name: str, mode: int, marker_name: str) -> None:
    owner = 0 if owner_name == "root" else identity(owner_name).pw_uid
    group = grp.getgrnam(group_name).gr_gid
    marker = path / ".athena-custody-root"
    expected = f"athena-custody-root:v1:{marker_name}\n"
    if path.exists():
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            fail("existing protected root is not a real directory: " + str(path))
        try:
            content = marker.read_text(encoding="ascii")
        except OSError:
            fail("existing nonempty or unmarked root is refused: " + str(path))
        if content != expected:
            fail("existing root marker does not match domain: " + str(path))
        if st.st_uid != owner or st.st_gid != group or stat.S_IMODE(st.st_mode) != mode:
            fail("existing protected root ownership/mode differs from policy: " + str(path))
        if marker.is_symlink() or not marker.is_file():
            fail("existing root marker is unsafe: " + str(path))
        mst = marker.stat()
        if mst.st_uid != owner or mst.st_gid != group or stat.S_IMODE(mst.st_mode) != 0o440:
            fail("existing root marker ownership/mode differs from policy: " + str(path))
        return
    path.mkdir(mode=mode)
    os.chown(path, owner, group)
    os.chmod(path, mode)
    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o440)
    try:
        os.write(fd, expected.encode("ascii"))
        os.fsync(fd)
        os.fchown(fd, owner, group)
        os.fchmod(fd, 0o440)
    finally:
        os.close(fd)


def main() -> int:
    if os.geteuid() != 0:
        fail("must run as root on the dedicated Linux host")
    if len(sys.argv) != 2:
        fail("usage: provision.py ROOT_OWNED_JSON_CONFIG")
    cfg_path = Path(sys.argv[1])
    if not cfg_path.is_absolute() or cfg_path.is_symlink() or not cfg_path.is_file():
        fail("configuration must be an absolute regular file")
    cfg_stat = cfg_path.stat()
    if cfg_stat.st_uid != 0 or stat.S_IMODE(cfg_stat.st_mode) & 0o077:
        fail("configuration must be root-owned mode 0600 or stricter")
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        fail("configuration must be valid JSON; shell configuration is never executed")
    expected = {"repository_root", *ROOTS}
    if not isinstance(cfg, dict) or set(cfg) != expected or any(not isinstance(v, str) for v in cfg.values()):
        fail("configuration has missing, extra, or invalid fields")
    repository = safe_path(cfg["repository_root"], "repository root", must_exist=True, secure_parent=False)
    if not repository.is_dir():
        fail("repository root is not a directory")
    roots = {name: safe_path(cfg[name], name, must_exist=False) for name in ROOTS}
    ordered = list(roots.items())
    for name, path in ordered:
        if child(path, repository) or child(repository, path):
            fail(name + " overlaps the repository")
    for idx, (name_a, path_a) in enumerate(ordered):
        for name_b, path_b in ordered[idx + 1:]:
            if child(path_a, path_b) or child(path_b, path_a) or path_a == path_b:
                fail(name_a + " and " + name_b + " overlap")
    devices = {name: (path if path.exists() else path.parent).stat().st_dev for name, path in roots.items()}
    for protected in ("track_a_root", "track_b_root", "quarantine_root", "audit_root"):
        if devices["backup_root"] == devices[protected]:
            fail("backup root must be on a different filesystem from " + protected)
    ensure_identities()
    for name, (owner, group, mode, marker) in ROOTS.items():
        provision_root(roots[name], owner, group, mode, marker)
    print("identities and OS roots provisioned; no data copied, overwritten, or deleted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
