"""Deterministic, non-actionable I1 strategy-suitability hypotheses.

This module reads immutable I0 snapshots and metadata from Athena's existing
strategy catalog. It never evaluates strategy signals or calls execution code.
Every I1 result abstains from selecting a strategy.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any

from ..regimes import MarketRegime
from ..strategies import StrategyEnsemble
from .capability_registry import CapabilityRegistry
from .contracts import AssessmentState, EvidenceQualification, IntelligenceAssessment, IntelligenceSnapshot


SCHEMA_VERSION = "athena.strategy_suitability.v1"
ENGINE_VERSION = "i1-shadow.1"
_MINIMUM_QUALIFICATION = EvidenceQualification.INDEPENDENTLY_VALIDATED


class SelectionStatus(str, Enum):
    ABSTAIN = "abstain"


@dataclass(frozen=True, slots=True)
class StrategyRequirements:
    """Evidence contract for a catalog strategy, not an instruction to trade."""

    required_component_ids: tuple[str, ...]
    allowed_regimes: tuple[str, ...]
    maximum_assessment_age_seconds: int = 3600
    minimum_qualification: EvidenceQualification = _MINIMUM_QUALIFICATION

    def __post_init__(self) -> None:
        object.__setattr__(self, "required_component_ids", tuple(self.required_component_ids))
        object.__setattr__(self, "allowed_regimes", tuple(self.allowed_regimes))
        if not self.required_component_ids or len(set(self.required_component_ids)) != len(self.required_component_ids):
            raise ValueError("strategy requirements need unique component IDs")
        if not self.allowed_regimes or len(set(self.allowed_regimes)) != len(self.allowed_regimes):
            raise ValueError("strategy requirements need unique allowed regimes")
        if (isinstance(self.maximum_assessment_age_seconds, bool)
                or not isinstance(self.maximum_assessment_age_seconds, int)
                or self.maximum_assessment_age_seconds < 0):
            raise ValueError("maximum assessment age must be nonnegative")
        if self.minimum_qualification is not _MINIMUM_QUALIFICATION:
            raise ValueError("I1 requires independently validated evidence and cannot lower the qualification floor")


@dataclass(frozen=True, slots=True)
class StrategyCandidate:
    strategy_id: str
    requirements: StrategyRequirements
    limitations: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "limitations", tuple(self.limitations))
        if not self.strategy_id or self.strategy_id.strip() != self.strategy_id:
            raise ValueError("strategy ID must be a nonempty canonical string")
        if not self.limitations or not all(isinstance(item, str) and item for item in self.limitations):
            raise ValueError("strategy limitations must be explicit")


_REQUIREMENTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "trend_following": (("btc.regime", "btc.trend"),
                        ("Uses higher-timeframe regime and trend context; entry and breakout conditions are not assessed.",)),
    "breakout": (("btc.regime", "btc.volatility", "btc.multi_signal"),
                  ("Range break, volume confirmation, ATR stop/target geometry, and execution conditions are not assessed.",)),
    "momentum": (("btc.regime", "btc.momentum", "btc.trend"),
                 ("The strategy's 12-bar trigger, signal direction, and execution conditions are not assessed.",)),
    "mean_reversion": (("btc.regime", "btc.trend", "btc.volatility"),
                       ("Range location, z-score trigger, ATR stop, and execution conditions are not assessed.",)),
}


def _existing_strategy_candidates() -> tuple[StrategyCandidate, ...]:
    """Adapt the four existing built-ins; do not introduce new strategy IDs."""
    strategy_instances = StrategyEnsemble().strategies
    names = tuple(strategy.name for strategy in strategy_instances)
    if set(names) != set(_REQUIREMENTS) or len(names) != len(_REQUIREMENTS):
        raise RuntimeError("existing strategy catalog changed; I1 metadata adapter needs review")
    result = []
    for strategy in strategy_instances:
        component_ids, limitations = _REQUIREMENTS[strategy.name]
        result.append(StrategyCandidate(
            strategy_id=strategy.name,
            requirements=StrategyRequirements(
                required_component_ids=component_ids,
                allowed_regimes=tuple(sorted(regime.value for regime in strategy.allowed_regimes)),
            ),
            limitations=limitations,
        ))
    return tuple(sorted(result, key=lambda candidate: candidate.strategy_id))


DEFAULT_STRATEGY_CANDIDATES = _existing_strategy_candidates()


@dataclass(frozen=True, slots=True)
class AssessmentReference:
    component_id: str
    component_version: str
    assessment_sha256: str
    dataset_id: str
    manifest_sha256: str
    instrument_id: str
    venue: str
    model_sha256: str
    configuration_sha256: str
    qualification: EvidenceQualification
    assessment_timestamp: datetime
    latest_input_availability_timestamp: datetime

    def __post_init__(self) -> None:
        for field in ("assessment_timestamp", "latest_input_availability_timestamp"):
            _require_utc(getattr(self, field), field)
        if any(len(value) != 64 or any(char not in "0123456789abcdef" for char in value)
               for value in (self.assessment_sha256, self.model_sha256,
                             self.configuration_sha256, self.manifest_sha256)):
            raise ValueError("assessment references require lowercase SHA-256 provenance")

    def to_dict(self) -> dict[str, Any]:
        return {
            "component_id": self.component_id,
            "component_version": self.component_version,
            "assessment_sha256": self.assessment_sha256,
            "dataset_id": self.dataset_id,
            "manifest_sha256": self.manifest_sha256,
            "instrument_id": self.instrument_id,
            "venue": self.venue,
            "model_sha256": self.model_sha256,
            "configuration_sha256": self.configuration_sha256,
            "qualification": self.qualification.value,
            "assessment_timestamp": _timestamp(self.assessment_timestamp),
            "latest_input_availability_timestamp": _timestamp(self.latest_input_availability_timestamp),
        }


@dataclass(frozen=True, slots=True)
class SuitabilityHypothesis:
    strategy_id: str
    hypothesis_generated: bool
    context_rationale: tuple[str, ...]
    supporting_assessments: tuple[AssessmentReference, ...]
    missing_or_conflicting_evidence: tuple[str, ...]
    limitations: tuple[str, ...]
    actionable: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "context_rationale", tuple(self.context_rationale))
        object.__setattr__(self, "supporting_assessments", tuple(self.supporting_assessments))
        object.__setattr__(self, "missing_or_conflicting_evidence", tuple(self.missing_or_conflicting_evidence))
        object.__setattr__(self, "limitations", tuple(self.limitations))
        if self.actionable:
            raise ValueError("I1 suitability hypotheses are never actionable")
        if self.hypothesis_generated and not self.context_rationale:
            raise ValueError("a generated hypothesis requires a documented rationale")

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_id": self.strategy_id,
            "hypothesis_generated": self.hypothesis_generated,
            "context_rationale": list(self.context_rationale),
            "supporting_assessments": [reference.to_dict() for reference in self.supporting_assessments],
            "missing_or_conflicting_evidence": list(self.missing_or_conflicting_evidence),
            "limitations": list(self.limitations),
            "actionable": False,
        }


@dataclass(frozen=True, slots=True)
class StrategySelectionAssessment:
    source_snapshot_id: str
    dataset_id: str
    instrument_id: str
    venue: str
    generated_at: datetime
    hypotheses: tuple[SuitabilityHypothesis, ...]
    abstention_reasons: tuple[str, ...]
    engine_version: str = ENGINE_VERSION
    schema_version: str = SCHEMA_VERSION
    selection_id: str = ""
    status: SelectionStatus = SelectionStatus.ABSTAIN
    selected_strategy_id: None = None
    actionable: bool = False

    def __post_init__(self) -> None:
        _require_utc(self.generated_at, "generated_at")
        object.__setattr__(self, "hypotheses", tuple(self.hypotheses))
        object.__setattr__(self, "abstention_reasons", tuple(self.abstention_reasons))
        if self.schema_version != SCHEMA_VERSION or self.status is not SelectionStatus.ABSTAIN:
            raise ValueError("I1 only emits the v1 abstaining contract")
        if self.selected_strategy_id is not None or self.actionable:
            raise ValueError("I1 cannot select or authorize a strategy")
        if any(not isinstance(value, str) or not value for value in
               (self.source_snapshot_id, self.dataset_id, self.instrument_id, self.venue, self.engine_version)):
            raise ValueError("selection provenance identities are required")
        if len(self.source_snapshot_id) != 64 or any(char not in "0123456789abcdef" for char in self.source_snapshot_id):
            raise ValueError("source snapshot identity must be lowercase SHA-256")
        if not self.abstention_reasons:
            raise ValueError("abstention requires an explicit reason")
        body = self._body()
        expected = _digest(body)
        if self.selection_id and self.selection_id != expected:
            raise ValueError("selection identity does not match canonical content")
        object.__setattr__(self, "selection_id", expected)

    def _body(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "source_snapshot_id": self.source_snapshot_id,
            "dataset_id": self.dataset_id,
            "instrument_id": self.instrument_id,
            "venue": self.venue,
            "generated_at": _timestamp(self.generated_at),
            "engine_version": self.engine_version,
            "status": self.status.value,
            "selected_strategy_id": None,
            "actionable": False,
            "hypotheses": [item.to_dict() for item in self.hypotheses],
            "abstention_reasons": list(self.abstention_reasons),
        }

    def to_dict(self) -> dict[str, Any]:
        body = self._body()
        body["selection_id"] = self.selection_id
        return body


def _require_utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be timezone-aware UTC")


def _timestamp(value: datetime) -> str:
    _require_utc(value, "timestamp")
    return value.isoformat().replace("+00:00", "Z")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _assessment_digest(assessment: IntelligenceAssessment) -> str:
    return _digest(assessment.to_dict())


def _snapshot_digest(snapshot: IntelligenceSnapshot) -> str:
    # Mirrors I0's canonical snapshot body so a supplied/stale ID is not trusted.
    return _digest({
        "timestamp": snapshot.snapshot_timestamp.isoformat(),
        "dataset": snapshot.dataset_id,
        "instrument": snapshot.instrument_id,
        "venue": snapshot.venue,
        "assessments": [assessment.to_dict() for assessment in snapshot.assessments],
        "shadow_only": True,
    })


def _output_dict(assessment: IntelligenceAssessment) -> dict[str, Any]:
    output = assessment.to_dict().get("output")
    return output if isinstance(output, dict) else {}


def _normalized_regime(assessment: IntelligenceAssessment | None) -> str | None:
    if assessment is None or assessment.state is not AssessmentState.VALID:
        return None
    raw = _output_dict(assessment).get("primary", _output_dict(assessment).get("state"))
    aliases = {
        "up_trend": MarketRegime.BULL_TREND.value,
        "bull": MarketRegime.BULL_TREND.value,
        "bull_trend": MarketRegime.BULL_TREND.value,
        "down_trend": MarketRegime.BEAR_TREND.value,
        "bear": MarketRegime.BEAR_TREND.value,
        "bear_trend": MarketRegime.BEAR_TREND.value,
        "sideways": MarketRegime.RANGE.value,
    }
    if not isinstance(raw, str):
        return None
    return aliases.get(raw, raw if raw in {regime.value for regime in MarketRegime} else None)


def _direction(assessment: IntelligenceAssessment | None) -> int:
    """Read only explicit direction fields; return -1/0/+1, never infer from a score."""
    if assessment is None or assessment.state is not AssessmentState.VALID:
        return 0
    output = _output_dict(assessment)
    raw: Any = None
    if assessment.component_id == "btc.regime":
        regime = _normalized_regime(assessment)
        return 1 if regime == MarketRegime.BULL_TREND.value else -1 if regime == MarketRegime.BEAR_TREND.value else 0
    if assessment.component_id == "btc.trend":
        raw = output.get("state")
        if raw == "bull": return 1
        if raw == "bear": return -1
        return 0
    if assessment.component_id == "btc.momentum":
        raw = output.get("lookback_672bars_cumulative_log_return")
        if raw is None:
            measurements = output.get("measurements", ())
            if isinstance(measurements, list):
                matches = [row for row in measurements if isinstance(row, dict) and row.get("lookback_bars") == 672]
                raw = matches[0].get("cumulative_log_return") if matches else None
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return 1 if raw > 0 else -1 if raw < 0 else 0
    return 0


class StrategySelectionEngine:
    """Produces deterministic candidate hypotheses and always abstains."""

    __slots__ = ()

    @property
    def candidates(self) -> tuple[StrategyCandidate, ...]:
        return DEFAULT_STRATEGY_CANDIDATES

    def assess(self, snapshot: IntelligenceSnapshot) -> StrategySelectionAssessment:
        if not isinstance(snapshot, IntelligenceSnapshot):
            raise TypeError("I1 requires an immutable I0 IntelligenceSnapshot")
        _require_utc(snapshot.snapshot_timestamp, "snapshot_timestamp")
        if (not snapshot.shadow_only or snapshot.schema_version != "athena.intelligence_snapshot.v1"
                or snapshot.snapshot_id != _snapshot_digest(snapshot)):
            raise ValueError("snapshot must be authentic, canonical, and shadow_only")
        assessments = {item.component_id: item for item in snapshot.assessments}
        if len(assessments) != len(snapshot.assessments):
            raise ValueError("duplicate component assessments are invalid")
        registry = CapabilityRegistry()
        candidates = DEFAULT_STRATEGY_CANDIDATES
        global_provenance_errors = []
        manifest_ids = {item.manifest_sha256 for item in snapshot.assessments}
        if len(manifest_ids) > 1:
            global_provenance_errors.append("input_manifest_mismatch")
        for item in snapshot.assessments:
            try:
                for field in ("assessment_timestamp", "latest_source_observation_timestamp",
                              "latest_input_availability_timestamp"):
                    _require_utc(getattr(item, field), field)
            except (TypeError, ValueError):
                global_provenance_errors.append(f"invalid_timestamp:{item.component_id}")
                continue
            if not isinstance(item.state, AssessmentState) or not isinstance(item.evidence_qualification, EvidenceQualification):
                global_provenance_errors.append(f"invalid_contract_enum:{item.component_id}")
                continue
            if (item.dataset_id != snapshot.dataset_id or item.instrument_id != snapshot.instrument_id
                    or item.venue != snapshot.venue or item.assessment_timestamp > snapshot.snapshot_timestamp
                    or item.latest_input_availability_timestamp > snapshot.snapshot_timestamp
                    or item.latest_source_observation_timestamp > item.latest_input_availability_timestamp
                    or item.latest_input_availability_timestamp > item.assessment_timestamp):
                global_provenance_errors.append(f"provenance_mismatch:{item.component_id}")
                continue
            try:
                canonical = registry.get(item.component_id)
            except ValueError:
                global_provenance_errors.append(f"unknown_component:{item.component_id}")
                continue
            if (item.component_version != canonical.version or item.model_sha256 != canonical.artifact_sha256
                    or item.evidence_qualification is not canonical.qualification):
                global_provenance_errors.append(f"canonical_identity_mismatch:{item.component_id}")

        hypotheses = tuple(self._assess_candidate(candidate, snapshot, assessments,
                                                  global_provenance_errors, registry)
                           for candidate in candidates)
        reasons = ["I1 never selects or authorizes a strategy"]
        if global_provenance_errors:
            reasons.extend(sorted(set(global_provenance_errors)))
        if not any(item.hypothesis_generated for item in hypotheses):
            reasons.append("no candidate has enough valid context for even a research hypothesis")
        if any("insufficient_qualification" in reason for item in hypotheses for reason in item.missing_or_conflicting_evidence):
            reasons.append("required predictive qualification is absent; I0 capabilities are research_only")
        if any(item.missing_or_conflicting_evidence for item in hypotheses):
            reasons.append("required evidence is missing, stale, conflicting, or otherwise insufficient")
        return StrategySelectionAssessment(
            source_snapshot_id=snapshot.snapshot_id,
            dataset_id=snapshot.dataset_id,
            instrument_id=snapshot.instrument_id,
            venue=snapshot.venue,
            generated_at=snapshot.snapshot_timestamp,
            hypotheses=hypotheses,
            abstention_reasons=tuple(dict.fromkeys(reasons)),
        )

    def _assess_candidate(
        self,
        candidate: StrategyCandidate,
        snapshot: IntelligenceSnapshot,
        assessments: dict[str, IntelligenceAssessment],
        global_provenance_errors: list[str],
        registry: CapabilityRegistry,
    ) -> SuitabilityHypothesis:
        reasons: list[str] = []
        references: list[AssessmentReference] = []
        relevant: dict[str, IntelligenceAssessment] = {}
        all_fresh_valid = True
        max_age = candidate.requirements.maximum_assessment_age_seconds
        for component_id in candidate.requirements.required_component_ids:
            assessment = assessments.get(component_id)
            if assessment is None:
                reasons.append(f"missing_assessment:{component_id}")
                all_fresh_valid = False
                continue
            if assessment.state is not AssessmentState.VALID:
                reasons.append(f"assessment_not_valid:{component_id}:{assessment.state.value}")
                all_fresh_valid = False
                continue
            age = (snapshot.snapshot_timestamp - assessment.latest_input_availability_timestamp).total_seconds()
            if age < 0 or age > max_age:
                reasons.append(f"stale_assessment:{component_id}")
                all_fresh_valid = False
                continue
            if any(reason.endswith(component_id) or reason.endswith(f":{component_id}")
                   for reason in global_provenance_errors):
                reasons.append(f"provenance_mismatch:{component_id}")
                all_fresh_valid = False
                continue
            relevant[component_id] = assessment
            canonical = registry.get(component_id)
            references.append(AssessmentReference(
                component_id=component_id,
                component_version=assessment.component_version,
                assessment_sha256=_assessment_digest(assessment),
                dataset_id=assessment.dataset_id,
                manifest_sha256=assessment.manifest_sha256,
                instrument_id=assessment.instrument_id,
                venue=assessment.venue,
                model_sha256=assessment.model_sha256,
                configuration_sha256=assessment.configuration_sha256,
                qualification=assessment.evidence_qualification,
                assessment_timestamp=assessment.assessment_timestamp,
                latest_input_availability_timestamp=assessment.latest_input_availability_timestamp,
            ))
            if canonical.qualification.value != candidate.requirements.minimum_qualification.value:
                reasons.append(f"insufficient_qualification:{component_id}:{canonical.qualification.value}")
            if assessment.evidence_qualification is not candidate.requirements.minimum_qualification:
                reasons.append(f"insufficient_qualification:{component_id}:{assessment.evidence_qualification.value}")

        rationale: list[str] = []
        regime = _normalized_regime(relevant.get("btc.regime"))
        if regime is None:
            if "btc.regime" in candidate.requirements.required_component_ids and not any(
                reason.startswith("missing_assessment:btc.regime") or reason.startswith("assessment_not_valid:btc.regime")
                for reason in reasons
            ):
                reasons.append("missing_or_unrecognized_regime_state")
            all_fresh_valid = False
        elif regime not in candidate.requirements.allowed_regimes:
            reasons.append(f"regime_not_allowed:{regime}")
            all_fresh_valid = False
        else:
            rationale.append(f"Descriptive regime {regime} is compatible with this strategy's existing allowed-regime metadata.")

        direction_sources = {name: _direction(relevant.get(name)) for name in ("btc.regime", "btc.trend", "btc.momentum")}
        nonzero_directions = {direction for direction in direction_sources.values() if direction}
        if len(nonzero_directions) > 1:
            reasons.append("conflicting_directional_context")
            all_fresh_valid = False
        if "btc.trend" in relevant:
            rationale.append("Trend and momentum values are descriptive measurements; no calibrated prediction is implied.")
        if len(references) == len(candidate.requirements.required_component_ids) and all_fresh_valid:
            rationale.append("Required context assessments are present and fresh; exact signal triggers are outside I1.")
        generated = (bool(rationale) and all_fresh_valid
                     and regime in candidate.requirements.allowed_regimes and not global_provenance_errors)
        return SuitabilityHypothesis(
            strategy_id=candidate.strategy_id,
            hypothesis_generated=generated,
            context_rationale=tuple(rationale),
            supporting_assessments=tuple(references),
            missing_or_conflicting_evidence=tuple(dict.fromkeys(reasons)),
            limitations=candidate.limitations + (
                "Research hypothesis only; not a recommendation, allocation, or execution instruction.",
                "Required qualification is independently_validated; current I0 records are research_only.",
            ),
        )
