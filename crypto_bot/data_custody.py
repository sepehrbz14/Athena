"""Fail-closed application boundary for separately governed research datasets.

This module does not claim operating-system isolation. A runner that can read a
custody volume directly can bypass Python; deployment must enforce separate OS
identities and storage ACLs. The broker supplies a second, auditable application
gate and deliberately has no data discovery or implicit-root behavior.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import base64
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import threading
import uuid
from typing import Any, Iterator, Mapping

import jsonschema
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


_HERE = Path(__file__).resolve().parents[1]
_MANIFEST_SCHEMA = _HERE / "schemas" / "athena_independent_dataset_manifest.v1.schema.json"
_AUTH_SCHEMA = _HERE / "schemas" / "athena_data_custody_authorization.v1.schema.json"
_POLICY_SCHEMA = _HERE / "schemas" / "athena_data_custody_policy.v1.schema.json"
_TRUST_SCHEMA = _HERE / "schemas" / "athena_data_custody_trust_store.v1.schema.json"
TRACK_A_WORKFLOW = "athena.frozen_volatility_independent_evaluation"
TRACK_B_WORKFLOW = "athena.track_b.independent_intelligence_research"
_HEX_256 = re.compile(r"^[0-9a-f]{64}$")
_AUDIT_LOCKS: dict[str, threading.RLock] = {}
_AUDIT_LOCKS_GUARD = threading.Lock()


class CustodyError(RuntimeError):
    """A custody, integrity, authorization, or access-boundary check failed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class TrustKey:
    public_key_bytes: bytes
    tracks: frozenset[str]
    workflows: frozenset[str]
    principals: frozenset[str]


@dataclass(frozen=True, slots=True)
class ProtectedPeriod:
    start_utc: datetime
    end_exclusive_utc: datetime
    reason: str
    applies_to: str


@dataclass(frozen=True, slots=True)
class CustodyPolicy:
    policy_id: str
    track_a_root_id: str
    track_b_root_id: str
    protected_periods: tuple[ProtectedPeriod, ...]
    track_a_workflow: str = TRACK_A_WORKFLOW
    track_b_workflow: str = TRACK_B_WORKFLOW
    track_a_reader_principal: str = "track-a-evaluation"
    track_b_admitter_principal: str = "track-b-custodian"
    track_b_reader_principal: str = "track-b-research"

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "CustodyPolicy":
        _validate_schema(value, _POLICY_SCHEMA, "custody policy")
        if value["track_a_root_id"] == value["track_b_root_id"]:
            raise CustodyError("POLICY_ROOT_ID_COLLISION", "Track A and Track B must have distinct root IDs")
        periods = tuple(ProtectedPeriod(
            _utc(row["start_utc"], "protected-period start"),
            _utc(row["end_exclusive_utc"], "protected-period end"),
            row["reason"], row["applies_to"],
        ) for row in value["protected_periods"])
        if any(p.start_utc >= p.end_exclusive_utc for p in periods):
            raise CustodyError("POLICY_PERIOD_INVALID", "protected period is empty or reversed")
        return cls(value["policy_id"], value["track_a_root_id"], value["track_b_root_id"], periods,
                   value["workflows"]["track_a"], value["workflows"]["track_b"],
                   value["track_a_reader_principal"], value["track_b_admitter_principal"],
                   value["track_b_reader_principal"])


@dataclass(frozen=True, slots=True)
class DatasetHandle:
    """Verified read capability returned only after a one-use signed grant."""
    root: Path
    manifest: Mapping[str, Any]
    manifest_sha256: str

    def read_bytes(self, relative_path: str) -> bytes:
        path = _safe_child(self.root, relative_path, must_exist=True)
        record = _file_record(self.manifest, relative_path)
        data = _read_regular(path)
        if len(data) != record["bytes"] or sha256_bytes(data) != record["sha256"]:
            raise CustodyError("ADMITTED_FILE_CHANGED", "admitted file no longer matches its manifest")
        return data


def canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CustodyError("JSON_INVALID", "value cannot be encoded as canonical JSON") from exc


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_schema(value: Mapping[str, Any], schema_path: Path, label: str) -> None:
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
        validator.validate(value)
    except Exception as exc:
        raise CustodyError("SCHEMA_INVALID", f"{label} does not match its strict versioned schema") from exc


def load_trust_store(path: str | Path, *, expected_sha256: str, repo_root: str | Path,
                     custody_roots: tuple[str | Path, ...] = ()) -> dict[str, TrustKey]:
    """Load a trust root only when its exact bytes are pinned out of band."""
    target = _no_symlink_components(Path(path), must_exist=True)
    if not target.is_file():
        raise CustodyError("TRUST_STORE_INVALID", "trust store must be a regular file")
    protected = [Path(repo_root).resolve(), *(Path(p).resolve() for p in custody_roots)]
    if any(_same_or_child(target, root) for root in protected):
        raise CustodyError("TRUST_STORE_LOCATION_INVALID", "trust store must be outside repository and custody roots")
    data = _read_regular(target)
    if not _HEX_256.fullmatch(expected_sha256.lower()) or sha256_bytes(data) != expected_sha256.lower():
        raise CustodyError("TRUST_STORE_HASH_MISMATCH", "trust store differs from its externally pinned SHA-256")
    try:
        value = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CustodyError("TRUST_STORE_INVALID", "trust store is not valid UTF-8 JSON") from exc
    _validate_schema(value, _TRUST_SCHEMA, "custody trust store")
    result: dict[str, TrustKey] = {}
    seen_public_keys: set[bytes] = set()
    for key_id, record in value["keys"].items():
        try:
            public = base64.b64decode(record["public_key_base64"], validate=True)
        except ValueError as exc:
            raise CustodyError("TRUST_STORE_INVALID", "trust store contains malformed public key bytes") from exc
        if len(public) != 32:
            raise CustodyError("TRUST_STORE_INVALID", "Ed25519 public key must contain 32 bytes")
        if public in seen_public_keys:
            raise CustodyError("TRUST_STORE_KEY_REUSE", "one public key cannot authorize multiple trust identities")
        seen_public_keys.add(public)
        result[key_id] = TrustKey(public, frozenset(record["tracks"]), frozenset(record["workflows"]),
                                  frozenset(record["principals"]))
    return result


def load_custody_policy(path: str | Path, *, expected_sha256: str,
                        repo_root: str | Path,
                        custody_roots: tuple[str | Path, ...] = ()) -> CustodyPolicy:
    """Load a policy file only when its exact bytes are pinned out of band."""
    target = _no_symlink_components(Path(path), must_exist=True)
    protected = [Path(repo_root).resolve(), *(Path(p).resolve() for p in custody_roots)]
    if not target.is_file() or any(_same_or_child(target, root) for root in protected):
        raise CustodyError("POLICY_LOCATION_INVALID", "custody policy must be a regular file outside repository and custody roots")
    data = _read_regular(target)
    if not _HEX_256.fullmatch(expected_sha256.lower()) or sha256_bytes(data) != expected_sha256.lower():
        raise CustodyError("POLICY_HASH_MISMATCH", "custody policy differs from its externally pinned SHA-256")
    try:
        value = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CustodyError("POLICY_INVALID", "custody policy is not valid UTF-8 JSON") from exc
    return CustodyPolicy.from_mapping(value)


def _utc(value: Any, label: str) -> datetime:
    if not isinstance(value, str):
        raise CustodyError("TIMESTAMP_INVALID", f"{label} must be a timezone-aware ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CustodyError("TIMESTAMP_INVALID", f"{label} is malformed") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise CustodyError("TIMESTAMP_NOT_UTC", f"{label} must explicitly use UTC")
    return parsed.astimezone(timezone.utc)


def _canonical_instrument(manifest: Mapping[str, Any]) -> dict[str, Any]:
    item = manifest["instrument"]
    result = {name: str(item[name]) for name in (
        "venue", "market_type", "symbol", "contract_type", "base_asset", "quote_asset",
        "settlement_asset", "quantity_unit", "spec_source_url", "spec_snapshot_sha256",
    )}
    result["spec_effective_start_utc"] = item.get("spec_effective_start_utc")
    result["spec_effective_end_exclusive_utc"] = item.get("spec_effective_end_exclusive_utc")
    return result


def _manifest_interval(manifest: Mapping[str, Any]) -> tuple[datetime, datetime]:
    coverage = manifest["coverage"]
    start = _utc(coverage["start_inclusive_utc"], "coverage start")
    end = _utc(coverage["end_exclusive_utc"], "coverage end")
    if start >= end:
        raise CustodyError("COVERAGE_INVALID", "coverage interval is empty or reversed")
    return start, end


def _no_symlink_components(path: Path, *, must_exist: bool) -> Path:
    absolute = Path(os.path.abspath(os.fspath(path.expanduser())))
    try:
        # A caller may use a system-provided temp path whose parent is a
        # sandbox junction. Reject a linked leaf; canonicalize its ancestors.
        if absolute.is_symlink() or (hasattr(absolute, "is_junction") and absolute.is_junction()):
            raise CustodyError("SYMLINK_REJECTED", "custody path leaf is a symlink or junction")
    except OSError as exc:
        raise CustodyError("PATH_UNSAFE", "custody path cannot be inspected safely") from exc
    if must_exist and not absolute.exists():
        raise CustodyError("PATH_MISSING", "required custody path does not exist")
    return absolute.resolve(strict=must_exist)


def _safe_child(root: Path, relative: str, *, must_exist: bool) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise CustodyError("RELATIVE_PATH_INVALID", "manifest path must be a safe POSIX relative path")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise CustodyError("RELATIVE_PATH_INVALID", "manifest path escapes the dataset directory")
    path = root.joinpath(*pure.parts)
    absolute = Path(os.path.abspath(os.fspath(path)))
    candidate = root
    for part in pure.parts:
        candidate = candidate / part
        try:
            if candidate.is_symlink() or (hasattr(candidate, "is_junction") and candidate.is_junction()):
                raise CustodyError("SYMLINK_REJECTED", "dataset member path contains a symlink or junction")
        except OSError as exc:
            raise CustodyError("PATH_UNSAFE", "dataset member path cannot be inspected safely") from exc
    if must_exist and not absolute.exists():
        raise CustodyError("PATH_MISSING", "required dataset member does not exist")
    absolute = absolute.resolve(strict=must_exist)
    try:
        absolute.relative_to(root)
    except ValueError as exc:
        raise CustodyError("PATH_ESCAPE", "resolved dataset file escapes its custody root") from exc
    return absolute


def _read_regular(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise CustodyError("REGULAR_FILE_REQUIRED", "dataset member must be a regular non-symlink file")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise CustodyError("FILE_READ_FAILED", "dataset member could not be read") from exc


def _file_record(manifest: Mapping[str, Any], relative: str) -> Mapping[str, Any]:
    for record in manifest["integrity"]["files"]:
        if record["relative_path"] == relative:
            return record
    raise CustodyError("FILE_NOT_IN_MANIFEST", "requested file is not listed in the admitted manifest")


def _verify_manifest_bytes(data: bytes) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CustodyError("MANIFEST_INVALID", "dataset manifest is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise CustodyError("MANIFEST_INVALID", "dataset manifest must be a JSON object")
    _validate_schema(value, _MANIFEST_SCHEMA, "dataset manifest")
    return value


def _verify_candles(manifest: Mapping[str, Any], members: Mapping[str, bytes]) -> None:
    data = manifest["data"]
    if data["kind"] != "trade_klines" or data["interval"] != "15m":
        raise CustodyError("DATA_KIND_UNSUPPORTED", "custody admission currently requires 15-minute trade klines")
    if data.get("normalized_timestamp_unit") != "iso8601_utc" or data["raw_timestamp_unit"] == "unknown":
        raise CustodyError("TIMESTAMP_SEMANTICS_UNKNOWN", "raw and normalized timestamp units must be known")
    if data.get("availability_evidence") not in ("observed_capture", "publisher_documented", "assumed_and_disclosed") or not data.get("availability_rule"):
        raise CustodyError("AVAILABILITY_UNKNOWN", "point-in-time candle availability rule is not established")
    if not data.get("timestamp_semantics") or "unknown" in data["timestamp_semantics"].lower():
        raise CustodyError("TIMESTAMP_SEMANTICS_UNKNOWN", "candle timestamp semantics are not established")
    normalized = [row for row in manifest["integrity"]["files"] if row["role"] == "normalized"]
    if len(normalized) != 1:
        raise CustodyError("NORMALIZED_FILE_AMBIGUOUS", "exactly one normalized 15-minute candle file is required")
    content = members[normalized[0]["relative_path"]]
    try:
        rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig", errors="strict"))))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise CustodyError("CANDLE_CSV_INVALID", "normalized candle file is not valid UTF-8 CSV") from exc
    expected_columns = ["timestamp", "open", "high", "low", "close", "volume"]
    if not rows or rows[0].keys() != dict.fromkeys(expected_columns).keys():
        raise CustodyError("CANDLE_COLUMNS_INVALID", "normalized candle columns must be timestamp, open, high, low, close, volume")
    start, end = _manifest_interval(manifest)
    instrument = manifest["instrument"]
    spec_start = instrument.get("spec_effective_start_utc")
    spec_end = instrument.get("spec_effective_end_exclusive_utc")
    if spec_start is not None and start < _utc(spec_start, "instrument-spec effective start"):
        raise CustodyError("INSTRUMENT_SPEC_COVERAGE_MISMATCH", "dataset begins before the declared contract specification")
    if spec_end is not None and end > _utc(spec_end, "instrument-spec effective end"):
        raise CustodyError("INSTRUMENT_SPEC_COVERAGE_MISMATCH", "dataset extends beyond the declared contract specification")
    if (end - start).total_seconds() % 900:
        raise CustodyError("COVERAGE_ALIGNMENT_INVALID", "coverage boundaries must align to 15-minute intervals")
    interval = 900
    previous: datetime | None = None
    count = 0
    for row in rows:
        timestamp = _utc(row["timestamp"], "candle timestamp")
        if timestamp.second or timestamp.microsecond or timestamp.minute % 15:
            raise CustodyError("CANDLE_ALIGNMENT_INVALID", "candle timestamps must align to 15-minute UTC boundaries")
        if previous is not None:
            if timestamp == previous:
                raise CustodyError("DUPLICATE_CANDLE", "duplicate candle timestamp")
            if timestamp < previous:
                raise CustodyError("CANDLE_ORDER_INVALID", "candle timestamps are not ascending")
            if (timestamp - previous).total_seconds() != interval:
                raise CustodyError("CANDLE_GAP", "normalized candle series is discontinuous")
        try:
            o, h, low, c, volume = (float(row[name]) for name in ("open", "high", "low", "close", "volume"))
        except (TypeError, ValueError) as exc:
            raise CustodyError("CANDLE_VALUE_INVALID", "OHLCV fields must be numeric") from exc
        if not all(math.isfinite(x) for x in (o, h, low, c, volume)) or min(o, h, low, c) <= 0 or volume < 0:
            raise CustodyError("CANDLE_VALUE_INVALID", "OHLC prices must be positive and volume nonnegative")
        if h < max(o, c, low) or low > min(o, c, h):
            raise CustodyError("OHLC_INCONSISTENT", "candle high/low do not contain open and close")
        if previous is None and timestamp != start:
            raise CustodyError("COVERAGE_FIRST_ROW_MISMATCH", "first candle does not match declared coverage")
        previous = timestamp
        count += 1
    if previous is None or previous + timedelta(seconds=interval) != end:
        raise CustodyError("COVERAGE_LAST_ROW_MISMATCH", "last candle does not end at declared coverage boundary")
    if count != manifest["coverage"]["row_count"]:
        raise CustodyError("ROW_COUNT_MISMATCH", "manifest candle row count differs from normalized file")
    quality = manifest["quality"]
    if any(quality[name] != 0 for name in ("duplicate_rows", "out_of_order_rows", "invalid_rows", "missing_intervals")):
        raise CustodyError("QUALITY_COUNTS_NONZERO", "manifest records duplicates, disorder, invalid rows, or gaps")
    if quality["continuity_status"] != "continuous" or manifest["coverage"]["gaps"]:
        raise CustodyError("CONTINUITY_NOT_PROVEN", "continuous data is required for this admission policy")
    if quality["exclusions"]:
        raise CustodyError("EXCLUSIONS_NOT_ALLOWED", "this candle admission policy requires a complete unexcluded interval")
    if (_utc(manifest["coverage"]["first_observed_utc"], "first observed candle") != _utc(rows[0]["timestamp"], "first candle")
            or _utc(manifest["coverage"]["last_observed_utc"], "last observed candle") != _utc(rows[-1]["timestamp"], "last candle")):
        raise CustodyError("COVERAGE_OBSERVED_MISMATCH", "manifest observed endpoints differ from candle rows")


def _verify_package(root: Path, manifest_bytes: bytes, manifest: Mapping[str, Any]) -> dict[str, bytes]:
    capture = manifest["capture"]
    if not isinstance(capture.get("collector_commit"), str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", capture["collector_commit"]):
        raise CustodyError("COLLECTOR_COMMIT_UNKNOWN", "acquisition commit must be a full Git object ID")
    normalized_records = [row for row in manifest["integrity"]["files"] if row["role"] == "normalized"]
    if normalized_records and not manifest["transformations"]:
        raise CustodyError("TRANSFORMATION_PROVENANCE_MISSING", "normalized data requires a recorded transformation")
    for transform in manifest["transformations"]:
        if not re.fullmatch(r"[0-9a-fA-F]{40,64}", transform["code_commit"]):
            raise CustodyError("TRANSFORMATION_PROVENANCE_MISSING", "transformation code commit must be a full Git object ID")
    files = manifest["integrity"]["files"]
    if len({r["relative_path"] for r in files}) != len(files):
        raise CustodyError("MANIFEST_PATH_DUPLICATE", "manifest lists a file path more than once")
    members: dict[str, bytes] = {}
    for record in files:
        member_path = _safe_child(root, record["relative_path"], must_exist=True)
        member = _read_regular(member_path)
        if len(member) != record["bytes"] or sha256_bytes(member) != record["sha256"]:
            raise CustodyError("FILE_HASH_MISMATCH", "dataset member differs from manifest SHA-256 or byte count")
        members[record["relative_path"]] = member
    expected_paths = set(members) | {"manifest.json"}
    actual: set[str] = set()
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in dirs:
            child = current_path / name
            if child.is_symlink() or (hasattr(child, "is_junction") and child.is_junction()):
                raise CustodyError("SYMLINK_REJECTED", "dataset package contains a symlink or junction")
        for name in names:
            file_path = current_path / name
            if file_path.is_symlink() or not file_path.is_file():
                raise CustodyError("REGULAR_FILE_REQUIRED", "dataset package contains a non-regular file")
            actual.add(file_path.relative_to(root).as_posix())
    if actual != expected_paths:
        raise CustodyError("PACKAGE_INVENTORY_MISMATCH", "unlisted or missing files exist in dataset package")
    _verify_publisher_checksum(manifest, members)
    _verify_candles(manifest, members)
    return members


def _verify_publisher_checksum(manifest: Mapping[str, Any], members: Mapping[str, bytes]) -> None:
    source = manifest["source"]
    auth = source["publisher_authentication"]
    if auth == "unverified":
        raise CustodyError("PUBLISHER_PROVENANCE_UNVERIFIED", "unverified publisher evidence cannot be admitted")
    if auth == "publisher_checksum_unavailable":
        return
    if auth != "verified_publisher_sha256" or not source.get("publisher_checksum"):
        raise CustodyError("PUBLISHER_CHECKSUM_INVALID", "publisher checksum declaration is incomplete")
    if not source.get("publisher_checksum_url"):
        raise CustodyError("PUBLISHER_CHECKSUM_URL_MISSING", "verified publisher checksum needs its source URL")
    raw_files = [r for r in manifest["integrity"]["files"] if r["role"] == "raw"]
    sidecars = [data for path, data in members.items()
                if next(r for r in manifest["integrity"]["files"] if r["relative_path"] == path)["role"] == "publisher_checksum"]
    if not raw_files or not sidecars:
        raise CustodyError("PUBLISHER_CHECKSUM_MISSING", "raw archives and publisher checksum sidecars are required")
    checksum_rows: dict[str, str] = {}
    try:
        for data in sidecars:
            for line in data.decode("ascii", errors="strict").splitlines():
                match = re.fullmatch(r"\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*", line)
                if match:
                    checksum_rows[Path(match.group(2).replace("\\", "/")).name.lower()] = match.group(1).lower()
    except UnicodeDecodeError as exc:
        raise CustodyError("PUBLISHER_CHECKSUM_INVALID", "publisher checksum sidecar must contain ASCII") from exc
    if len(raw_files) != 1:
        raise CustodyError("PUBLISHER_CHECKSUM_SCOPE_UNSUPPORTED", "manifest v1 requires one raw archive per verified checksum record")
    for record in raw_files:
        digest = sha256_bytes(members[record["relative_path"]])
        basename = PurePosixPath(record["relative_path"]).name.lower()
        if digest != source["publisher_checksum"].lower() or checksum_rows.get(basename) != digest:
            raise CustodyError("PUBLISHER_CHECKSUM_MISMATCH", "publisher sidecar does not authenticate the raw archive")


def _verify_signed_authorization(envelope: Mapping[str, Any], trust_keys: Mapping[str, TrustKey]) -> tuple[dict[str, Any], str]:
    if set(envelope) != {"schema_version", "payload", "signature"} or envelope.get("schema_version") != "athena.data-custody-signed-authorization.v1":
        raise CustodyError("AUTHORIZATION_ENVELOPE_INVALID", "signed authorization envelope is invalid")
    payload = envelope["payload"]
    _validate_schema(payload, _AUTH_SCHEMA, "signed authorization")
    signature = envelope["signature"]
    if not isinstance(signature, dict) or set(signature) != {"algorithm", "key_id", "value_base64"} or signature.get("algorithm") != "Ed25519":
        raise CustodyError("AUTHORIZATION_SIGNATURE_INVALID", "authorization signature declaration is invalid")
    key_id = signature["key_id"]
    trust = trust_keys.get(key_id)
    if (trust is None or payload["track"] not in trust.tracks or payload["workflow_id"] not in trust.workflows
            or payload["principal"] not in trust.principals):
        raise CustodyError("AUTHORIZATION_SIGNER_UNTRUSTED", "signer is not trusted for this track and workflow")
    try:
        signature_bytes = base64.b64decode(signature["value_base64"], validate=True)
        Ed25519PublicKey.from_public_bytes(trust.public_key_bytes).verify(signature_bytes, canonical_json(payload))
    except (ValueError, InvalidSignature) as exc:
        raise CustodyError("AUTHORIZATION_SIGNATURE_INVALID", "authorization signature verification failed") from exc
    now = datetime.now(timezone.utc)
    issued = _utc(payload["issued_at_utc"], "authorization issue time")
    expires = _utc(payload["expires_at_utc"], "authorization expiry")
    if issued > now or expires <= now or issued >= expires:
        raise CustodyError("AUTHORIZATION_EXPIRED", "authorization is not currently valid")
    start = _utc(payload["coverage_start_utc"], "authorization coverage start")
    end = _utc(payload["coverage_end_exclusive_utc"], "authorization coverage end")
    if start >= end:
        raise CustodyError("AUTHORIZATION_SCOPE_INVALID", "authorization coverage interval is empty or reversed")
    return payload, sha256_bytes(canonical_json(envelope))


def _intervals_overlap(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


def _same_or_child(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


@contextmanager
def _cross_process_lock(path: Path) -> Iterator[None]:
    key = str(path.absolute())
    with _AUDIT_LOCKS_GUARD:
        thread_lock = _AUDIT_LOCKS.setdefault(key, threading.RLock())
    with thread_lock:
        flags = os.O_RDWR | os.O_CREAT
        fd = os.open(path, flags, 0o600)
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
                os.fsync(fd)
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


class CustodyBroker:
    """Admit and serve datasets through signed, scoped, one-use capabilities.

    Track B cannot name or materialize Track A through this API. Track A reads
    require a signed grant from a key trusted for the exact frozen evaluation
    workflow. No Track A root is configured by default. Root ACLs and external
    WORM audit storage remain deployment responsibilities.
    """

    def __init__(self, *, track_b_root: str | Path, audit_log: str | Path,
                 trust_keys: Mapping[str, TrustKey], policy: CustodyPolicy,
                 track_a_root: str | Path | None = None, repo_root: str | Path | None = None) -> None:
        self.repo_root = Path(repo_root or _HERE).resolve()
        self.track_b_root = self._root(track_b_root, "Track B")
        self.track_a_root = self._root(track_a_root, "Track A") if track_a_root is not None else None
        if self.track_a_root is not None and (_same_or_child(self.track_a_root, self.track_b_root)
                                               or _same_or_child(self.track_b_root, self.track_a_root)):
            raise CustodyError("CUSTODY_ROOTS_OVERLAP", "Track A and Track B roots must be independent directories")
        self.audit_log = _no_symlink_components(Path(audit_log), must_exist=False)
        if not self.audit_log.parent.is_dir():
            raise CustodyError("AUDIT_ROOT_INVALID", "audit directory must be pre-provisioned")
        if self.audit_log.exists() and not self.audit_log.is_file():
            raise CustodyError("AUDIT_PATH_INVALID", "audit log path must be a regular file")
        if _same_or_child(self.audit_log, self.track_b_root) or (self.track_a_root and _same_or_child(self.audit_log, self.track_a_root)):
            raise CustodyError("AUDIT_ROOT_INVALID", "audit log must be stored outside dataset roots")
        if _same_or_child(self.audit_log, self.repo_root):
            raise CustodyError("AUDIT_ROOT_INVALID", "custody audit log must be stored outside the repository")
        if _same_or_child(self.track_b_root, self.repo_root) or (self.track_a_root and _same_or_child(self.track_a_root, self.repo_root)):
            raise CustodyError("CUSTODY_ROOT_IN_REPOSITORY", "dataset custody roots must be outside the repository")
        self.trust_keys = dict(trust_keys)
        if policy.track_a_root_id == policy.track_b_root_id:
            raise CustodyError("POLICY_ROOT_ID_COLLISION", "Track A and Track B must have distinct root IDs")
        if len({key.public_key_bytes for key in self.trust_keys.values()}) != len(self.trust_keys):
            raise CustodyError("TRUST_STORE_KEY_REUSE", "one public key cannot authorize multiple trust identities")
        self.policy = policy
        self._lock_path = self.audit_log.with_name(self.audit_log.name + ".lock")
        _no_symlink_components(self._lock_path, must_exist=False)

    def _root(self, value: str | Path, label: str) -> Path:
        path = _no_symlink_components(Path(value), must_exist=True)
        if not path.is_dir():
            raise CustodyError("CUSTODY_ROOT_INVALID", f"{label} custody root must be a directory")
        return path.resolve(strict=True)

    def _read_events_locked(self) -> list[dict[str, Any]]:
        if not self.audit_log.exists():
            return []
        data = _read_regular(self.audit_log)
        events: list[dict[str, Any]] = []
        previous = "0" * 64
        for line in data.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CustodyError("AUDIT_CHAIN_INVALID", "audit log contains a partial or invalid event") from exc
            event_hash = event.pop("event_sha256", None)
            if event.get("previous_event_sha256") != previous or event_hash != sha256_bytes(canonical_json(event)):
                raise CustodyError("AUDIT_CHAIN_INVALID", "audit event hash chain verification failed")
            event["event_sha256"] = event_hash
            previous = event_hash
            events.append(event)
        return events

    def _append_locked(self, events: list[dict[str, Any]], *, event_type: str, outcome: str,
                       track: str | None, dataset_id: str | None, authorization_id: str | None,
                       manifest_sha256: str | None, reason_code: str | None,
                       start: datetime | None = None, end: datetime | None = None,
                       period_role: str | None = None, evaluation_id: str | None = None,
                       principal: str | None = None, authorization_sha256: str | None = None) -> None:
        event: dict[str, Any] = {
            "schema_version": "athena.data-custody-audit-event.v1",
            "event_id": str(uuid.uuid4()),
            "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "event_type": event_type, "outcome": outcome, "track": track,
            "dataset_id": dataset_id, "authorization_id": authorization_id,
            "authorization_sha256": authorization_sha256, "principal": principal,
            "manifest_sha256": manifest_sha256, "reason_code": reason_code,
            "period_start_utc": start.isoformat().replace("+00:00", "Z") if start else None,
            "period_end_exclusive_utc": end.isoformat().replace("+00:00", "Z") if end else None,
            "period_role": period_role, "evaluation_id": evaluation_id,
            "previous_event_sha256": events[-1]["event_sha256"] if events else "0" * 64,
        }
        event["event_sha256"] = sha256_bytes(canonical_json(event))
        self.audit_log.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.audit_log, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "ab", closefd=False) as stream:
                stream.write(canonical_json(event) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            os.close(fd)

    def _record_rejection(self, *, operation: str, track: str | None, dataset_id: str | None,
                          authorization_id: str | None, manifest_sha256: str | None,
                          reason: str, principal: str | None = None,
                          authorization_sha256: str | None = None) -> None:
        with _cross_process_lock(self._lock_path):
            events = self._read_events_locked()
            self._append_locked(events, event_type=operation, outcome="rejected", track=track,
                                dataset_id=dataset_id, authorization_id=authorization_id,
                                manifest_sha256=manifest_sha256, reason_code=reason, principal=principal,
                                authorization_sha256=authorization_sha256)

    def _verify_scope(self, grant: Mapping[str, Any], *, track: str, operation: str,
                      workflow_id: str, dataset_id: str, manifest_sha256: str,
                      manifest: Mapping[str, Any] | None = None) -> tuple[datetime, datetime]:
        if grant["track"] != track or grant["operation"] != operation or grant["workflow_id"] != workflow_id:
            raise CustodyError("AUTHORIZATION_SCOPE_MISMATCH", "signed authorization does not permit this operation")
        if track == "track_a":
            expected_principal = self.policy.track_a_reader_principal
        elif operation == "admit":
            expected_principal = self.policy.track_b_admitter_principal
        else:
            expected_principal = self.policy.track_b_reader_principal
        if grant["principal"] != expected_principal:
            raise CustodyError("PRINCIPAL_SCOPE_MISMATCH", "signed authorization principal differs from track policy")
        if grant["dataset_id"] != dataset_id or grant["manifest_sha256"].lower() != manifest_sha256.lower():
            raise CustodyError("AUTHORIZATION_DATASET_MISMATCH", "signed authorization is not bound to this dataset version")
        start = _utc(grant["coverage_start_utc"], "authorization coverage start")
        end = _utc(grant["coverage_end_exclusive_utc"], "authorization coverage end")
        if manifest is not None:
            m_start, m_end = _manifest_interval(manifest)
            if (start, end) != (m_start, m_end):
                raise CustodyError("AUTHORIZATION_COVERAGE_MISMATCH", "authorization does not match exact dataset coverage")
            if grant["classification"] != manifest["classification"] or grant["independence_type"] != manifest["independence_type"]:
                raise CustodyError("AUTHORIZATION_CLASSIFICATION_MISMATCH", "authorization classification differs from dataset manifest")
            if track == "track_a" and grant["classification"] != "track_a_reserved":
                raise CustodyError("TRACK_A_CLASSIFICATION_INVALID", "Track A may read only data classified as Track A reserved")
            if track == "track_b" and grant["classification"] == "track_a_reserved":
                raise CustodyError("CROSS_TRACK_ACCESS", "Track B cannot read Track A reserved data")
            if grant["instrument"] != _canonical_instrument(manifest):
                raise CustodyError("INSTRUMENT_IDENTITY_MISMATCH", "authorized instrument differs from dataset manifest")
            if manifest["data_track"] != track:
                raise CustodyError("CROSS_TRACK_ACCESS", "dataset belongs to another custody track")
            if grant["purpose"] != manifest["purpose"]:
                raise CustodyError("PURPOSE_MISMATCH", "authorized purpose differs from dataset manifest")
        return start, end

    def _reserve_authorization(self, grant: Mapping[str, Any], *, authorization_sha256: str,
                               event_type: str, dataset_id: str, manifest_hash: str,
                               start: datetime, end: datetime, period_role: str | None) -> None:
        with _cross_process_lock(self._lock_path):
            events = self._read_events_locked()
            if any(row.get("authorization_id") == grant["authorization_id"]
                   and row.get("event_type") in ("authorization_consumed", "admission_started", "dataset_access_started")
                   for row in events):
                raise CustodyError("AUTHORIZATION_REUSED", "one-use authorization has already been consumed")
            evaluation_id = grant.get("evaluation_id")
            if grant["track"] == "track_b":
                for protected in self.policy.protected_periods:
                    applies = protected.applies_to == "all_track_b" or grant["independence_type"] == "temporal_same_instrument"
                    if applies and _intervals_overlap(start, end, protected.start_utc, protected.end_exclusive_utc):
                        raise CustodyError("PROTECTED_PERIOD_OVERLAP", "Track B access overlaps a protected research period")
                if period_role in ("validation", "final_test") and not evaluation_id:
                    raise CustodyError("EVALUATION_ID_REQUIRED", "validation and final-test access require an evaluation ID")
                for row in events:
                    old_role = row.get("period_role")
                    if (row.get("track") != "track_b" or row.get("event_type") != "dataset_access_started"
                            or old_role not in ("development", "validation", "final_test")
                            or not row.get("period_start_utc") or not row.get("period_end_exclusive_utc")):
                        continue
                    old_start = _utc(row["period_start_utc"], "audit period start")
                    old_end = _utc(row["period_end_exclusive_utc"], "audit period end")
                    if not _intervals_overlap(start, end, old_start, old_end):
                        continue
                    if old_role == "development" and period_role in ("validation", "final_test"):
                        raise CustodyError("PERIOD_ALREADY_CONSUMED", "a development period cannot later be designated validation or final test")
                    if old_role in ("validation", "final_test") and period_role in ("development", "validation", "final_test"):
                        raise CustodyError("PERIOD_ALREADY_CONSUMED", "a validation or final-test period is one-shot and cannot be reused")
            self._append_locked(events, event_type=event_type, outcome="granted", track=grant["track"],
                                dataset_id=dataset_id, authorization_id=grant["authorization_id"],
                                manifest_sha256=manifest_hash, reason_code=None, start=start, end=end,
                                period_role=period_role, evaluation_id=evaluation_id, principal=grant["principal"],
                                authorization_sha256=authorization_sha256)
            self._append_locked(events + [{"event_sha256": self._last_event_hash()}],
                                event_type="authorization_consumed", outcome="consumed", track=grant["track"],
                                dataset_id=dataset_id, authorization_id=grant["authorization_id"],
                                manifest_sha256=manifest_hash, reason_code=None, principal=grant["principal"],
                                authorization_sha256=authorization_sha256)

    def _last_event_hash(self) -> str:
        # Called while the process lock is held, after the prior append.
        data = _read_regular(self.audit_log)
        return json.loads(data.splitlines()[-1])["event_sha256"]

    def _assert_track_b_admitted(self, dataset_id: str, manifest_hash: str) -> None:
        with _cross_process_lock(self._lock_path):
            events = self._read_events_locked()
        if not any(row.get("event_type") == "dataset_admitted" and row.get("outcome") == "granted"
                   and row.get("track") == "track_b" and row.get("dataset_id") == dataset_id
                   and row.get("manifest_sha256") == manifest_hash for row in events):
            raise CustodyError("DATASET_NOT_ADMITTED", "Track B object has no successful admission audit record")

    def admit_track_b(self, source_manifest_path: str | Path, authorization: Mapping[str, Any]) -> Path:
        """Verify and atomically admit one Track B package from quarantine."""
        grant: Mapping[str, Any] | None = None
        dataset_id: str | None = None
        manifest_hash: str | None = None
        try:
            grant, envelope_hash = _verify_signed_authorization(authorization, self.trust_keys)
            dataset_id = grant["dataset_id"]
            manifest_hash = grant["manifest_sha256"].lower()
            start = _utc(grant["coverage_start_utc"], "authorization coverage start")
            end = _utc(grant["coverage_end_exclusive_utc"], "authorization coverage end")
            if grant["track"] != "track_b" or grant["operation"] != "admit" or grant["workflow_id"] != self.policy.track_b_workflow:
                raise CustodyError("AUTHORIZATION_SCOPE_MISMATCH", "only a Track B admission workflow may admit Track B packages")
            if grant["period_role"] != "admission":
                raise CustodyError("AUTHORIZATION_PERIOD_ROLE_MISMATCH", "admission authorization must use the admission period role")
            source_manifest = _no_symlink_components(Path(source_manifest_path), must_exist=True)
            source_root = source_manifest.parent.resolve(strict=True)
            if self.track_a_root and _same_or_child(source_root, self.track_a_root):
                raise CustodyError("TRACK_A_SOURCE_BLOCKED", "Track B cannot stage or copy from the Track A root")
            if _same_or_child(source_root, self.track_b_root):
                raise CustodyError("SOURCE_ALREADY_CUSTODIED", "source package must be staged outside custody roots")
            raw_manifest = _read_regular(source_manifest)
            if sha256_bytes(raw_manifest) != manifest_hash:
                raise CustodyError("MANIFEST_HASH_MISMATCH", "manifest bytes differ from signed authorization")
            self._reserve_authorization(grant, authorization_sha256=envelope_hash, event_type="admission_started",
                                        dataset_id=dataset_id, manifest_hash=manifest_hash,
                                        start=start, end=end, period_role=None)
            manifest = _verify_manifest_bytes(raw_manifest)
            self._verify_scope(grant, track="track_b", operation="admit", workflow_id=self.policy.track_b_workflow,
                               dataset_id=dataset_id, manifest_sha256=manifest_hash, manifest=manifest)
            if manifest["custody"]["root_id"] != self.policy.track_b_root_id:
                raise CustodyError("CUSTODY_ROOT_ID_MISMATCH", "manifest names an unexpected Track B custody root")
            self._check_manifest_authorization(manifest, grant)
            source_members = _verify_package(source_root, raw_manifest, manifest)
            destination_parent = self.track_b_root / dataset_id
            if not destination_parent.exists():
                destination_parent.mkdir()
            _no_symlink_components(destination_parent, must_exist=True)
            final = destination_parent / manifest_hash
            if final.exists():
                raise CustodyError("IMMUTABLE_OBJECT_EXISTS", "dataset version already exists; admission cannot overwrite it")
            staging = self.track_b_root / (".txn-" + uuid.uuid4().hex)
            staging.mkdir()
            try:
                for relative, content in source_members.items():
                    target = _safe_child(staging, relative, must_exist=False)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as stream:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    try:
                        target.chmod(stat.S_IREAD)
                    except OSError:
                        pass
                target_manifest = staging / "manifest.json"
                with target_manifest.open("xb") as stream:
                    stream.write(raw_manifest)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    target_manifest.chmod(stat.S_IREAD)
                except OSError:
                    pass
                _verify_package(staging, raw_manifest, manifest)
                os.rename(staging, final)
                try:
                    for current, dirs, files in os.walk(final, topdown=False):
                        for name in files:
                            (Path(current) / name).chmod(stat.S_IREAD)
                        Path(current).chmod(stat.S_IREAD | stat.S_IEXEC)
                except OSError:
                    pass
            except Exception:
                try:
                    for current, dirs, files in os.walk(staging):
                        os.chmod(current, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
                        for name in files:
                            os.chmod(Path(current) / name, stat.S_IWRITE | stat.S_IREAD)
                    shutil.rmtree(staging)
                except OSError:
                    pass
                raise
            with _cross_process_lock(self._lock_path):
                events = self._read_events_locked()
                self._append_locked(events, event_type="dataset_admitted", outcome="granted", track="track_b",
                                    dataset_id=dataset_id, authorization_id=grant["authorization_id"],
                                    manifest_sha256=manifest_hash, reason_code=None, principal=grant["principal"])
            return final
        except Exception as exc:
            code = exc.code if isinstance(exc, CustodyError) else "ADMISSION_FAILED"
            try:
                self._record_rejection(operation="admission_rejected", track="track_b", dataset_id=dataset_id,
                                       authorization_id=grant.get("authorization_id") if grant else None,
                                       manifest_sha256=manifest_hash, reason=code,
                                       principal=grant.get("principal") if grant else None,
                                       authorization_sha256=envelope_hash if grant else None)
            except Exception:
                pass
            if isinstance(exc, CustodyError):
                raise
            raise CustodyError(code, "Track B dataset admission failed closed") from exc

    @staticmethod
    def _check_manifest_authorization(manifest: Mapping[str, Any], grant: Mapping[str, Any]) -> None:
        if manifest["authorization"]["authorization_id"] != grant["authorization_id"]:
            raise CustodyError("MANIFEST_AUTHORIZATION_MISMATCH", "manifest authorization ID differs from signed grant")
        CustodyBroker._check_manifest_immutability(manifest)

    @staticmethod
    def _check_manifest_immutability(manifest: Mapping[str, Any]) -> None:
        if not manifest["custody"]["immutable_raw"] or not manifest["custody"]["immutable_normalized"]:
            raise CustodyError("IMMUTABILITY_NOT_DECLARED", "raw and normalized artifacts must be declared immutable")

    def open_dataset(self, *, track: str, dataset_id: str, authorization: Mapping[str, Any],
                     period_role: str) -> DatasetHandle:
        """Open an admitted immutable dataset once under a signed read grant."""
        grant: Mapping[str, Any] | None = None
        manifest_hash: str | None = None
        try:
            grant, envelope_hash = _verify_signed_authorization(authorization, self.trust_keys)
            manifest_hash = grant["manifest_sha256"].lower()
            workflow = self.policy.track_a_workflow if track == "track_a" else self.policy.track_b_workflow
            if track not in ("track_a", "track_b"):
                raise CustodyError("TRACK_INVALID", "unknown custody track")
            if track == "track_a" and self.track_a_root is None:
                raise CustodyError("TRACK_A_ROOT_UNAVAILABLE", "Track A root is not configured in this process")
            if track == "track_b" and grant["classification"] == "track_a_reserved":
                raise CustodyError("CROSS_TRACK_ACCESS", "Track B cannot request a Track A dataset")
            if grant["track"] != track or grant["operation"] != "read" or grant["workflow_id"] != workflow or grant["dataset_id"] != dataset_id:
                raise CustodyError("AUTHORIZATION_SCOPE_MISMATCH", "signed authorization does not permit this dataset read")
            if track == "track_b":
                self._assert_track_b_admitted(dataset_id, manifest_hash)
            root = (self.track_a_root if track == "track_a" else self.track_b_root) / dataset_id / manifest_hash
            root = _no_symlink_components(root, must_exist=True)
            manifest_path = _safe_child(root, "manifest.json", must_exist=True)
            manifest_bytes = _read_regular(manifest_path)
            if sha256_bytes(manifest_bytes) != manifest_hash:
                raise CustodyError("MANIFEST_HASH_MISMATCH", "admitted manifest no longer matches signed authorization")
            manifest = _verify_manifest_bytes(manifest_bytes)
            start, end = self._verify_scope(grant, track=track, operation="read", workflow_id=workflow,
                                             dataset_id=dataset_id, manifest_sha256=manifest_hash, manifest=manifest)
            expected_root_id = self.policy.track_a_root_id if track == "track_a" else self.policy.track_b_root_id
            if manifest["custody"]["root_id"] != expected_root_id:
                raise CustodyError("CUSTODY_ROOT_ID_MISMATCH", "manifest names an unexpected custody root")
            self._check_manifest_immutability(manifest)
            if period_role not in ("development", "validation", "final_test", "track_a_frozen_evaluation"):
                raise CustodyError("PERIOD_ROLE_INVALID", "unknown access period role")
            if track == "track_a" and period_role != "track_a_frozen_evaluation":
                raise CustodyError("TRACK_A_ROLE_INVALID", "Track A data is limited to its frozen evaluation")
            if track == "track_b" and period_role == "track_a_frozen_evaluation":
                raise CustodyError("TRACK_ROLE_MISMATCH", "Track B cannot use the Track A evaluation role")
            if grant.get("period_role") != period_role:
                raise CustodyError("AUTHORIZATION_PERIOD_ROLE_MISMATCH", "signed authorization does not permit this period role")
            allowed_roles = ({"track_a_frozen_evaluation"} if track == "track_a" else
                             {"development", "validation", "final_test"})
            if grant["operation"] != "read" or period_role not in allowed_roles:
                raise CustodyError("AUTHORIZATION_PERIOD_ROLE_MISMATCH", "read operation and period role are incompatible for this track")
            self._reserve_authorization(grant, authorization_sha256=envelope_hash, event_type="dataset_access_started",
                                        dataset_id=dataset_id, manifest_hash=manifest_hash,
                                        start=start, end=end, period_role=period_role)
            members = _verify_package(root, manifest_bytes, manifest)
            _ = members
            with _cross_process_lock(self._lock_path):
                events = self._read_events_locked()
                self._append_locked(events, event_type="dataset_access_verified", outcome="granted", track=track,
                                    dataset_id=dataset_id, authorization_id=grant["authorization_id"],
                                    manifest_sha256=manifest_hash, reason_code=None, start=start, end=end,
                                    period_role=period_role, evaluation_id=grant.get("evaluation_id"),
                                    principal=grant["principal"])
            return DatasetHandle(root, manifest, manifest_hash)
        except Exception as exc:
            code = exc.code if isinstance(exc, CustodyError) else "DATASET_ACCESS_FAILED"
            try:
                self._record_rejection(operation="dataset_access_rejected", track=track,
                                       dataset_id=dataset_id, authorization_id=grant.get("authorization_id") if grant else None,
                                       manifest_sha256=manifest_hash, reason=code,
                                       principal=grant.get("principal") if grant else None,
                                       authorization_sha256=envelope_hash if grant else None)
            except Exception:
                pass
            if isinstance(exc, CustodyError):
                raise
            raise CustodyError(code, "dataset access failed closed") from exc

    def verify_audit(self) -> tuple[Mapping[str, Any], ...]:
        """Verify the local hash chain and return records without changing it."""
        with _cross_process_lock(self._lock_path):
            events = self._read_events_locked()
        return tuple(events)

