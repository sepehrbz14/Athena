"""Fail-closed, read-only gate for authoritative historical evaluation.

This module verifies external, role-separated attestations. It never launches an
evaluation, writes registry state, reads prospective holdout data, or reads the
signal CSV's forward_outcomes field. Trust roots must be supplied from outside
the repository and pinned by the restricted launcher.
"""
from __future__ import annotations

import base64
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
import argparse
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Mapping

import jsonschema


REQUEST_SCHEMA = "athena.evaluation-readiness-request.v1"
EVIDENCE_SCHEMA = "athena.evaluation-readiness-evidence.v1"
TRUST_SCHEMA = "athena.evaluation-gate-trust-bundle.v1"
M0_BONFERRONI_AMENDMENT_ID = (
    "sha256:693ba1f2f357788ebf9348685c44e4d03ef4915a322e31c72e1cd13654d2f1a9"
)
M0_BONFERRONI_DOCUMENT_SHA256 = (
    "0245084071fdd3f56ac1bc5f122dbe246612bca62b8d2919338b0505819e7a07"
)
ACCEPTED_M3_COMMIT = "2000d5c0d8bd9bd74afefef71e0e775fd191a592"
ACCEPTED_M4_COMMIT = "269bf1b2aea617a131e81d58f3d33014ab8f22ec"
FROZEN_INPUT_HASHES = {
    "signals": "0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7",
    "metadata": "49beadbdb4cca781c20f37c5d8e651d4eebb3e5da429be3b1d7e2e6ef7a1a6cc",
    "candles": "5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d",
}
FROZEN_CONFIGURATION_HASHES = {
    "strict-continuity.v1": "5e4f0559ac606915d56fd900787c2c38a222fba0fc12961a3ade3a69bbac57ee",
    "flat-account-continuation.v1": "d8c3b40daaa41d83a6fc15a395852de1f6eac110bd672e91800ce1368bb37ce8",
}
TRUST_HASH_ENV = "ATHENA_EVALUATION_GATE_TRUST_BUNDLE_SHA256"
AUTHORIZATION_LEDGER_ENV = "ATHENA_EVALUATION_AUTHORIZATION_LEDGER"

_DOMAIN = b"ATHENA-EVALUATION-READINESS-RECORD-v1\x00"
_ROLES = (
    "manifest_custodian", "protocol_owner", "independent_verifier",
    "m3_attestor", "m4_attestor", "evaluation_authorizer",
)
_ADVERSARIAL_TESTS = (
    "network_dns_denied", "host_secret_registry_holdout_reads_denied",
    "input_writes_denied", "path_symlink_escape_denied",
    "output_overwrite_denied", "privilege_escalation_denied",
    "device_access_denied", "process_escape_denied",
    "resource_exhaustion_bounded", "timeout_escape_denied",
    "transfer_hashes_verified",
)
_RESOURCE_LIMITS = {
    "max_wall_seconds": 1800, "max_memory_mb": 8192,
    "max_output_bytes": 536870912, "max_workers": 1, "offline_only": True,
}


class ReadinessError(RuntimeError):
    """A supplied request/evidence document is malformed."""


@dataclass(frozen=True, slots=True)
class GateResult:
    """Machine-readable gate result; READY is eligibility, never execution."""

    status: str
    evaluation_id: str | None
    checks: tuple[Mapping[str, Any], ...]
    binding: Mapping[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "athena.evaluation-readiness-result.v1",
            "status": self.status,
            "evaluation_id": self.evaluation_id,
            "checks": [dict(x) for x in self.checks],
            "binding": dict(self.binding),
            "evaluation_started": False,
            "holdout_accessed": False,
        }

    @property
    def blockers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(str(x["code"]) for x in self.checks
                                   if x["status"] != "PASS"))


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_no_duplicates(raw: bytes, label: str) -> Any:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"duplicate key: {key}")
            result[key] = value
        return result
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ReadinessError(f"{label} is invalid or non-unique JSON") from exc


def _schema(value: Any, path: Path, label: str) -> None:
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(value, schema, format_checker=jsonschema.FormatChecker())
    except Exception as exc:
        raise ReadinessError(f"{label} does not satisfy its strict schema") from exc


def _regular_bytes(path_value: str, label: str) -> tuple[Path, bytes]:
    path = Path(path_value).expanduser().absolute()
    if path.is_symlink() or not path.is_file():
        raise OSError(f"{label} is missing, non-regular, or a symlink")
    return path, path.read_bytes()


def _source_state(repo: Path) -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, check=True,
                              capture_output=True, text=True, encoding="utf-8").stdout.strip()
    commit = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--untracked-files=all"))
    return commit, dirty


def _signature_payload(record: Mapping[str, Any]) -> bytes:
    unsigned = {key: value for key, value in record.items() if key != "signature_base64"}
    return _DOMAIN + hashlib.sha256(canonical_json(unsigned)).digest()


def _verify_record(record: Any, role: str, trust: Mapping[str, Any], now: datetime) -> Mapping[str, Any]:
    if not isinstance(record, dict) or record.get("schema_version") != "athena.evaluation-gate-record.v1":
        raise ValueError(f"{role} signed record is absent or malformed")
    if record.get("record_type") != role:
        raise ValueError(f"{role} signed record has the wrong record type")
    trusted = trust["roles"].get(role)
    if not isinstance(trusted, dict) or record.get("signing_key_id") != trusted.get("key_id"):
        raise ValueError(f"{role} signer is not independently trusted")
    public_key = base64.b64decode(trusted["public_key_base64"], validate=True)
    signature = base64.b64decode(record["signature_base64"], validate=True)
    if len(public_key) != 32 or len(signature) != 64:
        raise ValueError(f"{role} signature/key has an invalid length")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature, _signature_payload(record))
    if canonical_json({**{k: v for k, v in record.items() if k != "signature_base64"},
                       "signature_base64": base64.b64encode(signature).decode("ascii")}) != canonical_json(record):
        raise ValueError(f"{role} record is not canonical")
    payload = record.get("payload")
    if not isinstance(payload, dict):
        raise ValueError(f"{role} payload is malformed")
    expiry = datetime.fromisoformat(str(payload.get("expires_at_utc", "")).replace("Z", "+00:00"))
    if expiry.tzinfo is None or expiry.utcoffset() != timedelta(0) or now >= expiry:
        raise ValueError(f"{role} record is expired or lacks a UTC expiry")
    return payload


def load_external_trust_bundle(path_value: str | Path, repo_root: str | Path) -> bytes:
    """Load a trust bundle only from a regular file outside the checkout."""
    path = Path(path_value).expanduser().absolute()
    root = Path(repo_root).resolve()
    resolved = path.resolve(strict=True)
    if path.is_symlink() or not resolved.is_file():
        raise OSError("trust bundle must be a regular non-symlink file")
    try:
        resolved.relative_to(root)
    except ValueError:
        pass
    else:
        raise OSError("trust bundle must be stored outside the repository")
    return resolved.read_bytes()


def _authorization_ledger_path(repo_root: Path) -> Path:
    value = os.environ.get(AUTHORIZATION_LEDGER_ENV)
    if not value:
        raise OSError(f"{AUTHORIZATION_LEDGER_ENV} is not configured")
    path = Path(value).expanduser().absolute()
    if path.is_symlink() or not path.is_dir():
        raise OSError("one-run authorization ledger must be a pre-provisioned non-symlink directory")
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(repo_root.resolve())
    except ValueError:
        pass
    else:
        raise OSError("one-run authorization ledger must be outside the repository")
    return resolved


def _authorization_marker(request_hash: str, ledger: Path) -> Path:
    token = hashlib.sha256(b"ATHENA-PHASE9-ONE-RUN-v1\x00" + bytes.fromhex(request_hash)).hexdigest()
    return ledger / f"{token}.consumed.json"


def consume_one_run_authorization(request_hash: str, evaluation_id: str,
                                  source_commit: str, repo_root: str | Path,
                                  expected_ledger_locator: str) -> str:
    """Atomically consume the exact signed authorization before any replay work.

    The ledger directory must be independently attested as WORM. An incomplete
    marker after a crash intentionally blocks retries; operators must preserve
    it and issue a new evaluation ID and authorization for another attempt.
    """
    ledger = _authorization_ledger_path(Path(repo_root))
    if str(ledger) != expected_ledger_locator:
        raise OSError("authorization ledger location changed after signed readiness verification")
    marker = _authorization_marker(request_hash, ledger)
    record = canonical_json({
        "schema_version": "athena.one-run-authorization-consumption.v1",
        "request_sha256": request_hash,
        "evaluation_id": evaluation_id,
        "source_commit": source_commit,
        "consumed_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }) + b"\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        descriptor = os.open(marker, flags, 0o400)
    except FileExistsError as exc:
        raise OSError("this one-run authorization has already been consumed") from exc
    try:
        with os.fdopen(descriptor, "wb", closefd=True) as stream:
            stream.write(record)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.chmod(marker, 0o400)
        except OSError:
            # The external WORM control is authoritative; filesystem mode is
            # only an additional local safeguard.
            pass
        if os.name == "posix":
            directory_fd = os.open(ledger, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    except Exception:
        # Never remove the exclusive marker after a partial write: it safely
        # burns the authorization and prevents an ambiguous replay retry.
        raise
    return sha256(record)


def _finding(checks: list[dict[str, Any]], code: str, ok: bool, detail: str) -> None:
    checks.append({"code": code, "status": "PASS" if ok else "BLOCKED", "detail": detail})


def _recompute_gap_diagnostics(signal_bytes: bytes, candles: tuple[Any, ...],
                               interval_minutes: int, parse_issues: tuple[Mapping[str, Any], ...],
                               selected_events: tuple[Any, ...]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Recompute frozen gap counts without reading the forward_outcomes column."""
    from .frozen_signal_ingestion import _strict_bool, _utc_timestamp
    candle_times = {candle.timestamp for candle in candles}
    gaps = []
    for left, right in zip(candles, candles[1:]):
        delta = right.timestamp - left.timestamp
        if delta.total_seconds() > interval_minutes * 60:
            gaps.append({
                "previous_observed": left.timestamp.isoformat().replace("+00:00", "Z"),
                "next_observed": right.timestamp.isoformat().replace("+00:00", "Z"),
                "missing_intervals": int(delta.total_seconds() // (interval_minutes * 60)) - 1,
            })
    valid_ids = {str(event.signal_id) for event in selected_events}
    raw = csv.DictReader(io.StringIO(signal_bytes.decode("utf-8-sig")))
    rows = []
    for row in raw:
        selected = _strict_bool(row.get("ensemble_selected"), "ensemble_selected")
        timestamp = _utc_timestamp(row.get("timestamp"), "timestamp")
        available = _utc_timestamp(row.get("available_at"), "available_at")
        rows.append((row, selected, timestamp, available))
    first_after = None
    if gaps:
        first_after = _utc_timestamp(gaps[0]["next_observed"], "gap endpoint")
    missing_ranges = [
        (left.timestamp + timedelta(minutes=interval_minutes), right.timestamp)
        for left, right in zip(candles, candles[1:])
        if right.timestamp - left.timestamp > timedelta(minutes=interval_minutes)
    ]
    gap_rows = [(row, selected, timestamp, available) for row, selected, timestamp, available in rows
                if str(row.get("gap_id", "")).strip()]
    selected_gap = [(row, selected, timestamp, available) for row, selected, timestamp, available in gap_rows
                    if selected]
    missing_next = []
    ambiguous = []
    inside_gap = 0
    selected_before = selected_after = postgap_valid = 0
    for row, selected, timestamp, available in rows:
        next_exists = timestamp + timedelta(minutes=interval_minutes) in candle_times
        source_exists = timestamp in candle_times
        if selected and not next_exists:
            missing_next.append(row)
        if selected and (not source_exists or available != timestamp + timedelta(minutes=interval_minutes)):
            ambiguous.append(row)
        if any(start <= timestamp < end for start, end in missing_ranges):
            inside_gap += 1
        if gaps:
            if selected and timestamp < first_after:
                selected_before += 1
            if selected and timestamp >= first_after:
                selected_after += 1
                if (source_exists and available == timestamp + timedelta(minutes=interval_minutes)
                        and next_exists and str(row.get("signal_id")) in valid_ids):
                    postgap_valid += 1
    counts = {
        "raw_signal_rows": len(rows),
        "selected_signals": sum(selected for _, selected, _, _ in rows),
        "nonselected_signals": sum(not selected for _, selected, _, _ in rows),
        "canonical_selected_parser_accepted": len(selected_events),
        "canonical_selected_parser_issue_rows": len(parse_issues),
        "gap_tagged_signals": len(gap_rows),
        "selected_gap_tagged_signals": len(selected_gap),
        "unselected_gap_tagged_signals": len(gap_rows) - len(selected_gap),
        "selected_exact_next_execution_candle_missing": len(missing_next),
        "selected_post_gap_valid_execution": postgap_valid,
        "selected_other_admission_rejections": len(parse_issues),
        "selected_timing_ambiguities": len(ambiguous),
        "selected_before_discontinuity": selected_before,
        "selected_after_discontinuity": selected_after,
        "signal_timestamps_inside_missing_interval": inside_gap,
    }
    return gaps, counts


def check_readiness(
    *, request_bytes: bytes, evidence_bytes: bytes | None, trust_bundle_bytes: bytes | None,
    expected_trust_bundle_sha256: str | None, now_utc: datetime | None = None,
    repo_root: str | Path | None = None,
) -> GateResult:
    """Check all readiness gates without starting evaluation or writing files.

    Missing/untrusted evidence is reported as BLOCKED. Malformed request data is
    a hard error. The trust bundle's expected hash must come from the restricted
    launcher/image, not from the request or evidence package.
    """
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() != timedelta(0):
        raise ReadinessError("readiness clock must be timezone-aware UTC")
    request = _json_no_duplicates(request_bytes, "readiness request")
    root = Path(repo_root or Path(__file__).resolve().parents[1]).resolve()
    _schema(request, root / "schemas" / "athena_evaluation_readiness_request_v1.schema.json",
            "readiness request")
    checks: list[dict[str, Any]] = []
    _finding(checks, "REQUEST_CANONICAL", request_bytes in (canonical_json(request), canonical_json(request) + b"\n"),
             "request uses canonical JSON serialization" if request_bytes in (canonical_json(request), canonical_json(request) + b"\n")
             else "request bytes are not canonical")
    request_hash = sha256(canonical_json(request))
    binding: dict[str, Any] = {
        "evaluation_id": request["evaluation_id"], "scope": request["scope"],
        "request_sha256": request_hash, "gap_policy": request["gap_policy"],
    }
    authorization_ledger: Path | None = None
    try:
        authorization_ledger = _authorization_ledger_path(root)
        marker = _authorization_marker(request_hash, authorization_ledger)
        marker_unused = not marker.exists() and not marker.is_symlink()
        _finding(checks, "ONE_RUN_AUTHORIZATION_UNUSED", marker_unused,
                 "no durable consumption record exists for this exact signed request" if marker_unused
                 else "the exact one-run authorization has already been consumed")
        binding["authorization_ledger_locator"] = str(authorization_ledger)
    except Exception as exc:
        _finding(checks, "ONE_RUN_AUTHORIZATION_UNUSED", False, str(exc))
    current_hashes: dict[str, str] = {}
    manifest: dict[str, Any] | None = None
    file_map = {
        "signals": request["signals_path"], "metadata": request["metadata_path"],
        "candles": request["candles_path"], "input_manifest": request["input_manifest_path"],
    }
    for name, path_value in file_map.items():
        try:
            _path, content = _regular_bytes(path_value, name)
            current_hashes[name] = sha256(content)
            _finding(checks, f"INPUT_PRESENT_{name.upper()}", True,
                     f"{name} is a regular non-symlink file")
            if name == "input_manifest":
                candidate = _json_no_duplicates(content, "original input manifest")
                _schema(candidate, root / "schemas" / "athena_frozen_signal_input_manifest_v1.schema.json",
                        "original input manifest")
                manifest = candidate
        except Exception as exc:
            _finding(checks, f"INPUT_PRESENT_{name.upper()}", False, str(exc))
    binding["input_hashes"] = {name: current_hashes[name] for name in ("signals", "metadata", "candles")
                               if name in current_hashes}
    binding["input_manifest_sha256"] = current_hashes.get("input_manifest")
    frozen_hashes_match = all(current_hashes.get(name) == digest
                              for name, digest in FROZEN_INPUT_HASHES.items())
    _finding(checks, "FROZEN_DATASET_IDENTITY", frozen_hashes_match,
             "all three frozen data files match the approved full SHA-256 identities" if frozen_hashes_match
             else "one or more frozen data files are absent or differ from the approved hashes")
    config_hash_valid = sha256(canonical_json(request["configuration_record"])) == request["configuration_sha256"]
    config_policy_matches = request["configuration_record"].get("market_gap_policy") == request["gap_policy"]
    config_frozen = (request["configuration_record"].get("configuration_file_sha256") is None
                     and request["configuration_sha256"] == FROZEN_CONFIGURATION_HASHES.get(request["gap_policy"]))
    _finding(checks, "CONFIGURATION_IDENTITY", config_hash_valid and config_policy_matches and config_frozen,
             "configuration digest matches the frozen Phase 9 defaults and gap policy" if config_hash_valid and config_policy_matches and config_frozen
             else "configuration differs from the frozen Phase 9 defaults or its digest/policy is inconsistent")
    try:
        _gap_path, gap_bytes = _regular_bytes(request["gap_impact_report_path"], "gap impact report")
        gap_hash_matches = sha256(gap_bytes) == request["gap_impact_report_sha256"]
        gap_report = _json_no_duplicates(gap_bytes, "gap impact report")
        gap_report_inputs = gap_report.get("source_files", {})
        gap_inputs_match = all(
            gap_report_inputs.get(file_name, {}).get("sha256") == current_hashes.get(name)
            for name, file_name in (("signals", "signals.csv"), ("metadata", "signal_capture_metadata"),
                                    ("candles", "combined.csv"))
        )
        gap_report_ok = gap_hash_matches and gap_inputs_match
        _finding(checks, "GAP_DIAGNOSTIC_PINNED", gap_report_ok,
                 "gap report hash and referenced frozen input hashes match" if gap_report_ok
                 else "gap report is missing, changed, or refers to different frozen input bytes")
    except Exception as exc:
        gap_report = None
        _finding(checks, "GAP_DIAGNOSTIC_PINNED", False, str(exc))
    m3_artifact_hash = None
    try:
        _m3_path, m3_bytes = _regular_bytes(request["m3_readiness_artifact_path"], "M3 readiness artifact")
        m3_artifact_hash = sha256(m3_bytes)
        binding["m3_evidence_sha256"] = m3_artifact_hash
        _finding(checks, "M3_EVIDENCE_BYTES_PRESENT", True,
                 "M3 readiness artifact is present and its bytes are hash-bound")
    except Exception as exc:
        _finding(checks, "M3_EVIDENCE_BYTES_PRESENT", False, str(exc))
    m4_report_hash = None
    try:
        _m4_path, m4_bytes = _regular_bytes(request["m4_qualification_report_path"], "M4 qualification report")
        m4_report_hash = sha256(m4_bytes)
        binding["m4_report_sha256"] = m4_report_hash
        _finding(checks, "M4_REPORT_BYTES_PRESENT", True,
                 "M4 qualification report is present and its bytes are hash-bound")
    except Exception as exc:
        _finding(checks, "M4_REPORT_BYTES_PRESENT", False, str(exc))
    isolation_artifact_hash = None
    try:
        _isolation_path, isolation_bytes = _regular_bytes(
            request["isolation_evidence_path"], "immutable isolation evidence archive",
        )
        isolation_artifact_hash = sha256(isolation_bytes)
        binding["isolation_evidence_sha256"] = isolation_artifact_hash
        _finding(checks, "ISOLATION_EVIDENCE_ARCHIVED", True,
                 "independent isolation/adversarial evidence bytes are present and hash-bound")
    except Exception as exc:
        _finding(checks, "ISOLATION_EVIDENCE_ARCHIVED", False, str(exc))
    manifest_matches_files = manifest is not None and all(
        current_hashes.get(name) == manifest.get(field)
        for name, field in (("signals", "signals_sha256"), ("metadata", "metadata_sha256"),
                            ("candles", "candles_sha256"))
    ) and all(current_hashes.get(name) == digest for name, digest in FROZEN_INPUT_HASHES.items())
    gaps: list[dict[str, Any]] | None = None
    recomputed_counts: dict[str, int] | None = None
    if manifest_matches_files:
        try:
            from .frozen_signal_ingestion import _parse_candles, _parse_signals, FrozenSignalIngestionConfig
            candle_bytes = Path(request["candles_path"]).read_bytes()
            signal_bytes = Path(request["signals_path"]).read_bytes()
            candle_interval = int(manifest["candle_interval_minutes"])
            candles = _parse_candles(candle_bytes, candle_interval)
            # Parse selected fields with the canonical input parser. It does not
            # access forward_outcomes; no execution or labels are calculated.
            candle_by_time = {row.timestamp: row for row in candles}
            selected, _raw, _excluded, parse_issues = _parse_signals(
                signal_bytes, signal_sha=current_hashes["signals"],
                candle_sha=current_hashes["candles"], candle_by_time=candle_by_time,
                interval_minutes=candle_interval, config=FrozenSignalIngestionConfig(),
            )
            gaps, recomputed_counts = _recompute_gap_diagnostics(
                signal_bytes, candles, candle_interval, parse_issues, selected,
            )
            _finding(checks, "FROZEN_INPUT_ADMISSION", not parse_issues,
                     "canonical Phase 4 selected-signal validation passes" if not parse_issues
                     else f"canonical selected-signal parser rejected {len(parse_issues)} records")
        except Exception as exc:
            _finding(checks, "FROZEN_INPUT_ADMISSION", False, f"cannot verify frozen admission: {exc}")
    else:
        _finding(checks, "FROZEN_INPUT_ADMISSION", False,
                 "canonical admission waits for original manifest and exact committed input hashes")
    if recomputed_counts is not None and gap_report is not None:
        report_counts = gap_report.get("counts", {})
        count_keys = tuple(recomputed_counts)
        counts_match = all(report_counts.get(key) == recomputed_counts[key] for key in count_keys)
        report_gaps = gap_report.get("discontinuities", [])
        normalized_report_gaps = [
            {"previous_observed": row.get("previous_observed"),
             "next_observed": row.get("next_observed"),
             "missing_intervals": row.get("missing_15m_intervals")}
            for row in report_gaps
        ]
        _finding(checks, "GAP_DIAGNOSTICS_REPRODUCED", counts_match and normalized_report_gaps == gaps,
                 "gap counts and discontinuity endpoints reproduce from the pinned inputs" if counts_match and normalized_report_gaps == gaps
                 else "gap report counts/endpoints do not reproduce from the exact frozen input bytes")
    else:
        _finding(checks, "GAP_DIAGNOSTICS_REPRODUCED", False,
                 "gap diagnostics cannot be reproduced until the original manifest and input hashes validate")
    if gaps is not None:
        gap_summary_hash = sha256(canonical_json(gaps))
        binding["market_gaps"] = gaps
        binding["market_gaps_sha256"] = gap_summary_hash
        if request["gap_policy"] == "strict-continuity.v1" and gaps:
            _finding(checks, "GAP_POLICY_CAN_ADMIT_STREAM", False,
                     "strict-continuity.v1 rejects the observed candle discontinuity")
        elif request["gap_policy"] == "flat-account-continuation.v1" and gaps == [
                {"previous_observed": "2025-08-13T23:45:00Z",
                 "next_observed": "2025-08-15T00:00:00Z", "missing_intervals": 96}]:
            _finding(checks, "GAP_POLICY_CAN_ADMIT_STREAM", True,
                     "proposed gap policy can admit only this exact gap, subject to signed owner permission and a flat account")
        elif request["gap_policy"] == "strict-continuity.v1":
            _finding(checks, "GAP_POLICY_CAN_ADMIT_STREAM", True,
                     "strict continuity accepts the fully contiguous candle timeline")
        else:
            _finding(checks, "GAP_POLICY_CAN_ADMIT_STREAM", False,
                     "proposed continuation is restricted to the reviewed single 96-interval gap")
    else:
        _finding(checks, "GAP_POLICY_CAN_ADMIT_STREAM", False,
                 "continuity cannot be assessed until the original manifest and pinned candle bytes validate")
    if manifest is None:
        _finding(checks, "ORIGINAL_MANIFEST_VALID", False,
                 "original frozen input manifest is missing or invalid; no reconstruction is permitted")
    else:
        expected = {
            "signals": manifest["signals_sha256"], "metadata": manifest["metadata_sha256"],
            "candles": manifest["candles_sha256"],
        }
        matches = all(current_hashes.get(name) == value for name, value in expected.items())
        _finding(checks, "FROZEN_INPUT_HASHES_MATCH", matches,
                 "manifest commitments match exact signal, metadata, and candle bytes" if matches
                 else "one or more frozen input hashes differ from the original manifest")
        _finding(checks, "FROZEN_SCHEMA_VERSIONS_SUPPORTED",
                 manifest.get("signal_schema_version") == "athena.frozen_signal_csv.v1"
                 and manifest.get("metadata_schema_version") == "athena.frozen-signal-capture-metadata.v1"
                 and manifest.get("candle_schema_version") == "athena.ohlcv.csv.v1",
                 "input manifest schema versions are supported")
    try:
        source_commit, dirty = _source_state(root)
        source_ok = source_commit == request["source_commit"] and not dirty
        binding["source_commit"] = source_commit
        binding["source_dirty"] = dirty
        _finding(checks, "SOURCE_REVISION_CLEAN", source_ok,
                 "source commit matches request and worktree is clean" if source_ok
                 else "source commit mismatch or dirty worktree")
    except Exception as exc:
        _finding(checks, "SOURCE_REVISION_CLEAN", False, f"cannot verify source revision: {exc}")

    try:
        trust_hash_ok = (trust_bundle_bytes is not None and expected_trust_bundle_sha256 is not None
                         and re.fullmatch(r"[a-f0-9]{64}", expected_trust_bundle_sha256) is not None
                         and sha256(trust_bundle_bytes) == expected_trust_bundle_sha256)
        _finding(checks, "TRUST_ROOT_PINNED", trust_hash_ok,
                 "external trust bundle matches launcher-pinned SHA-256" if trust_hash_ok
                 else f"missing trust bundle or {TRUST_HASH_ENV} pin")
        if not trust_hash_ok:
            raise ValueError("independent trust bundle hash pin is missing or mismatched")
        trust = _json_no_duplicates(trust_bundle_bytes, "trust bundle")
        if canonical_json(trust) != trust_bundle_bytes:
            raise ValueError("trust bundle must use canonical JSON bytes")
        _schema(trust, root / "schemas" / "athena_evaluation_gate_trust_v1.schema.json", "trust bundle")
        if set(trust["roles"]) != set(_ROLES):
            raise ValueError("trust bundle must pin exactly the six required authority roles")
        key_ids = [trust["roles"][role]["key_id"] for role in _ROLES]
        if len(key_ids) != len(set(key_ids)):
            raise ValueError("each authority role must use a distinct signing key")
        public_keys = [
            base64.b64decode(trust["roles"][role]["public_key_base64"], validate=True)
            for role in _ROLES
        ]
        if len(public_keys) != len(set(public_keys)):
            raise ValueError("authority roles must not reuse the same Ed25519 public key")
    except Exception as exc:
        trust = None
        if not any(item["code"] == "TRUST_ROOT_PINNED" for item in checks):
            _finding(checks, "TRUST_ROOT_PINNED", False, str(exc))
        _finding(checks, "SIGNED_GATE_EVIDENCE", False, str(exc))

    evidence: dict[str, Any] | None = None
    if evidence_bytes is not None and trust is not None:
        try:
            evidence = _json_no_duplicates(evidence_bytes, "gate evidence")
            if canonical_json(evidence) != evidence_bytes:
                raise ValueError("gate evidence bundle must use canonical JSON bytes")
            _schema(evidence, root / "schemas" / "athena_evaluation_gate_evidence_v1.schema.json",
                    "gate evidence")
            payloads = {}
            signing_ids = set()
            for role in _ROLES:
                record = evidence["records"][role]
                payload = _verify_record(record, role, trust, now)
                signing_ids.add(record["signing_key_id"])
                payloads[role] = payload
                expected_hash = expected_trust_bundle_sha256
                if payload.get("request_sha256") != request_hash:
                    raise ValueError(f"{role} record is not bound to this exact request")
                if payload.get("expected_trust_bundle_sha256") != expected_hash:
                    raise ValueError(f"{role} record names a different trust root")
            if len(signing_ids) != len(_ROLES):
                raise ValueError("authority signatures must be independent across all six roles")
            _validate_payloads(payloads, binding, request, manifest, gap_report)
            _finding(checks, "SIGNED_GATE_EVIDENCE", True,
                     "all six authority records are canonical, trusted, current, and request-bound")
            _finding(checks, "MANIFEST_PROVENANCE_AUTHENTICATED", True,
                     "custodian signature authenticates the original manifest")
            _finding(checks, "GAP_POLICY_AUTHORIZED", True,
                     "protocol-owner signature authorizes the requested gap policy")
            _finding(checks, "LINUX_ISOLATION_VERIFIED", True,
                     "independent signed VM attestation and required adversarial results verified")
            _finding(checks, "HOLDOUT_ISOLATION_VERIFIED", True,
                     "signed VM evidence confirms the holdout is unmounted and inaccessible")
            _finding(checks, "M3_PREREQUISITES_READY", True,
                     "signed M3 readiness evidence matches the accepted M3 implementation")
            _finding(checks, "M4_QUALIFICATION_READY", True,
                     "signed M4 authorization/report matches the approved amendment")
            _finding(checks, "EVALUATION_AUTHORIZED", True,
                     "separate signed one-run authorization matches this evaluation ID")
        except Exception as exc:
            evidence = None
            _finding(checks, "SIGNED_GATE_EVIDENCE", False, str(exc))
            for code in ("MANIFEST_PROVENANCE_AUTHENTICATED", "GAP_POLICY_AUTHORIZED",
                         "LINUX_ISOLATION_VERIFIED", "HOLDOUT_ISOLATION_VERIFIED", "M3_PREREQUISITES_READY",
                         "M4_QUALIFICATION_READY", "EVALUATION_AUTHORIZED"):
                _finding(checks, code, False, "required signed evidence could not be fully verified")
    else:
        _finding(checks, "SIGNED_GATE_EVIDENCE", False,
                 "signed custodian, protocol-owner, isolation, M3, M4, or run authorization evidence is missing")
        for code in ("MANIFEST_PROVENANCE_AUTHENTICATED", "GAP_POLICY_AUTHORIZED",
                     "LINUX_ISOLATION_VERIFIED", "HOLDOUT_ISOLATION_VERIFIED", "M3_PREREQUISITES_READY",
                     "M4_QUALIFICATION_READY", "EVALUATION_AUTHORIZED"):
            _finding(checks, code, False, "required signed evidence is missing or the trust root is unavailable")

    # Output paths are exclusive and cannot alias any frozen input.
    output_path = Path(request["output_path"]).expanduser().absolute()
    inputs = [Path(value).expanduser().resolve() for value in file_map.values()]
    output_ok = (not output_path.exists() and not output_path.is_symlink()
                 and output_path.resolve() not in inputs)
    _finding(checks, "OUTPUT_PATH_EXCLUSIVE", output_ok,
             "output target does not exist and does not alias a frozen input" if output_ok
             else "output path exists, is a symlink, or aliases a frozen input")

    status = "READY" if checks and all(item["status"] == "PASS" for item in checks) else "NO_GO"
    return GateResult(status, request.get("evaluation_id"), tuple(checks), binding)


def _validate_payloads(payloads: Mapping[str, Mapping[str, Any]], binding: Mapping[str, Any],
                       request: Mapping[str, Any], manifest: Mapping[str, Any] | None,
                       gap_report: Mapping[str, Any] | None) -> None:
    if manifest is None:
        raise ValueError("signed attestations cannot waive the missing original manifest")
    common = {
        "request_sha256": binding["request_sha256"],
        "evaluation_id": request["evaluation_id"],
        "scope": request["scope"],
        "input_manifest_sha256": binding["input_manifest_sha256"],
        "input_hashes": binding["input_hashes"],
        "configuration_sha256": request["configuration_sha256"],
        "source_commit": request["source_commit"],
        "gap_policy": request["gap_policy"],
        "gap_impact_report_sha256": request["gap_impact_report_sha256"],
        "market_gaps_sha256": binding.get("market_gaps_sha256"),
        "m3_evidence_sha256": binding.get("m3_evidence_sha256"),
        "m4_report_sha256": binding.get("m4_report_sha256"),
        "isolation_evidence_sha256": binding.get("isolation_evidence_sha256"),
        "holdout_access": False,
    }
    for role, payload in payloads.items():
        if any(payload.get(key) != value for key, value in common.items()):
            raise ValueError(f"{role} record does not bind the exact inputs, config, code, policy, and scope")
    provenance = payloads["manifest_custodian"]
    if (provenance.get("status") != "ORIGINAL_AUTHENTICATED"
            or provenance.get("source_capture_approval_id") in (None, "")):
        raise ValueError("custodian has not authenticated the original manifest provenance")
    gap = payloads["protocol_owner"]
    if request["gap_policy"] == "flat-account-continuation.v1":
        required_gap = {
            "status": "AUTHORIZED_FOR_THIS_EXPERIMENT", "flat_account_required": True,
            "fail_closed_if_nonflat": True, "synthetic_candles": False,
            "inferred_executions": False, "inferred_funding": False,
            "delayed_signals": False, "conditional_on_observed_stream": True,
        }
        if any(gap.get(key) != value for key, value in required_gap.items()):
            raise ValueError("protocol owner has not authorized the exact proposed gap-policy semantics")
        counts = (gap_report or {}).get("counts", {})
        if (counts.get("gap_tagged_signals") != 7897
                or counts.get("selected_gap_tagged_signals") != 4315
                or counts.get("selected_exact_next_execution_candle_missing") != 0
                or counts.get("selected_post_gap_valid_execution") != 4315
                or counts.get("signal_timestamps_inside_missing_interval") != 0):
            raise ValueError("pinned gap report does not confirm the reviewed gap impact counts")
    elif request["gap_policy"] != "strict-continuity.v1":
        raise ValueError("unsupported replay gap policy")
    elif gap.get("status") != "STRICT_POLICY_CONFIRMED":
        raise ValueError("protocol owner has not confirmed the frozen strict continuity policy")
    environment = payloads["independent_verifier"]
    if (environment.get("status") != "VERIFIED" or environment.get("platform") != "linux_vm"
            or not environment.get("hypervisor_boundary")
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", str(environment.get("image_digest", "")))
            or not all(re.fullmatch(r"[a-f0-9]{64}", str(environment.get(key, "")))
                       for key in ("provisioning_recipe_sha256", "host_config_sha256",
                                   "guest_config_sha256", "adversarial_evidence_sha256"))
            or environment.get("adversarial_evidence_sha256") != binding.get("isolation_evidence_sha256")
            or environment.get("evidence_retention_status") != "WORM_IMMUTABLE"
            or not environment.get("evidence_locator")
            or environment.get("authorization_ledger_retention_status") != "WORM_IMMUTABLE"
            or environment.get("authorization_ledger_locator") != binding.get("authorization_ledger_locator")
            or environment.get("network") != "disabled"
            or environment.get("credentials_present") is not False
            or environment.get("input_mount") != "read_only"
            or environment.get("output_mount") != "bounded_exclusive"
            or environment.get("holdout_mounted") is not False
            or environment.get("resource_limits") != _RESOURCE_LIMITS
            or not isinstance(environment.get("adversarial_tests"), dict)
            or any(environment["adversarial_tests"].get(name) is not True for name in _ADVERSARIAL_TESTS)):
        raise ValueError("independent Linux VM proof lacks a required isolation or adversarial control")
    runtime_ok = (
        sys.platform == "linux"
        and os.environ.get("ATHENA_RESTRICTED_VM_VERIFIED") == "1"
        and os.environ.get("ATHENA_RESTRICTED_VM_IMAGE_DIGEST") == environment.get("image_digest")
        and os.environ.get("ATHENA_RESTRICTED_VM_INSTANCE_ID") == environment.get("vm_instance_id")
    )
    if not runtime_ok:
        raise ValueError("current process is not running under the independently attested restricted Linux launcher")
    m3 = payloads["m3_attestor"]
    if (m3.get("status") != "READY" or m3.get("m3_source_commit") != ACCEPTED_M3_COMMIT
            or any(m3.get(name) is not True for name in (
                "m1_registry_verified", "m2_checkpoint_verified", "admission_verified",
                "lifecycle_recovery_verified", "provenance_limitation_acknowledged",
                "evaluation_gate_verified", "holdout_inaccessible"))
            or m3.get("m3_evidence_sha256") != binding.get("m3_evidence_sha256")
            or not re.fullmatch(r"[a-f0-9]{64}", str(m3.get("m3_evidence_sha256", "")))):
        raise ValueError("M3 readiness evidence is incomplete or not bound to the accepted M3 implementation")
    m4 = payloads["m4_attestor"]
    if (m4.get("status") != "READY" or m4.get("m4_source_commit") != ACCEPTED_M4_COMMIT
            or m4.get("amendment_id") != M0_BONFERRONI_AMENDMENT_ID
            or m4.get("amendment_document_sha256") != M0_BONFERRONI_DOCUMENT_SHA256
            or m4.get("qualification_authorized") is not True
            or m4.get("family_validation_complete") is not True
            or m4.get("bootstrap_validity_limitation_acknowledged") is not True
            or m4.get("qualification_outcome") not in ("QUALIFIED", "NO_QUALIFYING_CANDIDATE")
            or m4.get("m4_report_sha256") != binding.get("m4_report_sha256")
            or not re.fullmatch(r"[a-f0-9]{64}", str(m4.get("m4_report_sha256", "")))):
        raise ValueError("M4 qualification is not complete/authorized under the pinned approved amendment")
    authorization = payloads["evaluation_authorizer"]
    if (authorization.get("status") != "AUTHORIZED_ONE_RUN"
            or authorization.get("action") != "AUTHORIZE_PHASE9_HISTORICAL_REPLAY"
            or authorization.get("holdout_access") is not False
            or authorization.get("evaluation_id") != request["evaluation_id"]
            or authorization.get("request_sha256") != binding["request_sha256"]):
        raise ValueError("separate exact-scope historical replay authorization is absent")


def format_human_report(result: GateResult) -> str:
    lines = [
        "# Evaluation Infrastructure Readiness", "",
        f"**Status:** {result.status}",
        f"**Evaluation ID:** {result.evaluation_id or 'invalid'}",
        "**Evaluation started:** no", "**Holdout accessed:** no", "",
        "| Gate | Result | Detail |", "|---|---|---|",
    ]
    for row in result.checks:
        detail = str(row["detail"]).replace("|", "\\|")
        lines.append(f"| `{row['code']}` | **{row['status']}** | {detail} |")
    if result.blockers:
        lines.extend(["", "## Blockers", ""])
        lines.extend(f"- `{code}`" for code in result.blockers)
    lines.append("")
    return "\n".join(lines)


def write_readiness_report(result: GateResult, report_dir: str | Path) -> tuple[Path, Path]:
    """Exclusively publish check output; this function does not execute evaluation."""
    target = Path(report_dir).expanduser().absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("readiness report directory already exists")
    target.mkdir(parents=True, exist_ok=False)
    json_path, md_path = target / "readiness.json", target / "readiness.md"
    json_path.write_bytes(canonical_json(result.as_dict()) + b"\n")
    md_path.write_text(format_human_report(result), encoding="utf-8", newline="\n")
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check evaluation prerequisites only; this command never starts replay or M3/M4 evaluation."
    )
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--evidence", type=Path,
                        help="external signed evidence bundle; missing evidence is reported as NO_GO")
    parser.add_argument("--trust-bundle", type=Path,
                        help="external independently pinned trust bundle")
    parser.add_argument("--report-dir", required=True, type=Path,
                        help="new exclusive directory for machine and human gate reports")
    args = parser.parse_args(argv)
    try:
        request_bytes = args.request.read_bytes()
        evidence_bytes = args.evidence.read_bytes() if args.evidence else None
        root = Path(__file__).resolve().parents[1]
        trust_bytes = (load_external_trust_bundle(args.trust_bundle, root)
                       if args.trust_bundle else None)
        expected_hash = os.environ.get(TRUST_HASH_ENV)
        result = check_readiness(
            request_bytes=request_bytes, evidence_bytes=evidence_bytes,
            trust_bundle_bytes=trust_bytes, expected_trust_bundle_sha256=expected_hash,
            repo_root=root,
        )
        json_path, md_path = write_readiness_report(result, args.report_dir)
    except Exception as exc:
        print(f"evaluation readiness check failed: {exc}", file=__import__("sys").stderr)
        return 2
    print(f"{result.status}: {json_path}; {md_path}")
    return 0 if result.status == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
