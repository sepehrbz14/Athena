"""Synthetic signed-gate fixture helpers; never used by production code."""
from __future__ import annotations

import base64
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from crypto_bot.evaluation_readiness import (
    ACCEPTED_M3_COMMIT, ACCEPTED_M4_COMMIT, M0_BONFERRONI_AMENDMENT_ID,
    M0_BONFERRONI_DOCUMENT_SHA256, _ADVERSARIAL_TESTS, _DOMAIN,
    _RESOURCE_LIMITS, canonical_json, sha256,
)
from crypto_bot.frozen_signal_ingestion import (
    FrozenSignalIngestionConfig, _parse_candles, _parse_signals,
)
from crypto_bot.portfolio_simulator import PortfolioRiskConfig


ROLES = ("manifest_custodian", "protocol_owner", "independent_verifier",
         "m3_attestor", "m4_attestor", "evaluation_authorizer")


def write_signed_gate(root: Path, *, signal_path: Path, metadata_path: Path,
                      candles_path: Path, input_manifest_path: Path,
                      gap_policy: str = "strict-continuity.v1",
                      output_path: Path | None = None) -> dict:
    """Create an internally consistent, synthetic all-green gate for unit tests."""
    input_bytes = {
        "signals": signal_path.read_bytes(),
        "metadata": metadata_path.read_bytes(),
        "candles": candles_path.read_bytes(),
        "input_manifest": input_manifest_path.read_bytes(),
    }
    hashes = {key: sha256(value) for key, value in input_bytes.items()}
    config = PortfolioRiskConfig(candle_minutes=15)
    config_record = {
        "portfolio": asdict(config),
        "risk_budget_usdt": float(config.max_entry_risk_usdt),
        "configuration_file_sha256": None,
        "market_gap_policy": gap_policy,
    }
    config_hash = sha256(canonical_json(config_record))
    commit = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True,
                             text=True).stdout.strip()
    report_path = root / "gap_impact.json"
    candles = _parse_candles(input_bytes["candles"], 15)
    selected, _raw, _excluded, issues = _parse_signals(
        input_bytes["signals"], signal_sha=hashes["signals"], candle_sha=hashes["candles"],
        candle_by_time={c.timestamp: c for c in candles}, interval_minutes=15,
        config=FrozenSignalIngestionConfig(),
    )
    from crypto_bot.evaluation_readiness import _recompute_gap_diagnostics
    gaps, counts = _recompute_gap_diagnostics(input_bytes["signals"], candles, 15, issues, selected)
    report = {
        "source_files": {
            "signals.csv": {"sha256": hashes["signals"]},
            "signal_capture_metadata": {"sha256": hashes["metadata"]},
            "combined.csv": {"sha256": hashes["candles"]},
        },
        "counts": counts,
        "discontinuities": [{
            "previous_observed": row["previous_observed"],
            "next_observed": row["next_observed"],
            "missing_15m_intervals": row["missing_intervals"],
        } for row in gaps],
    }
    report_path.write_bytes(canonical_json(report))
    m3_artifact = root / "synthetic_m3_readiness.json"
    m4_report = root / "synthetic_m4_qualification.json"
    isolation_archive = root / "synthetic_isolation_evidence.tar"
    authorization_ledger = root / "authorization-ledger"
    authorization_ledger.mkdir(exist_ok=True)
    m3_artifact.write_bytes(b"synthetic M3 readiness evidence")
    m4_report.write_bytes(b"synthetic M4 report evidence")
    isolation_archive.write_bytes(b"synthetic independently retained isolation evidence")
    m3_hash, m4_hash = sha256(m3_artifact.read_bytes()), sha256(m4_report.read_bytes())
    isolation_hash = sha256(isolation_archive.read_bytes())
    request = {
        "schema_version": "athena.evaluation-readiness-request.v1",
        "evaluation_id": "synthetic-evaluation-001",
        "scope": "PHASE9_HISTORICAL_PORTFOLIO",
        "source_commit": commit,
        "gap_policy": gap_policy,
        "signals_path": str(signal_path.absolute()),
        "metadata_path": str(metadata_path.absolute()),
        "candles_path": str(candles_path.absolute()),
        "input_manifest_path": str(input_manifest_path.absolute()),
        "configuration_record": config_record,
        "configuration_sha256": config_hash,
        "gap_impact_report_path": str(report_path.absolute()),
        "gap_impact_report_sha256": sha256(report_path.read_bytes()),
        "isolation_evidence_path": str(isolation_archive.absolute()),
        "m3_readiness_artifact_path": str(m3_artifact.absolute()),
        "m4_qualification_report_path": str(m4_report.absolute()),
        "output_path": str((output_path or root / "replay-output").absolute()),
    }
    request_bytes = canonical_json(request) + b"\n"
    request_hash = sha256(canonical_json(request))
    trust_roles = {}
    private_keys = {}
    for role in ROLES:
        private = Ed25519PrivateKey.generate()
        public_bytes = private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw,
        )
        key_id = "synthetic-" + role
        private_keys[role] = (private, key_id)
        trust_roles[role] = {
            "key_id": key_id,
            "public_key_base64": base64.b64encode(public_bytes).decode("ascii"),
        }
    trust = {"schema_version": "athena.evaluation-gate-trust-bundle.v1",
             "bundle_id": "synthetic-gate-tests", "roles": trust_roles}
    trust_bytes = canonical_json(trust)
    trust_hash = sha256(trust_bytes)
    common = {
        "request_sha256": request_hash,
        "evaluation_id": request["evaluation_id"],
        "scope": request["scope"],
        "input_manifest_sha256": hashes["input_manifest"],
        "input_hashes": {"signals": hashes["signals"], "metadata": hashes["metadata"],
                         "candles": hashes["candles"]},
        "configuration_sha256": config_hash,
        "source_commit": commit,
        "gap_policy": gap_policy,
        "gap_impact_report_sha256": request["gap_impact_report_sha256"],
        "market_gaps_sha256": sha256(canonical_json(gaps)),
        "m3_evidence_sha256": m3_hash,
        "m4_report_sha256": m4_hash,
        "isolation_evidence_sha256": isolation_hash,
        "holdout_access": False,
        "expected_trust_bundle_sha256": trust_hash,
        "expires_at_utc": "2035-01-01T00:00:00Z",
    }
    payloads = {
        "manifest_custodian": {**common, "status": "ORIGINAL_AUTHENTICATED",
                               "source_capture_approval_id": "synthetic-source-record"},
        "protocol_owner": {**common, "status": "STRICT_POLICY_CONFIRMED"},
        "independent_verifier": {
            **common, "status": "VERIFIED", "platform": "linux_vm",
            "hypervisor_boundary": "synthetic-kvm-boundary", "image_digest": "sha256:" + "1" * 64,
            "provisioning_recipe_sha256": "2" * 64,
            "host_config_sha256": "3" * 64,
            "guest_config_sha256": "4" * 64,
            "adversarial_evidence_sha256": isolation_hash,
            "evidence_retention_status": "WORM_IMMUTABLE",
            "evidence_locator": "synthetic://immutable-isolation-evidence/001",
            "authorization_ledger_retention_status": "WORM_IMMUTABLE",
            "authorization_ledger_locator": str(authorization_ledger.resolve()),
            "vm_instance_id": "synthetic-vm-01", "network": "disabled",
            "credentials_present": False, "input_mount": "read_only",
            "output_mount": "bounded_exclusive", "holdout_mounted": False,
            "resource_limits": _RESOURCE_LIMITS,
            "adversarial_tests": {name: True for name in _ADVERSARIAL_TESTS},
        },
        "m3_attestor": {
            **common, "status": "READY", "m3_source_commit": ACCEPTED_M3_COMMIT,
            "m1_registry_verified": True, "m2_checkpoint_verified": True,
            "admission_verified": True, "lifecycle_recovery_verified": True,
            "provenance_limitation_acknowledged": True, "evaluation_gate_verified": True,
            "holdout_inaccessible": True, "m3_evidence_sha256": m3_hash,
        },
        "m4_attestor": {
            **common, "status": "READY", "m4_source_commit": ACCEPTED_M4_COMMIT,
            "amendment_id": M0_BONFERRONI_AMENDMENT_ID,
            "amendment_document_sha256": M0_BONFERRONI_DOCUMENT_SHA256,
            "qualification_authorized": True, "family_validation_complete": True,
            "bootstrap_validity_limitation_acknowledged": True,
            "qualification_outcome": "NO_QUALIFYING_CANDIDATE", "m4_report_sha256": m4_hash,
        },
        "evaluation_authorizer": {
            **common, "status": "AUTHORIZED_ONE_RUN",
            "action": "AUTHORIZE_PHASE9_HISTORICAL_REPLAY",
        },
    }
    records = {}
    for role, payload in payloads.items():
        private, key_id = private_keys[role]
        unsigned = {
            "schema_version": "athena.evaluation-gate-record.v1",
            "record_type": role, "signing_key_id": key_id, "payload": payload,
        }
        signature = private.sign(_DOMAIN + hashlib.sha256(canonical_json(unsigned)).digest())
        records[role] = {**unsigned, "signature_base64": base64.b64encode(signature).decode("ascii")}
    evidence_bytes = canonical_json({
        "schema_version": "athena.evaluation-readiness-evidence.v1", "records": records,
    })
    request_path = root / "readiness_request.json"
    evidence_path = root / "gate_evidence.json"
    trust_path = root / "external_trust.json"
    request_path.write_bytes(request_bytes)
    evidence_path.write_bytes(evidence_bytes)
    trust_path.write_bytes(trust_bytes)
    return {
        "request": request, "request_bytes": request_bytes,
        "request_path": request_path, "evidence_path": evidence_path,
        "trust_path": trust_path, "trust_bytes": trust_bytes, "trust_hash": trust_hash,
        "authorization_ledger": authorization_ledger,
        "evidence_bytes": evidence_bytes,
    }
