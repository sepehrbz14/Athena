"""Immutable, verifiable backup packages for prospective feed capture state.

This module provides package, verification, and restore mechanics. A local
filesystem destination is not evidence of independent administration; a
separately administered remote storage adapter is an operational prerequisite.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
import uuid

from .market_data_feed import AppendOnlyCapture, CaptureIntegrityError, _canonical, _sha

UTC = timezone.utc
BACKUP_SCHEMA = "athena.market_data_capture_backup.v1"
CAPTURE_FILES = ("capture.jsonl", "checkpoint.json")
BACKUP_FILES = (*CAPTURE_FILES, "manifest.json", "manifest.sha256")
_BACKUP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class BackupIntegrityError(RuntimeError):
    """Backup or restore input is incomplete, inconsistent, or corrupted."""


@dataclass(frozen=True, slots=True)
class BackupVerification:
    backup_id: str
    source_identity: str
    created_at_utc: str
    record_count: int
    terminal_hash: str
    capture_sha256: str
    checkpoint_sha256: str


@dataclass(frozen=True, slots=True)
class RestoreVerification:
    backup_id: str
    restored_path: Path
    record_count: int
    terminal_hash: str
    idempotency_keys: tuple[str, ...]
    last_candle_open_utc: str | None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _reject_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        raise BackupIntegrityError(f"{label} may not be a symlink: {path}")


def _read_chain(capture_bytes: bytes) -> tuple[int, str, tuple[str, ...], str | None]:
    previous = "0" * 64
    count = 0
    keys: list[str] = []
    last_candle: str | None = None
    if capture_bytes and not capture_bytes.endswith(b"\n"):
        raise BackupIntegrityError("capture log has a truncated final record")
    for line_number, raw in enumerate(capture_bytes.splitlines(), 1):
        try:
            row = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupIntegrityError(f"invalid capture JSON at line {line_number}") from exc
        if not isinstance(row, dict):
            raise BackupIntegrityError(f"capture record {line_number} is not an object")
        supplied = row.pop("record_hash", None)
        if row.get("sequence") != count + 1 or row.get("previous_hash") != previous \
                or not isinstance(supplied, str) or supplied != _sha(_canonical(row)):
            raise BackupIntegrityError(f"capture chain mismatch at line {line_number}")
        previous = supplied
        count += 1
        if row.get("kind") == "candle":
            payload = row.get("payload")
            if not isinstance(payload, dict) or not isinstance(payload.get("idempotency_key"), str):
                raise BackupIntegrityError(f"candle idempotency identity missing at line {line_number}")
            event = payload.get("event")
            if not isinstance(event, dict) or not isinstance(event.get("candle_open_utc"), str):
                raise BackupIntegrityError(f"candle timestamp missing at line {line_number}")
            keys.append(payload["idempotency_key"])
            last_candle = event["candle_open_utc"]
    if len(keys) != len(set(keys)):
        raise BackupIntegrityError("capture contains duplicate canonical candle keys")
    return count, previous, tuple(keys), last_candle


def _verified_payload(package_path: Path) -> tuple[dict[str, Any], bytes, bytes, int, str, tuple[str, ...], str | None]:
    _reject_symlink(package_path, "package")
    if not package_path.is_dir():
        raise BackupIntegrityError("backup package directory is unavailable")
    expected_names = set(BACKUP_FILES)
    names = {path.name for path in package_path.iterdir()}
    if names != expected_names:
        raise BackupIntegrityError("backup package has missing or unexpected files")
    for name in BACKUP_FILES:
        _reject_symlink(package_path / name, name)
        if not (package_path / name).is_file():
            raise BackupIntegrityError(f"backup member is not a regular file: {name}")
    capture_bytes = (package_path / "capture.jsonl").read_bytes()
    checkpoint_bytes = (package_path / "checkpoint.json").read_bytes()
    manifest_bytes = (package_path / "manifest.json").read_bytes()
    manifest_hash_bytes = (package_path / "manifest.sha256").read_bytes()
    if manifest_hash_bytes != (_sha(manifest_bytes) + "  manifest.json\n").encode("ascii"):
        raise BackupIntegrityError("backup manifest checksum mismatch")
    try:
        manifest = json.loads(manifest_bytes)
        checkpoint = json.loads(checkpoint_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupIntegrityError("backup metadata is malformed") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != BACKUP_SCHEMA:
        raise BackupIntegrityError("unsupported backup manifest")
    if set(manifest) != {"schema_version", "backup_id", "created_at_utc", "source_identity",
                         "record_count", "terminal_hash", "files"}:
        raise BackupIntegrityError("backup manifest has missing or unexpected fields")
    if not isinstance(manifest.get("backup_id"), str) or not _BACKUP_ID_RE.fullmatch(manifest["backup_id"]):
        raise BackupIntegrityError("invalid backup identifier")
    if not isinstance(manifest.get("source_identity"), str) or not manifest["source_identity"].strip():
        raise BackupIntegrityError("missing source identity")
    created_at = manifest.get("created_at_utc")
    if not isinstance(created_at, str) or not created_at.endswith("Z"):
        raise BackupIntegrityError("backup creation time must be UTC")
    try:
        if datetime.fromisoformat(created_at[:-1] + "+00:00").utcoffset() != timezone.utc.utcoffset(None):
            raise ValueError("not UTC")
    except ValueError as exc:
        raise BackupIntegrityError("backup creation time is invalid") from exc
    if not isinstance(checkpoint, dict):
        raise BackupIntegrityError("checkpoint is not an object")
    count, terminal_hash, keys, last_candle = _read_chain(capture_bytes)
    if checkpoint != {"record_count": count, "last_record_hash": terminal_hash, "schema_version": 1}:
        raise BackupIntegrityError("checkpoint does not match the capture chain")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != set(CAPTURE_FILES):
        raise BackupIntegrityError("manifest file inventory is incomplete or unexpected")
    for name, content in (("capture.jsonl", capture_bytes), ("checkpoint.json", checkpoint_bytes)):
        entry = files.get(name)
        if entry != {"bytes": len(content), "sha256": _sha(content)}:
            raise BackupIntegrityError(f"backup file inventory mismatch: {name}")
    if manifest.get("record_count") != count or manifest.get("terminal_hash") != terminal_hash:
        raise BackupIntegrityError("manifest capture summary mismatch")
    return manifest, capture_bytes, checkpoint_bytes, count, terminal_hash, keys, last_candle


def verify_backup(package_path: Path) -> BackupVerification:
    package_path = Path(package_path)
    manifest, capture, checkpoint, count, terminal_hash, _, _ = _verified_payload(package_path)
    if package_path.name != manifest["backup_id"]:
        raise BackupIntegrityError("package directory name does not match backup ID")
    return BackupVerification(manifest["backup_id"], manifest["source_identity"],
                              manifest["created_at_utc"], count, terminal_hash,
                              _sha(capture), _sha(checkpoint))


def incomplete_staging_paths(backup_root: Path) -> tuple[Path, ...]:
    root = Path(backup_root)
    if not root.exists():
        return ()
    _reject_symlink(root, "backup root")
    return tuple(sorted((item for item in root.iterdir() if item.name.startswith(".staging-")
                         and item.is_dir()), key=lambda item: item.name))


def _write_file(path: Path, content: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def create_backup(source_root: Path, backup_root: Path, *, source_identity: str,
                  backup_id: str | None = None, snapshot_attempts: int = 3) -> BackupVerification:
    """Create an immutable verified package; this function cannot prove custody independence."""
    source_root = Path(source_root)
    backup_root = Path(backup_root)
    _reject_symlink(source_root, "source root")
    if not source_root.is_dir():
        raise BackupIntegrityError("capture source directory is unavailable")
    if source_root.resolve() == backup_root.resolve() or source_root.resolve() in backup_root.resolve().parents \
            or backup_root.resolve() in source_root.resolve().parents:
        raise BackupIntegrityError("source and backup roots must not contain one another")
    if not source_identity.strip():
        raise BackupIntegrityError("source identity is required")
    if not isinstance(snapshot_attempts, int) or isinstance(snapshot_attempts, bool) or snapshot_attempts < 1:
        raise ValueError("snapshot_attempts must be a positive integer")
    backup_id = backup_id or uuid.uuid4().hex
    if not _BACKUP_ID_RE.fullmatch(backup_id):
        raise ValueError("invalid backup_id")
    backup_root.mkdir(parents=True, exist_ok=True)
    _reject_symlink(backup_root, "backup root")
    final_path = backup_root / backup_id
    staging_path = backup_root / f".staging-{backup_id}"
    if final_path.exists() or staging_path.exists():
        raise FileExistsError(f"backup ID already exists or has an incomplete attempt: {backup_id}")

    capture_path = source_root / "capture.jsonl"
    checkpoint_path = source_root / "checkpoint.json"
    _reject_symlink(capture_path, "capture log")
    _reject_symlink(checkpoint_path, "checkpoint")
    if not capture_path.is_file() or not checkpoint_path.is_file():
        raise BackupIntegrityError("capture log and checkpoint are both required")

    snapshot: tuple[bytes, bytes, int, str] | None = None
    last_error: Exception | None = None
    for attempt in range(snapshot_attempts):
        try:
            checkpoint_before = checkpoint_path.read_bytes()
            capture_bytes = capture_path.read_bytes()
            checkpoint_after = checkpoint_path.read_bytes()
            if checkpoint_before != checkpoint_after:
                raise BackupIntegrityError("capture changed while snapshot was read")
            count, terminal_hash, _, _ = _read_chain(capture_bytes)
            checkpoint = json.loads(checkpoint_after)
            if checkpoint != {"record_count": count, "last_record_hash": terminal_hash, "schema_version": 1}:
                raise BackupIntegrityError("source checkpoint does not match the capture chain")
            snapshot = capture_bytes, checkpoint_after, count, terminal_hash
            break
        except Exception as exc:
            last_error = exc
            if attempt + 1 < snapshot_attempts:
                time.sleep(0.01)
    if snapshot is None:
        raise BackupIntegrityError("could not acquire a stable verified capture snapshot") from last_error
    capture_bytes, checkpoint_bytes, count, terminal_hash = snapshot
    created_at = _utc_now()
    manifest = {"schema_version": BACKUP_SCHEMA, "backup_id": backup_id,
                "created_at_utc": created_at, "source_identity": source_identity,
                "record_count": count, "terminal_hash": terminal_hash,
                "files": {"capture.jsonl": {"bytes": len(capture_bytes), "sha256": _sha(capture_bytes)},
                          "checkpoint.json": {"bytes": len(checkpoint_bytes), "sha256": _sha(checkpoint_bytes)}}}
    manifest_bytes = _canonical(manifest) + b"\n"
    manifest_hash_bytes = (_sha(manifest_bytes) + "  manifest.json\n").encode("ascii")
    staging_path.mkdir()
    try:
        _write_file(staging_path / "capture.jsonl", capture_bytes)
        _write_file(staging_path / "checkpoint.json", checkpoint_bytes)
        _write_file(staging_path / "manifest.json", manifest_bytes)
        _write_file(staging_path / "manifest.sha256", manifest_hash_bytes)
        _verified_payload(staging_path)
        if final_path.exists():
            raise FileExistsError(f"backup destination appeared during publication: {backup_id}")
        os.replace(staging_path, final_path)
        return verify_backup(final_path)
    except Exception:
        # Preserve the staging directory as evidence. It is never mistaken for
        # a completed backup and a retry with this ID fails closed.
        raise


def restore_backup(package_path: Path, restore_root: Path) -> RestoreVerification:
    """Restore to a new empty path; verify before and after atomic publication."""
    package_path = Path(package_path)
    restore_root = Path(restore_root)
    manifest, capture_bytes, checkpoint_bytes, count, terminal_hash, keys, last_candle = _verified_payload(package_path)
    restore_root.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink(restore_root.parent, "restore parent")
    _reject_symlink(restore_root, "restore path")
    if restore_root.exists():
        raise FileExistsError("restore destination must not already exist")
    stage = restore_root.parent / f".{restore_root.name}.restore-{uuid.uuid4().hex}"
    stage.mkdir()
    try:
        _write_file(stage / "capture.jsonl", capture_bytes)
        _write_file(stage / "checkpoint.json", checkpoint_bytes)
        restored_count, restored_terminal, restored_keys, restored_last = _read_chain(
            (stage / "capture.jsonl").read_bytes())
        restored_checkpoint = json.loads((stage / "checkpoint.json").read_bytes())
        if restored_checkpoint != {"record_count": restored_count,
                                   "last_record_hash": restored_terminal, "schema_version": 1} \
                or (restored_count, restored_terminal, restored_keys, restored_last) != (
                    count, terminal_hash, keys, last_candle):
            raise BackupIntegrityError("restored capture state differs from verified backup")
        os.replace(stage, restore_root)
    except Exception:
        raise
    restored = AppendOnlyCapture(restore_root)
    restored.verify()
    return RestoreVerification(manifest["backup_id"], restore_root, restored.record_count,
                               restored.previous_hash, tuple(sorted(restored.keys)),
                               restored.last_candle_open_utc)
