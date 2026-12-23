"""Authenticated Unix-domain IPC for the Track B custody broker.

The kernel-supplied SO_PEERCRED UID is the only caller identity input. Requests
contain no filesystem paths or principal strings. A read authorization opens a
single broker-validated DatasetHandle and subsequent member reads stay on that
connection and are resolved by the handle's manifest.
"""
from __future__ import annotations

import argparse
import base64
try:
    import grp
    import pwd
except ImportError:  # Linux-only service; client API remains importable on Windows.
    grp = None
    pwd = None
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import socket
import stat
import struct
import threading
from typing import Any, Mapping

import jsonschema

from . import data_custody as custody

_MAX_REQUEST = 1_048_576
_MAX_FILE = 64 * 1024 * 1024
_MAX_RESPONSE = _MAX_FILE * 2
_PACKAGE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CONFIG_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "athena_custody_ipc_config.v1.schema.json"
_EXPECTED_IDENTITIES = {
    "athena-track-b-custodian": ("track-b-custodian", frozenset({"admit"})),
    "athena-track-b-research": ("track-b-research", frozenset({"read"})),
}


def _secure_path(path: str | Path, *, exists: bool) -> Path:
    raw = Path(path)
    if not raw.is_absolute() or ".." in raw.parts:
        raise custody.CustodyError("CONFIG_PATH_INVALID", "service paths must be absolute and cannot contain parent traversal")
    current = Path(raw.anchor)
    for part in raw.parts[1:]:
        current = current / part
        try:
            if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
                raise custody.CustodyError("CONFIG_PATH_SYMLINK", "service paths cannot contain symlinks")
        except OSError as exc:
            raise custody.CustodyError("CONFIG_PATH_INVALID", "service path could not be inspected") from exc
    target = raw.resolve(strict=exists)
    if exists and not target.exists():
        raise custody.CustodyError("CONFIG_PATH_MISSING", "required service path is missing")
    return target


def _secure_parent(path: Path) -> None:
    parent = path.parent
    st = parent.stat()
    mode = stat.S_IMODE(st.st_mode)
    sticky_public_temp = st.st_uid == 0 and bool(mode & stat.S_ISVTX)
    if st.st_uid != 0 or (mode & 0o022 and not sticky_public_temp):
        raise custody.CustodyError("CONFIG_PARENT_UNSAFE", "pinned configuration parent must be root-owned and protected from replacement")


def _pinned_root_file(path: Path, expected: str) -> None:
    mode = stat.S_IMODE(path.stat().st_mode)
    if path.stat().st_uid != 0 or mode & 0o022:
        raise custody.CustodyError("CONFIG_OWNERSHIP_INVALID", "pinned configuration inputs must be root-owned and not group/world writable")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected.lower():
        raise custody.CustodyError("CONFIG_HASH_MISMATCH", "pinned configuration input hash does not match")


def load_service_config() -> tuple[dict[str, Any], custody.CustodyBroker, dict[int, tuple[str, frozenset[str]]]]:
    if os.name != "posix" or not hasattr(socket, "SO_PEERCRED"):
        raise custody.CustodyError("PLATFORM_UNSUPPORTED", "custody IPC requires Linux Unix peer credentials")
    config_name = os.environ.get("ATHENA_CUSTODY_CONFIG")
    expected = os.environ.get("ATHENA_CUSTODY_CONFIG_SHA256", "")
    if not config_name or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise custody.CustodyError("CONFIG_PIN_MISSING", "externally pinned service config path and SHA-256 are required")
    config_path = _secure_path(config_name, exists=True)
    _secure_parent(config_path)
    if not config_path.is_file():
        raise custody.CustodyError("CONFIG_INVALID", "service configuration must be a regular file")
    _pinned_root_file(config_path, expected)
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        schema = json.loads(_CONFIG_SCHEMA.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(config)
    except Exception as exc:
        raise custody.CustodyError("CONFIG_INVALID", "pinned service configuration does not match its schema") from exc
    if config["service_id"] != "track-b-broker" or config["schema_version"] != "athena.custody-ipc-config.v1":
        raise custody.CustodyError("CONFIG_SCOPE_INVALID", "only the Track B broker service configuration is supported")
    if pwd.getpwuid(os.geteuid()).pw_name != "athena-track-b-broker":
        raise custody.CustodyError("SERVICE_IDENTITY_INVALID", "broker must run as athena-track-b-broker")
    for item in config["peer_identities"]:
        expected_identity = _EXPECTED_IDENTITIES.get(item["os_username"])
        if expected_identity != (item["principal"], frozenset(item["operations"])):
            raise custody.CustodyError("PEER_POLICY_INVALID", "peer OS identity has an invalid principal or operation set")
        if pwd.getpwuid(item["uid"]).pw_name != item["os_username"]:
            raise custody.CustodyError("PEER_UID_MISMATCH", "configured UID does not resolve to the pinned OS username")
    identities = {item["uid"]: (item["principal"], frozenset(item["operations"])) for item in config["peer_identities"]}
    if len(identities) != len(config["peer_identities"]) or set(identities.values()) != set(_EXPECTED_IDENTITIES.values()):
        raise custody.CustodyError("PEER_POLICY_INVALID", "both distinct Track B OS identities must be configured")
    track_b = _secure_path(config["track_b_root"], exists=True)
    quarantine = _secure_path(config["quarantine_root"], exists=True)
    audit = _secure_path(config["audit_log"], exists=False)
    repository = _secure_path(config["repository_root"], exists=True)
    trust = _secure_path(config["trust_store_path"], exists=True)
    policy_path = _secure_path(config["policy_path"], exists=True)
    if not all(p.is_dir() for p in (track_b, quarantine, repository, audit.parent)):
        raise custody.CustodyError("CONFIG_PATH_INVALID", "root and audit-parent paths must be directories")
    broker_uid = os.geteuid()
    broker_root_stat = track_b.stat()
    if broker_root_stat.st_uid != broker_uid or stat.S_IMODE(broker_root_stat.st_mode) != 0o700:
        raise custody.CustodyError("STORAGE_ACL_INVALID", "Track B root must be broker-owned mode 0700")
    quarantine_stat = quarantine.stat()
    expected_custodian_uid = pwd.getpwnam("athena-track-b-custodian").pw_uid
    expected_quarantine_gid = grp.getgrnam("athena-track-b-quarantine").gr_gid
    if (quarantine_stat.st_uid != expected_custodian_uid or quarantine_stat.st_gid != expected_quarantine_gid
            or stat.S_IMODE(quarantine_stat.st_mode) != 0o750):
        raise custody.CustodyError("QUARANTINE_ACL_INVALID", "quarantine must be custodian-owned, broker-readable, and mode 0750")
    audit_parent_stat = audit.parent.stat()
    if audit_parent_stat.st_uid != broker_uid or stat.S_IMODE(audit_parent_stat.st_mode) != 0o700:
        raise custody.CustodyError("AUDIT_ACL_INVALID", "local audit directory must be broker-owned mode 0700")
    _secure_parent(trust)
    _secure_parent(policy_path)
    _pinned_root_file(trust, config["trust_store_sha256"])
    _pinned_root_file(policy_path, config["policy_sha256"])
    trust_keys = custody.load_trust_store(trust, expected_sha256=config["trust_store_sha256"],
                                          repo_root=repository, custody_roots=(track_b, quarantine))
    policy = custody.load_custody_policy(policy_path, expected_sha256=config["policy_sha256"],
                                         repo_root=repository, custody_roots=(track_b, quarantine))
    if policy.track_b_root_id != config["track_b_root_id"]:
        raise custody.CustodyError("CONFIG_ROOT_ID_MISMATCH", "service configuration and pinned policy disagree")
    broker = custody.CustodyBroker(track_b_root=track_b, audit_log=audit, trust_keys=trust_keys,
                                   policy=policy, repo_root=repository)
    return config, broker, identities


def _peer_uid(conn: socket.socket) -> int:
    raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", raw)
    return uid


def _json_line(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"


def _grant_principal(grant: Any) -> str | None:
    if isinstance(grant, dict) and isinstance(grant.get("payload"), dict):
        principal = grant["payload"].get("principal")
        return principal if isinstance(principal, str) else None
    return None


class CustodyIPCServer:
    """Single Track B service endpoint with OS-authenticated admission/read peers."""

    def __init__(self, *, broker: custody.CustodyBroker, socket_path: str | Path,
                 socket_gid: int, peer_identities: Mapping[int, tuple[str, frozenset[str]]],
                 quarantine_root: str | Path) -> None:
        self.broker = broker
        self.socket_path = _secure_path(socket_path, exists=False)
        self.socket_gid = socket_gid
        self.peer_identities = dict(peer_identities)
        self.quarantine_root = _secure_path(quarantine_root, exists=True)
        self._stop = threading.Event()
        if not self.quarantine_root.is_dir() or not self.broker.track_b_root.is_dir():
            raise custody.CustodyError("CONFIG_PATH_INVALID", "broker and quarantine roots must be directories")

    def serve_forever(self) -> None:
        parent = self.socket_path.parent
        pst = parent.stat()
        if (pst.st_uid != os.geteuid() or pst.st_gid != self.socket_gid
                or stat.S_IMODE(pst.st_mode) != 0o750):
            raise custody.CustodyError("SOCKET_DIRECTORY_UNSAFE", "socket directory must be service-owned mode 0750 with the configured IPC group")
        if self.socket_path.exists() or self.socket_path.is_symlink():
            raise custody.CustodyError("SOCKET_PATH_EXISTS", "refusing to replace an existing socket path")
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            listener.bind(str(self.socket_path))
            os.chown(self.socket_path, os.geteuid(), self.socket_gid)
            os.chmod(self.socket_path, 0o660)
            listener.listen(32)
            listener.settimeout(0.5)
            while not self._stop.is_set():
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    continue
                threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()
        finally:
            listener.close()
            try:
                self.socket_path.unlink()
            except FileNotFoundError:
                pass

    def stop(self) -> None:
        self._stop.set()

    def _serve_client(self, conn: socket.socket) -> None:
        with conn:
            try:
                uid = _peer_uid(conn)
                identity = self.peer_identities.get(uid)
                if identity is None:
                    conn.sendall(_json_line({"ok": False, "code": "PEER_DENIED"}))
                    return
                principal, operations = identity
                handle: custody.DatasetHandle | None = None
                stream = conn.makefile("rb")
                while True:
                    line = stream.readline(_MAX_REQUEST + 1)
                    if not line:
                        return
                    if len(line) > _MAX_REQUEST or not line.endswith(b"\n"):
                        conn.sendall(_json_line({"ok": False, "code": "REQUEST_TOO_LARGE"}))
                        return
                    try:
                        request = json.loads(line)
                        if not isinstance(request, dict):
                            raise ValueError("request must be an object")
                        result, handle = self._dispatch(request, principal, operations, handle)
                        response = _json_line({"ok": True, **result})
                        if len(response) > _MAX_RESPONSE:
                            raise custody.CustodyError("RESPONSE_TOO_LARGE", "requested file exceeds the IPC response limit")
                    except custody.CustodyError as exc:
                        response = _json_line({"ok": False, "code": exc.code})
                    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                        response = _json_line({"ok": False, "code": "REQUEST_INVALID"})
                    except Exception:
                        response = _json_line({"ok": False, "code": "BROKER_FAILURE"})
                    conn.sendall(response)
            except OSError:
                return

    def _dispatch(self, request: Mapping[str, Any], principal: str, operations: frozenset[str],
                  handle: custody.DatasetHandle | None) -> tuple[dict[str, Any], custody.DatasetHandle | None]:
        op = request.get("op")
        if op == "admit":
            if set(request) != {"op", "package_id", "authorization"} or "admit" not in operations or principal != "track-b-custodian":
                raise custody.CustodyError("PEER_OPERATION_DENIED", "OS identity is not permitted to admit packages")
            package_id = request["package_id"]
            if not isinstance(package_id, str) or not _PACKAGE_ID.fullmatch(package_id):
                raise custody.CustodyError("PACKAGE_ID_INVALID", "admission accepts only a safe quarantine package ID")
            grant = request["authorization"]
            if _grant_principal(grant) != principal:
                raise custody.CustodyError("PRINCIPAL_SCOPE_MISMATCH", "signed admission grant must bind the authenticated custodian principal")
            package_root = self.quarantine_root / package_id
            try:
                if package_root.is_symlink() or package_root.resolve(strict=True).parent != self.quarantine_root:
                    raise custody.CustodyError("QUARANTINE_PACKAGE_PATH_INVALID", "quarantine package must be a direct non-symlink child")
            except OSError as exc:
                raise custody.CustodyError("QUARANTINE_PACKAGE_PATH_INVALID", "quarantine package directory is unavailable") from exc
            source = package_root / "manifest.json"
            published = self.broker.admit_track_b(source, grant)
            return {"result": "admitted", "dataset_version": published.name}, handle
        if op == "open":
            if set(request) != {"op", "dataset_id", "authorization", "period_role"} or "read" not in operations or principal != "track-b-research":
                raise custody.CustodyError("PEER_OPERATION_DENIED", "OS identity is not permitted to read packages")
            if handle is not None:
                raise custody.CustodyError("SESSION_ALREADY_OPEN", "one dataset handle is permitted per IPC connection")
            grant = request["authorization"]
            if _grant_principal(grant) != principal:
                raise custody.CustodyError("PRINCIPAL_SCOPE_MISMATCH", "signed read grant must bind the authenticated research principal")
            opened = self.broker.open_dataset(track="track_b", dataset_id=request["dataset_id"],
                                              authorization=grant, period_role=request["period_role"])
            return {"manifest": opened.manifest, "manifest_sha256": opened.manifest_sha256}, opened
        if op == "read":
            if set(request) != {"op", "relative_path"} or "read" not in operations or principal != "track-b-research":
                raise custody.CustodyError("PEER_OPERATION_DENIED", "OS identity is not permitted to read package members")
            if handle is None:
                raise custody.CustodyError("DATASET_HANDLE_REQUIRED", "read requires an opened broker dataset handle")
            relative = request["relative_path"]
            if not isinstance(relative, str) or PurePosixPath(relative).is_absolute() or "\\" in relative or ".." in PurePosixPath(relative).parts:
                raise custody.CustodyError("RELATIVE_PATH_INVALID", "only a manifest-listed relative member may be requested")
            content = handle.read_bytes(relative)
            if len(content) > _MAX_FILE:
                raise custody.CustodyError("RESPONSE_TOO_LARGE", "requested member exceeds the IPC file limit")
            return {"content_base64": base64.b64encode(content).decode("ascii")}, handle
        if op == "close" and set(request) == {"op"}:
            return {"result": "closed"}, None
        raise custody.CustodyError("REQUEST_OPERATION_INVALID", "IPC operation is invalid for this service")


class CustodyIPCClient:
    """No-fallback client for a single authorized broker connection."""

    def __init__(self, socket_path: str | Path, *, timeout: float = 10.0) -> None:
        self.socket_path = str(socket_path)
        self.timeout = timeout
        self._socket: socket.socket | None = None
        self._stream: Any = None
        self.manifest: Mapping[str, Any] | None = None
        self.manifest_sha256: str | None = None

    def __enter__(self) -> "CustodyIPCClient":
        if os.name != "posix":
            raise custody.CustodyError("PLATFORM_UNSUPPORTED", "custody IPC requires Linux Unix sockets")
        try:
            self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._socket.settimeout(self.timeout)
            self._socket.connect(self.socket_path)
            self._stream = self._socket.makefile("rwb")
        except OSError as exc:
            self.close()
            raise custody.CustodyError("BROKER_UNAVAILABLE", "custody broker IPC connection failed; direct-read fallback is prohibited") from exc
        return self

    def _request(self, request: Mapping[str, Any]) -> Mapping[str, Any]:
        if self._socket is None or self._stream is None:
            raise custody.CustodyError("BROKER_UNAVAILABLE", "custody IPC client is not connected")
        try:
            payload = _json_line(request)
            if len(payload) > _MAX_REQUEST:
                raise custody.CustodyError("REQUEST_TOO_LARGE", "IPC request exceeds the protocol limit")
            self._stream.write(payload)
            self._stream.flush()
            line = self._stream.readline(_MAX_RESPONSE + 1)
            if not line or len(line) > _MAX_RESPONSE or not line.endswith(b"\n"):
                raise custody.CustodyError("BROKER_PROTOCOL_FAILURE", "broker response is unavailable or malformed")
            response = json.loads(line)
            if response.get("ok") is not True:
                raise custody.CustodyError(str(response.get("code", "BROKER_FAILURE")), "custody broker rejected the operation")
            return response
        except custody.CustodyError:
            raise
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise custody.CustodyError("BROKER_FAILURE", "custody broker failed; direct-read fallback is prohibited") from exc

    def admit(self, *, package_id: str, authorization: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._request({"op": "admit", "package_id": package_id, "authorization": authorization})

    def open_dataset(self, *, dataset_id: str, authorization: Mapping[str, Any],
                     period_role: str) -> Mapping[str, Any]:
        response = self._request({"op": "open", "dataset_id": dataset_id,
                                  "authorization": authorization, "period_role": period_role})
        self.manifest = response["manifest"]
        self.manifest_sha256 = response["manifest_sha256"]
        return self.manifest

    def read_bytes(self, relative_path: str) -> bytes:
        response = self._request({"op": "read", "relative_path": relative_path})
        try:
            return base64.b64decode(response["content_base64"], validate=True)
        except (KeyError, ValueError) as exc:
            raise custody.CustodyError("BROKER_PROTOCOL_FAILURE", "broker returned invalid file content") from exc

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.close()
            except OSError:
                pass
            self._stream = None
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

    def __exit__(self, *_: Any) -> None:
        self.close()


def service_main() -> int:
    parser = argparse.ArgumentParser(prog="athena-custody-service")
    parser.add_argument("command", choices=("serve", "check-config"))
    args = parser.parse_args()
    try:
        config, broker, identities = load_service_config()
        if args.command == "check-config":
            print("Track B broker configuration and external pins verified")
            return 0
        socket_path = _secure_path(config["socket_path"], exists=False)
        socket_gid = grp.getgrnam(config["socket_group"]).gr_gid
        server = CustodyIPCServer(broker=broker, socket_path=socket_path, socket_gid=socket_gid,
                                  peer_identities=identities, quarantine_root=config["quarantine_root"])
        server.serve_forever()
        return 0
    except Exception as exc:
        print(f"custody service stopped fail-closed: {getattr(exc, 'code', 'SERVICE_FAILURE')}", file=__import__("sys").stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(service_main())
