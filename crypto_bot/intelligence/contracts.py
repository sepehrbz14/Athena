"""Versioned, immutable contracts for model-neutral intelligence outputs.

These records carry evidence and provenance; they do not grant trading authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import re
import math
from typing import Any, Mapping


SCHEMA_VERSION = "athena.intelligence_assessment.v1"
SNAPSHOT_SCHEMA_VERSION = "athena.intelligence_snapshot.v1"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class AssessmentState(str, Enum):
    VALID = "valid"
    REJECTED = "rejected"
    UNAVAILABLE = "unavailable"


class EvidenceQualification(str, Enum):
    RESEARCH_ONLY = "research_only"
    SHADOW_ONLY = "shadow_only"
    INDEPENDENTLY_VALIDATED = "independently_validated"
    DECISION_ELIGIBLE = "decision_eligible"


def _utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be timezone-aware UTC")


@dataclass(frozen=True, slots=True)
class FrozenMapping:
    items: tuple[tuple[str, Any], ...]


@dataclass(frozen=True, slots=True)
class FrozenSequence:
    items: tuple[Any, ...]


def _freeze(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value): raise ValueError("non-finite numbers are not valid assessment JSON")
        return value
    if isinstance(value, Mapping):
        if any(not isinstance(k, str) for k in value): raise TypeError("assessment mapping keys must be strings")
        return FrozenMapping(tuple((k, _freeze(value[k])) for k in sorted(value)))
    if isinstance(value, (list, tuple)):
        return FrozenSequence(tuple(_freeze(v) for v in value))
    raise TypeError("assessment values must be JSON-compatible")


def _thaw(value: Any) -> Any:
    if isinstance(value, FrozenMapping): return {k: _thaw(v) for k, v in value.items}
    if isinstance(value, FrozenSequence): return [_thaw(x) for x in value.items]
    return value


@dataclass(frozen=True, slots=True)
class IntelligenceAssessment:
    component_id: str
    component_version: str
    model_sha256: str
    configuration_sha256: str
    dataset_id: str
    manifest_sha256: str
    instrument_id: str
    venue: str
    assessment_timestamp: datetime
    latest_source_observation_timestamp: datetime
    latest_input_availability_timestamp: datetime
    state: AssessmentState
    output: Any = None
    uncertainty: Any = None
    calibration_status: str = "not_applicable"
    evidence_qualification: EvidenceQualification = EvidenceQualification.RESEARCH_ONLY
    forecast_horizon_seconds: int | None = None
    limitations: tuple[str, ...] = ()
    rejection_reason: str | None = None
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        for field in ("assessment_timestamp", "latest_source_observation_timestamp", "latest_input_availability_timestamp"):
            _utc(getattr(self, field), field)
        if not all(isinstance(x, str) and x.strip() for x in (self.component_id, self.component_version, self.dataset_id, self.instrument_id, self.venue)):
            raise ValueError("component, dataset, instrument, venue and version identities are required")
        if not _SHA256.fullmatch(self.model_sha256) or not _SHA256.fullmatch(self.configuration_sha256) or not _SHA256.fullmatch(self.manifest_sha256):
            raise ValueError("model, configuration and manifest identities must be lowercase SHA-256")
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("unsupported assessment schema version")
        if self.latest_source_observation_timestamp > self.latest_input_availability_timestamp:
            raise ValueError("input availability cannot precede its source observation")
        if self.latest_input_availability_timestamp > self.assessment_timestamp:
            raise ValueError("future input availability is not point-in-time valid")
        if self.forecast_horizon_seconds is not None and (isinstance(self.forecast_horizon_seconds, bool) or self.forecast_horizon_seconds <= 0):
            raise ValueError("forecast horizon must be positive seconds")
        if self.state is AssessmentState.VALID:
            if self.output is None or self.rejection_reason is not None:
                raise ValueError("valid assessment requires output and no rejection reason")
        elif self.output is not None:
            raise ValueError("rejected/unavailable assessment cannot contain a usable output")
        if self.state is AssessmentState.REJECTED and not self.rejection_reason:
            raise ValueError("rejected assessment requires a reason")
        object.__setattr__(self, "output", _freeze(self.output))
        object.__setattr__(self, "uncertainty", _freeze(self.uncertainty))
        object.__setattr__(self, "limitations", tuple(self.limitations))

    def to_dict(self) -> dict[str, Any]:
        def dt(x: datetime) -> str: return x.isoformat().replace("+00:00", "Z")
        return {"schema_version": self.schema_version, "component_id": self.component_id,
                "component_version": self.component_version, "model_sha256": self.model_sha256,
                "configuration_sha256": self.configuration_sha256, "dataset_id": self.dataset_id,
                "manifest_sha256": self.manifest_sha256, "instrument_id": self.instrument_id, "venue": self.venue,
                "assessment_timestamp": dt(self.assessment_timestamp),
                "latest_source_observation_timestamp": dt(self.latest_source_observation_timestamp),
                "latest_input_availability_timestamp": dt(self.latest_input_availability_timestamp),
                "forecast_horizon_seconds": self.forecast_horizon_seconds, "state": self.state.value,
                "output": _thaw(self.output), "uncertainty": _thaw(self.uncertainty),
                "calibration_status": self.calibration_status,
                "evidence_qualification": self.evidence_qualification.value,
                "limitations": list(self.limitations), "rejection_reason": self.rejection_reason}


@dataclass(frozen=True, slots=True)
class IntelligenceSnapshot:
    snapshot_timestamp: datetime
    dataset_id: str
    instrument_id: str
    venue: str
    assessments: tuple[IntelligenceAssessment, ...]
    shadow_only: bool = True
    schema_version: str = SNAPSHOT_SCHEMA_VERSION
    snapshot_id: str = ""

    def __post_init__(self) -> None:
        _utc(self.snapshot_timestamp, "snapshot_timestamp")
        object.__setattr__(self, "assessments", tuple(self.assessments))
        if self.schema_version != SNAPSHOT_SCHEMA_VERSION or not self.shadow_only:
            raise ValueError("snapshots must use v1 schema and remain shadow_only")
        if not all(a.dataset_id == self.dataset_id and a.instrument_id == self.instrument_id and a.venue == self.venue for a in self.assessments):
            raise ValueError("snapshot assessments must share dataset and instrument identity")
        if any(a.assessment_timestamp > self.snapshot_timestamp for a in self.assessments):
            raise ValueError("future-dated assessment rejected")
        ids = [a.component_id for a in self.assessments]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate component assessment")
        if not self.snapshot_id:
            body = {"timestamp": self.snapshot_timestamp.isoformat(), "dataset": self.dataset_id,
                    "instrument": self.instrument_id, "venue": self.venue,
                    "assessments": [a.to_dict() for a in self.assessments], "shadow_only": True}
            object.__setattr__(self, "snapshot_id", hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest())

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "snapshot_id": self.snapshot_id,
                "snapshot_timestamp": self.snapshot_timestamp.isoformat().replace("+00:00", "Z"),
                "dataset_id": self.dataset_id, "instrument_id": self.instrument_id, "venue": self.venue,
                "assessments": [a.to_dict() for a in self.assessments], "shadow_only": True}

