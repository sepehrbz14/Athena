#!/usr/bin/env python3
"""Disposable, root-run Linux custody integration acceptance. Synthetic data only."""
from __future__ import annotations

import base64
from datetime import datetime
import grp
import hashlib
import io
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid

REPO = Path(__file__).resolve().parents[4]
DEPLOY = REPO / "deploy" / "custody" / "linux"
TRACK_A_NAME = "athena-track-a"
CUSTODIAN = "athena-track-b-custodian"
BROKER = "athena-track-b-broker"
RESEARCH = "athena-track-b-research"
GENERAL = "athena-general-research"
ADMIN = "athena-custody-admin"


def checked(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"command failed {args!r}: {result.stderr.strip()}\n{result.stdout.strip()}")
    return result


def as_user(user: str, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env_args = ["env"]
    for key, value in (env or {}).items():
        env_args.append(f"{key}={value}")
    return subprocess.run(["runuser", "-u", user, "--", *env_args, *args],
                          text=True, capture_output=True)


def write_json(path: Path, value: object, uid: int, gid: int, mode: int = 0o640) -> bytes:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chown(path, uid, gid)
    os.chmod(path, mode)
    return data


def prepare_release(destination: Path) -> None:
    destination.mkdir(mode=0o755)
    shutil.copy2(REPO / "pyproject.toml", destination / "pyproject.toml")
    shutil.copytree(REPO / "crypto_bot", destination / "crypto_bot",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(REPO / "schemas", destination / "schemas",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    systemd_release = destination / "deploy" / "custody" / "linux" / "systemd"
    systemd_release.mkdir(parents=True)
    shutil.copytree(REPO / "deploy" / "custody" / "linux" / "systemd", systemd_release, dirs_exist_ok=True)
    for item in (destination, *destination.rglob("*")):
        if item.is_dir():
            os.chown(item, 0, 0)
            os.chmod(item, 0o755)
        elif item.is_file():
            os.chown(item, 0, 0)
            os.chmod(item, item.stat().st_mode & ~0o022)


def inventory(root: Path) -> dict[str, str]:
    return {
        item.relative_to(root).as_posix(): hashlib.sha256(item.read_bytes()).hexdigest()
        for item in root.rglob("*") if item.is_file() and not item.is_symlink()
    }


def set_tree_access(root: Path, uid: int, gid: int, directory_mode: int, file_mode: int) -> None:
    for item in (root, *root.rglob("*")):
        os.chown(item, uid, gid)
        os.chmod(item, directory_mode if item.is_dir() else file_mode)


def expected_fail(args: list[str], label: str, *, cwd: Path | None = None,
                  env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, env=env)
    if result.returncode == 0:
        raise RuntimeError(label + " unexpectedly succeeded")
    return result


def main() -> int:
    if os.geteuid() != 0:
        raise SystemExit("run with sudo on disposable Ubuntu CI")
    for user in (TRACK_A_NAME, CUSTODIAN, BROKER, RESEARCH, GENERAL, ADMIN):
        if subprocess.run(["id", user], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            raise RuntimeError("refusing to alter a pre-existing OS identity: " + user)
    groups = (
        "athena-custody-admin", "athena-track-a", "athena-track-b-custodian",
        "athena-track-b-broker", "athena-track-b-research", "athena-general-research",
        "athena-track-b-ipc", "athena-track-b-quarantine",
        "athena-custody-config",
    )
    for group in groups:
        if subprocess.run(["getent", "group", group], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            raise RuntimeError("refusing to alter a pre-existing OS group: " + group)
    if Path("/etc/athena-custody").exists() or Path("/etc/systemd/system/athena-custody-track-b.service").exists() or Path("/opt/athena-custody").exists():
        raise RuntimeError("refusing to overwrite pre-existing custody installation paths")
    config_created = False
    opt_created = False
    unit_created = False
    base = Path(tempfile.mkdtemp(prefix="athena-custody-ci-"))
    os.chmod(base, 0o755)
    backup_parent = Path("/dev/shm") / ("athena-custody-ci-" + uuid.uuid4().hex)
    backup_parent.mkdir(mode=0o755)
    os.chmod(backup_parent, 0o755)
    try:
        try:
            from test_data_custody import DataCustodyTests
        except ImportError as exc:
            raise RuntimeError("tests directory must be on PYTHONPATH for synthetic grant fixtures") from exc
        fixture = DataCustodyTests()
        fixture.setUp()
        try:
            provision_cfg = {
                "repository_root": str(REPO),
                "track_a_root": str(base / "track-a"),
                "track_b_root": str(base / "track-b"),
                "quarantine_root": str(base / "quarantine"),
                "audit_root": str(base / "audit"),
                "backup_root": str(backup_parent / "backup"),
            }
            provision_file = base / "provision.json"
            provision_file.write_text(json.dumps(provision_cfg), encoding="utf-8")
            os.chown(provision_file, 0, 0)
            os.chmod(provision_file, 0o600)
            provision = ["bash", str(DEPLOY / "provision.sh"), str(provision_file)]
            checked(provision)
            checked(provision)
            checked(["bash", str(DEPLOY / "verify-identities.sh"), str(provision_file)])

            bad_cfg = dict(provision_cfg, backup_root=str(base / "same-volume-backup"))
            bad_file = base / "bad-provision.json"
            bad_file.write_text(json.dumps(bad_cfg), encoding="utf-8")
            os.chown(bad_file, 0, 0)
            os.chmod(bad_file, 0o600)
            expected_fail(["bash", str(DEPLOY / "provision.sh"), str(bad_file)], "same-filesystem backup refusal")
            if (base / "same-volume-backup").exists():
                raise RuntimeError("failed preflight created an unsafe backup root")
            checked(["bash", str(DEPLOY / "rollback.sh"), "--dry-run"])
            if not (base / "track-b" / ".athena-custody-root").is_file():
                raise RuntimeError("rollback dry-run changed protected storage")

            release = base / "release"
            prepare_release(release)
            package, manifest, manifest_bytes = fixture._package(start="2027-09-01T00:00:00Z")
            dataset_id = manifest["dataset_id"]
            package_id = "fixture-one"
            quarantine = Path(provision_cfg["quarantine_root"])
            staged = quarantine / package_id
            shutil.copytree(package, staged)
            quarantine_gid = grp.getgrnam("athena-track-b-quarantine").gr_gid
            custodian_uid = pwd.getpwnam(CUSTODIAN).pw_uid
            for item in (staged, *staged.rglob("*")):
                os.chown(item, custodian_uid, quarantine_gid)
                os.chmod(item, 0o750 if item.is_dir() else 0o640)

            config_dir = base / "external-config"
            config_gid = grp.getgrnam("athena-custody-config").gr_gid
            track_b_uid = pwd.getpwnam(BROKER).pw_uid
            policy_json = {
                "schema_version": "athena.data-custody-policy.v1",
                "policy_id": fixture.policy.policy_id,
                "protected_periods": [{
                    "start_utc": row.start_utc.isoformat().replace("+00:00", "Z"),
                    "end_exclusive_utc": row.end_exclusive_utc.isoformat().replace("+00:00", "Z"),
                    "reason": row.reason, "applies_to": row.applies_to,
                } for row in fixture.policy.protected_periods],
                "workflows": {"track_a": fixture.policy.track_a_workflow, "track_b": fixture.policy.track_b_workflow},
                "track_a_root_id": fixture.policy.track_a_root_id,
                "track_b_root_id": fixture.policy.track_b_root_id,
                "track_a_reader_principal": fixture.policy.track_a_reader_principal,
                "track_b_admitter_principal": fixture.policy.track_b_admitter_principal,
                "track_b_reader_principal": fixture.policy.track_b_reader_principal,
            }
            trust_json = {"schema_version": "athena.data-custody-trust-store.v1",
                          "trust_store_id": "synthetic-ci-trust-v1", "keys": {}}
            for key_id, trust_key in fixture.trust.items():
                trust_json["keys"][key_id] = {
                    "public_key_base64": base64.b64encode(trust_key.public_key_bytes).decode("ascii"),
                    "tracks": sorted(trust_key.tracks), "workflows": sorted(trust_key.workflows),
                    "principals": sorted(trust_key.principals),
                }
            policy_path = config_dir / "policy.json"
            trust_path = config_dir / "trust.json"
            policy_bytes = write_json(policy_path, policy_json, 0, config_gid)
            trust_bytes = write_json(trust_path, trust_json, 0, config_gid)
            runtime = base / "runtime"
            runtime.mkdir(mode=0o750)
            os.chown(runtime, track_b_uid, grp.getgrnam("athena-track-b-ipc").gr_gid)
            os.chmod(runtime, 0o750)
            broker_config = {
                "schema_version": "athena.custody-ipc-config.v1", "service_id": "track-b-broker",
                "track_b_root_id": fixture.policy.track_b_root_id,
                "repository_root": str(release), "track_b_root": provision_cfg["track_b_root"],
                "quarantine_root": provision_cfg["quarantine_root"],
                "audit_log": str(Path(provision_cfg["audit_root"]) / "audit.jsonl"),
                "trust_store_path": str(trust_path), "trust_store_sha256": hashlib.sha256(trust_bytes).hexdigest(),
                "policy_path": str(policy_path), "policy_sha256": hashlib.sha256(policy_bytes).hexdigest(),
                "socket_path": str(runtime / "broker.sock"), "socket_group": "athena-track-b-ipc",
                "peer_identities": [
                    {"uid": pwd.getpwnam(CUSTODIAN).pw_uid, "os_username": CUSTODIAN,
                     "principal": "track-b-custodian", "operations": ["admit"]},
                    {"uid": pwd.getpwnam(RESEARCH).pw_uid, "os_username": RESEARCH,
                     "principal": "track-b-research", "operations": ["read"]},
                ],
            }
            system_config = Path("/etc/athena-custody")
            if system_config.exists():
                raise RuntimeError("refusing to overwrite pre-existing /etc/athena-custody in disposable CI")
            system_config.mkdir(mode=0o750)
            config_created = True
            os.chown(system_config, 0, config_gid)
            config_path = system_config / "track-b-broker.json"
            config_bytes = write_json(config_path, broker_config, 0, config_gid)
            env_path = system_config / "track-b-broker.env"
            env_path.write_text(
                "ATHENA_CUSTODY_CONFIG=/etc/athena-custody/track-b-broker.json\n"
                + "ATHENA_CUSTODY_CONFIG_SHA256=" + hashlib.sha256(config_bytes).hexdigest() + "\n",
                encoding="ascii",
            )
            os.chown(env_path, 0, 0)
            os.chmod(env_path, 0o600)

            opt_created = True
            unit_created = True
            checked(["bash", str(DEPLOY / "install-services.sh"), "--prepare-only", str(release)])
            service_exe = Path("/opt/athena-custody/venv/bin/athena-custody-service")
            if not service_exe.is_file() or not os.access(service_exe, os.X_OK):
                raise RuntimeError("systemd ExecStart executable was not installed")
            broker_env = {
                "ATHENA_CUSTODY_CONFIG": str(config_path),
                "ATHENA_CUSTODY_CONFIG_SHA256": hashlib.sha256(config_bytes).hexdigest(),
            }
            missing_config = subprocess.run(
                ["runuser", "-u", BROKER, "--", "env",
                 "ATHENA_CUSTODY_CONFIG=" + str(base / "missing-config.json"),
                 "ATHENA_CUSTODY_CONFIG_SHA256=" + broker_env["ATHENA_CUSTODY_CONFIG_SHA256"],
                 str(service_exe), "check-config"],
                text=True, capture_output=True,
            )
            if missing_config.returncode == 0:
                raise RuntimeError("missing broker configuration did not fail closed")
            checked(["systemd-analyze", "verify", "/etc/systemd/system/athena-custody-track-b.service"])

            grant_admit = fixture._grant(manifest, manifest_bytes)
            grant_path = base / "admit.json"
            grant_path.write_text(json.dumps(grant_admit), encoding="utf-8")
            os.chown(grant_path, 0, 0)
            os.chmod(grant_path, 0o644)
            service = subprocess.Popen(
                ["runuser", "-u", BROKER, "--", "env",
                 f"ATHENA_CUSTODY_CONFIG={config_path}",
                 f"ATHENA_CUSTODY_CONFIG_SHA256={hashlib.sha256(config_bytes).hexdigest()}",
                 str(service_exe), "serve"],
                cwd="/", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
            socket_path = Path(broker_config["socket_path"])
            for _ in range(100):
                if socket_path.exists():
                    break
                if service.poll() is not None:
                    raise RuntimeError("broker service exited before socket became available: " + str(service.stderr.read()))
                time.sleep(0.05)
            if not socket_path.exists():
                raise RuntimeError("broker IPC socket did not become available")
            client_script = base / "client_probe.py"
            shutil.copy2(DEPLOY / "tests" / "client_probe.py", client_script)
            os.chown(client_script, 0, 0)
            os.chmod(client_script, 0o644)
            py = "/opt/athena-custody/venv/bin/python"
            client_env: dict[str, str] = {}
            def client(user: str, action: str, grant: Path, *args: str) -> subprocess.CompletedProcess[str]:
                return as_user(user, py, str(client_script), str(socket_path), action, str(grant), *args,
                               env=client_env)
            service_ready = False
            ready_probe = None
            for _ in range(100):
                ready_probe = client(RESEARCH, "connect", grant_path)
                if ready_probe.returncode == 0:
                    service_ready = True
                    break
                if service.poll() is not None:
                    break
                time.sleep(0.05)
            if not service_ready:
                service_status = f"process_exit={service.poll()}"
                if service.poll() is not None:
                    _service_out, _service_err = service.communicate(timeout=5)
                    service_status += " service_stderr=" + _service_err.strip()
                probe_status = "" if ready_probe is None else ready_probe.stderr.strip()
                raise RuntimeError("broker socket is not accepting an authorized Track B research peer: "
                                   + service_status + " client_stderr=" + probe_status)
            unauthorized_write = client(RESEARCH, "admit", grant_path, package_id)
            if unauthorized_write.returncode == 0 or "PEER_OPERATION_DENIED" not in unauthorized_write.stderr:
                raise RuntimeError("Track B research identity was not denied admission IPC")

            symlink_name = "symlink-package"
            (quarantine / symlink_name).symlink_to(package, target_is_directory=True)
            result = client(CUSTODIAN, "admit", grant_path, symlink_name)
            if result.returncode == 0 or "QUARANTINE_PACKAGE_PATH_INVALID" not in result.stderr:
                raise RuntimeError("symlinked quarantine package was not rejected: " + result.stderr.strip() + " " + result.stdout.strip())
            (quarantine / symlink_name).unlink()
            invalid_grant = json.loads(grant_path.read_text(encoding="utf-8"))
            invalid_grant["payload"]["purpose"] = "tampered synthetic purpose"
            invalid_grant_path = base / "invalid-admit.json"
            invalid_grant_path.write_text(json.dumps(invalid_grant), encoding="utf-8")
            os.chown(invalid_grant_path, 0, 0)
            os.chmod(invalid_grant_path, 0o644)
            rejected_grant = client(CUSTODIAN, "admit", invalid_grant_path, package_id)
            if rejected_grant.returncode == 0 or "AUTHORIZATION_SIGNATURE_INVALID" not in rejected_grant.stderr:
                raise RuntimeError("invalid signed authorization was not rejected by IPC")
            result = client(CUSTODIAN, "admit", grant_path, package_id)
            if result.returncode != 0:
                raise RuntimeError("authorized custodian admission failed: " + result.stderr)
            checked(["bash", str(DEPLOY / "verify-identities.sh"), str(provision_file)])

            backup_root = Path(provision_cfg["backup_root"])
            backup_copy = backup_root / "synthetic-package-copy"
            shutil.copytree(Path(provision_cfg["track_b_root"]) / dataset_id /
                            hashlib.sha256(manifest_bytes).hexdigest(), backup_copy)
            source_object = Path(provision_cfg["track_b_root"]) / dataset_id / hashlib.sha256(manifest_bytes).hexdigest()
            source_inventory = inventory(source_object)
            if inventory(backup_copy) != source_inventory:
                raise RuntimeError("synthetic backup inventory differs from admitted package")
            set_tree_access(backup_copy, pwd.getpwnam(ADMIN).pw_uid, grp.getgrnam(ADMIN).gr_gid,
                            0o700, 0o600)
            if subprocess.run(["runuser", "-u", ADMIN, "--", "cat", str(backup_copy / "manifest.json")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
                raise RuntimeError("backup administrator could not read its synthetic backup")
            for user in (BROKER, RESEARCH, CUSTODIAN, GENERAL, TRACK_A_NAME):
                if subprocess.run(["runuser", "-u", user, "--", "cat", str(backup_copy / "manifest.json")],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                    raise RuntimeError(user + " directly read the protected backup copy")
            restore_root = Path(provision_cfg["track_b_root"]) / (".restore-test-" + uuid.uuid4().hex)
            shutil.copytree(backup_copy, restore_root)
            set_tree_access(restore_root, pwd.getpwnam(BROKER).pw_uid,
                            grp.getgrnam("athena-track-b-broker").gr_gid, 0o500, 0o400)
            if inventory(restore_root) != source_inventory:
                raise RuntimeError("restored synthetic package inventory differs from admitted package")
            if subprocess.run(["runuser", "-u", BROKER, "--", "cat", str(restore_root / "manifest.json")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
                raise RuntimeError("broker could not read integrity-verified synthetic restore")
            if subprocess.run(["runuser", "-u", RESEARCH, "--", "cat", str(restore_root / "manifest.json")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                raise RuntimeError("Track B research directly read restored protected storage")
            shutil.rmtree(restore_root)

            result = client(RESEARCH, "connect", grant_path)
            if result.returncode != 0:
                raise RuntimeError("authorized research socket connection failed")
            for unauthorized_user in (GENERAL, TRACK_A_NAME):
                result = client(unauthorized_user, "connect", grant_path)
                if result.returncode == 0:
                    raise RuntimeError(unauthorized_user + " connected to the protected Track B socket")
            for user in (RESEARCH, CUSTODIAN, GENERAL, TRACK_A_NAME):
                direct = subprocess.run(["runuser", "-u", user, "--", "cat",
                                         str(Path(provision_cfg["track_b_root"]) / ".athena-custody-root")],
                                        text=True, capture_output=True)
                if direct.returncode == 0:
                    raise RuntimeError(user + " directly read Track B protected storage")
            if subprocess.run(["runuser", "-u", BROKER, "--", "cat",
                               str(Path(provision_cfg["track_b_root"]) / ".athena-custody-root")],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
                raise RuntimeError("broker identity could not read Track B storage")

            track_a_package, track_a_manifest, track_a_bytes = fixture._package(track="track_a")
            track_a_grant = fixture._grant(track_a_manifest, track_a_bytes, track="track_a",
                                           operation="read", period_role="track_a_frozen_evaluation")
            track_a_grant_path = base / "track-a-grant.json"
            track_a_grant_path.write_text(json.dumps(track_a_grant), encoding="utf-8")
            os.chown(track_a_grant_path, 0, 0)
            os.chmod(track_a_grant_path, 0o644)
            rejected_track_a = client(RESEARCH, "read", track_a_grant_path,
                                      track_a_manifest["dataset_id"], "normalized/candles_15m.csv")
            if rejected_track_a.returncode == 0 or "PRINCIPAL_SCOPE_MISMATCH" not in rejected_track_a.stderr:
                raise RuntimeError("Track B research could not be separated from synthetic Track A authorization")

            read_grant = fixture._grant(manifest, manifest_bytes, operation="read",
                                        authorization_id="ipc-read-synthetic-0001", period_role="development")
            read_path = base / "read.json"
            read_path.write_text(json.dumps(read_grant), encoding="utf-8")
            os.chown(read_path, 0, 0)
            os.chmod(read_path, 0o644)
            audit_path = Path(broker_config["audit_log"])
            saved_audit = audit_path.read_bytes()
            audit_path.write_bytes(saved_audit + b'{"tampered":true}\n')
            failed = client(RESEARCH, "read", read_path, dataset_id, "normalized/candles_15m.csv")
            if failed.returncode == 0 or "AUDIT_CHAIN_INVALID" not in failed.stderr:
                raise RuntimeError("tampered audit chain did not fail closed")
            audit_path.write_bytes(saved_audit)
            os.chown(audit_path, track_b_uid, grp.getgrnam("athena-track-b-broker").gr_gid)
            os.chmod(audit_path, 0o600)

            os.chmod(provision_cfg["audit_root"], 0o000)
            unavailable = client(RESEARCH, "read", read_path, dataset_id, "normalized/candles_15m.csv")
            os.chmod(provision_cfg["audit_root"], 0o700)
            if unavailable.returncode == 0:
                raise RuntimeError("unavailable audit storage did not fail closed")

            trust_path.write_bytes(b'{"tampered":true}')
            expected_fail(["runuser", "-u", BROKER, "--", "env",
                           f"ATHENA_CUSTODY_CONFIG={config_path}",
                           f"ATHENA_CUSTODY_CONFIG_SHA256={hashlib.sha256(config_bytes).hexdigest()}",
                           str(service_exe), "check-config"], "modified trust store rejection")
            trust_path.write_bytes(trust_bytes)
            os.chown(trust_path, 0, config_gid)
            os.chmod(trust_path, 0o640)

            concurrent_grant = fixture._grant(manifest, manifest_bytes, operation="read",
                                               authorization_id="ipc-read-concurrent-0001", period_role="development")
            concurrent_path = base / "concurrent.json"
            concurrent_path.write_text(json.dumps(concurrent_grant), encoding="utf-8")
            os.chown(concurrent_path, 0, 0)
            os.chmod(concurrent_path, 0o644)
            procs = [subprocess.Popen(["runuser", "-u", RESEARCH, "--", py, str(client_script),
                                       str(socket_path), "read", str(concurrent_path), dataset_id,
                                       "normalized/candles_15m.csv"],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for _ in range(2)]
            outcomes = [proc.communicate(timeout=30) + (proc.returncode,) for proc in procs]
            if sum(code == 0 for _out, _err, code in outcomes) != 1:
                raise RuntimeError("concurrent one-use authorization did not grant exactly one reader")
            if not any("AUTHORIZATION_REUSED" in err for _out, err, _code in outcomes):
                raise RuntimeError("losing concurrent reader did not receive authorization-reused rejection")

            final_grant = fixture._grant(manifest, manifest_bytes, operation="read",
                                         authorization_id="ipc-read-synthetic-0002", period_role="development")
            final_path = base / "final-read.json"
            final_path.write_text(json.dumps(final_grant), encoding="utf-8")
            os.chown(final_path, 0, 0)
            os.chmod(final_path, 0o644)
            result = client(RESEARCH, "read", final_path, dataset_id, "normalized/candles_15m.csv")
            if result.returncode != 0:
                raise RuntimeError("authorized broker read failed after recovery: " + result.stderr)
            actual = base64.b64decode(result.stdout.strip())
            expected_normalized = (package / "normalized" / "candles_15m.csv").read_bytes()
            if actual != expected_normalized:
                raise RuntimeError("IPC response bytes differ from synthetic admitted normalized file")

            missing = subprocess.run([py, str(client_script), str(base / "missing.sock"), "connect", str(grant_path)],
                                     cwd=REPO, env={**os.environ, **client_env}, text=True, capture_output=True)
            if missing.returncode == 0 or "BROKER_UNAVAILABLE" not in missing.stderr:
                raise RuntimeError("unavailable broker did not fail closed without fallback")
            print("disposable Linux custody acceptance passed: real UIDs, directory/file permissions, backup/restore integrity, peer-credential IPC, authorized admission/read, unauthorized-write denial, symlink rejection, missing-config/trust/audit fail-closed, and one-use concurrency")
        finally:
            fixture.tearDown()
    finally:
        if "service" in locals() and service.poll() is None:
            try:
                os.killpg(service.pid, signal.SIGTERM)
                service.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(service.pid, signal.SIGKILL)
                service.wait(timeout=5)
        for user in (TRACK_A_NAME, CUSTODIAN, BROKER, RESEARCH, GENERAL, ADMIN):
            if subprocess.run(["id", user], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                subprocess.run(["userdel", user], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for group in (
            "athena-custody-admin", "athena-track-a", "athena-track-b-custodian",
            "athena-track-b-broker", "athena-track-b-research", "athena-general-research",
            "athena-track-b-ipc", "athena-track-b-quarantine",
            "athena-custody-config",
        ):
            subprocess.run(["groupdel", group], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if config_created and Path("/etc/athena-custody").exists():
            shutil.rmtree("/etc/athena-custody")
        if unit_created and Path("/etc/systemd/system/athena-custody-track-b.service").exists():
            Path("/etc/systemd/system/athena-custody-track-b.service").unlink()
        if opt_created and Path("/opt/athena-custody").exists():
            shutil.rmtree("/opt/athena-custody")
        shutil.rmtree(base, ignore_errors=True)
        shutil.rmtree(backup_parent, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
