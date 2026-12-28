"""I4 deterministic synthesis of canonical I1/I2/I3 shadow assessments."""
from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any

from ..portfolio_simulator import PortfolioSnapshot
from .portfolio_context import (
    AccountContextDiagnostics,
    PortfolioContextAssessment,
    StrategyExposureObservation,
    _utc,
)
from .risk_policy_context import (
    ConstraintDiagnostic,
    PolicyStatus,
    RiskConfigurationStatus,
    RiskPolicyContextAssessment,
)
from .strategy_selection import (
    DEFAULT_STRATEGY_CANDIDATES,
    AssessmentReference,
    SelectionStatus,
    StrategySelectionAssessment,
    SuitabilityHypothesis,
)
from .contracts import EvidenceQualification


SCHEMA_VERSION = "athena.cross_layer_readiness_assessment.v1"
ENGINE_VERSION = "i4-shadow.1"
_SHA256 = set("0123456789abcdef")
_I3_STATIC_CONSTRAINT_IDS = frozenset({
    "max_gross_exposure_usdt", "max_simultaneous_positions", "max_used_margin_fraction",
    "minimum_free_collateral_usdt", "max_aggregate_stop_risk_usdt", "max_leverage",
    "max_entry_risk_usdt", "max_participation_rate", "minimum_quantity",
    "configured_entry_leverage", "margin_warning_utilization", "maintenance_margin_requirement",
    "maintenance_margin_rate:default",
})


class ReadinessState(str, Enum):
    CONTEXT_INCOMPLETE = "context_incomplete"
    CONTEXT_COMPLETE_UNQUALIFIED = "context_complete_unqualified"
    CONTEXT_COMPLETE_WITH_POLICY_BLOCKERS = "context_complete_with_policy_blockers"


class CandidateReadinessState(str, Enum):
    CONTEXT_INCOMPLETE = "context_incomplete"
    CONTEXT_COMPLETE_UNQUALIFIED = "context_complete_unqualified"
    CONTEXT_COMPLETE_WITH_POLICY_BLOCKERS = "context_complete_with_policy_blockers"


@dataclass(frozen=True, slots=True)
class EvidenceQualificationReference:
    component_id: str
    component_version: str
    assessment_sha256: str
    qualification: EvidenceQualification

    def __post_init__(self) -> None:
        if not all(isinstance(value, str) and value for value in
                   (self.component_id, self.component_version, self.assessment_sha256)):
            raise ValueError("evidence reference identities are required")
        if not _is_sha256(self.assessment_sha256):
            raise ValueError("evidence reference hash must be lowercase SHA-256")
        if not isinstance(self.qualification, EvidenceQualification):
            raise TypeError("evidence qualification must use the canonical enum")

    def to_dict(self) -> dict[str, Any]:
        return {"component_id": self.component_id, "component_version": self.component_version,
                "assessment_sha256": self.assessment_sha256,
                "qualification": self.qualification.value}


@dataclass(frozen=True, slots=True)
class ExposureSummary:
    same_instrument_position_count: int
    same_instrument_gross_notional_usdt: float
    same_instrument_stop_risk_usdt: float
    same_instrument_pending_order_count: int
    same_instrument_reserved_collateral_usdt: float
    same_strategy_position_count: int
    same_strategy_pending_order_count: int

    def __post_init__(self) -> None:
        counts = (self.same_instrument_position_count, self.same_instrument_pending_order_count,
                  self.same_strategy_position_count, self.same_strategy_pending_order_count)
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts):
            raise ValueError("exposure counts must be nonnegative integers")
        measurements = (self.same_instrument_gross_notional_usdt, self.same_instrument_stop_risk_usdt,
                        self.same_instrument_reserved_collateral_usdt)
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
               or value < 0 for value in measurements):
            raise ValueError("exposure measurements must be finite and nonnegative")

    def to_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.__dataclass_fields__}


@dataclass(frozen=True, slots=True)
class PolicyDiagnosticReference:
    constraint_id: str
    observed_value: float | int | None
    configured_threshold: float | int | None
    headroom: float | None
    status: PolicyStatus
    comparison: str

    def __post_init__(self) -> None:
        if not isinstance(self.constraint_id, str) or not self.constraint_id \
                or not isinstance(self.status, PolicyStatus):
            raise ValueError("policy reference identity and status are required")
        if not isinstance(self.comparison, str) or self.comparison not in {
                "maximum", "minimum", "informational", "configuration_reference", "unavailable"}:
            raise ValueError("invalid policy diagnostic comparison")
        for name in ("observed_value", "configured_threshold", "headroom"):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value)):
                raise ValueError(f"{name} must be finite numeric data or null")

    def to_dict(self) -> dict[str, Any]:
        return {"constraint_id": self.constraint_id, "observed_value": self.observed_value,
                "configured_threshold": self.configured_threshold, "headroom": self.headroom,
                "status": self.status.value, "comparison": self.comparison}


@dataclass(frozen=True, slots=True)
class CandidateReadiness:
    strategy_id: str
    hypothesis_generated: bool
    readiness_state: CandidateReadinessState
    evidence: tuple[EvidenceQualificationReference, ...]
    missing_or_conflicting_evidence: tuple[str, ...]
    limitations: tuple[str, ...]
    exposure: ExposureSummary | None
    policy_diagnostics: tuple[PolicyDiagnosticReference, ...]
    readiness_blockers: tuple[str, ...]
    decision_ready: bool = False

    def __post_init__(self) -> None:
        canonical_strategy_ids = {candidate.strategy_id for candidate in DEFAULT_STRATEGY_CANDIDATES}
        if not isinstance(self.strategy_id, str) or self.strategy_id not in canonical_strategy_ids:
            raise ValueError("candidate strategy identity is required")
        if type(self.hypothesis_generated) is not bool:
            raise TypeError("hypothesis_generated must be a boolean")
        if not isinstance(self.readiness_state, CandidateReadinessState):
            raise TypeError("candidate readiness must use CandidateReadinessState")
        object.__setattr__(self, "evidence", tuple(self.evidence))
        object.__setattr__(self, "missing_or_conflicting_evidence", tuple(self.missing_or_conflicting_evidence))
        object.__setattr__(self, "limitations", tuple(self.limitations))
        object.__setattr__(self, "policy_diagnostics", tuple(self.policy_diagnostics))
        object.__setattr__(self, "readiness_blockers", tuple(self.readiness_blockers))
        if self.decision_ready is not False:
            raise ValueError("I4 cannot make a candidate decision-ready")
        if not self.readiness_blockers or not self.limitations:
            raise ValueError("I4 candidates require explicit blockers and limitations")
        if not all(type(item) is EvidenceQualificationReference for item in self.evidence):
            raise TypeError("candidate evidence must use immutable references")
        if self.exposure is not None and type(self.exposure) is not ExposureSummary:
            raise TypeError("candidate exposure must use ExposureSummary")
        if not all(type(item) is PolicyDiagnosticReference for item in self.policy_diagnostics):
            raise TypeError("candidate policies must use immutable references")
        if not all(isinstance(item, str) and item for values in
                   (self.missing_or_conflicting_evidence, self.limitations, self.readiness_blockers)
                   for item in values):
            raise ValueError("candidate reasons and limitations must be nonempty strings")

    def to_dict(self) -> dict[str, Any]:
        return {"strategy_id": self.strategy_id, "hypothesis_generated": self.hypothesis_generated,
                "readiness_state": self.readiness_state.value,
                "evidence": [item.to_dict() for item in self.evidence],
                "missing_or_conflicting_evidence": list(self.missing_or_conflicting_evidence),
                "limitations": list(self.limitations),
                "exposure": self.exposure.to_dict() if self.exposure else None,
                "policy_diagnostics": [item.to_dict() for item in self.policy_diagnostics],
                "readiness_blockers": list(self.readiness_blockers), "decision_ready": False}


@dataclass(frozen=True, slots=True)
class CrossLayerReadinessAssessment:
    source_i1_selection_id: str
    source_i2_assessment_id: str
    source_i3_assessment_id: str
    portfolio_snapshot_sha256: str
    risk_config_sha256: str | None
    instrument_id: str
    venue: str
    assessment_timestamp: datetime
    generated_at: datetime
    risk_configuration_status: RiskConfigurationStatus
    readiness_state: ReadinessState
    candidates: tuple[CandidateReadiness, ...]
    account_policy_diagnostics: tuple[PolicyDiagnosticReference, ...]
    account_blockers: tuple[str, ...]
    limitations: tuple[str, ...]
    abstention_reasons: tuple[str, ...]
    schema_version: str = SCHEMA_VERSION
    engine_version: str = ENGINE_VERSION
    assessment_id: str = ""
    status: str = "abstain"
    selected_strategy_id: None = None
    actionable: bool = False

    def __post_init__(self) -> None:
        _utc(self.assessment_timestamp, "assessment_timestamp")
        _utc(self.generated_at, "generated_at")
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "account_policy_diagnostics", tuple(self.account_policy_diagnostics))
        object.__setattr__(self, "account_blockers", tuple(self.account_blockers))
        object.__setattr__(self, "limitations", tuple(self.limitations))
        object.__setattr__(self, "abstention_reasons", tuple(self.abstention_reasons))
        if self.schema_version != SCHEMA_VERSION or self.engine_version != ENGINE_VERSION:
            raise ValueError("I4 contract and engine versions are fixed")
        if self.status != "abstain" or self.selected_strategy_id is not None or type(self.actionable) is not bool \
                or self.actionable is not False:
            raise ValueError("I4 always abstains and cannot select or authorize")
        if not isinstance(self.readiness_state, ReadinessState):
            raise TypeError("readiness_state must use ReadinessState")
        if not isinstance(self.risk_configuration_status, RiskConfigurationStatus):
            raise TypeError("risk configuration state must use the canonical enum")
        if not all(type(item) is CandidateReadiness for item in self.candidates):
            raise TypeError("candidates must be immutable I4 records")
        if not all(type(item) is PolicyDiagnosticReference for item in self.account_policy_diagnostics):
            raise TypeError("account policy diagnostics must be immutable I4 references")
        candidate_ids = {item.strategy_id for item in self.candidates}
        canonical_ids = {item.strategy_id for item in DEFAULT_STRATEGY_CANDIDATES}
        if candidate_ids != canonical_ids or len(candidate_ids) != len(self.candidates):
            raise ValueError("I4 must represent every canonical strategy candidate exactly once")
        for value in (self.source_i1_selection_id, self.source_i2_assessment_id,
                      self.source_i3_assessment_id, self.portfolio_snapshot_sha256):
            if not _is_sha256(value):
                raise ValueError("I4 provenance must use lowercase SHA-256 identities")
        if self.risk_config_sha256 is not None and not _is_sha256(self.risk_config_sha256):
            raise ValueError("I4 risk configuration identity must be lowercase SHA-256 or null")
        if not all(isinstance(value, str) and value for value in
                   (self.instrument_id, self.venue, *self.account_blockers, *self.limitations, *self.abstention_reasons)):
            raise ValueError("I4 identities, blockers, limitations, and abstention reasons are required")
        if not self.account_blockers or not self.limitations or not self.abstention_reasons:
            raise ValueError("I4 output must explain abstention")
        if not all(isinstance(value, str) and value for values in
                   (self.account_blockers, self.limitations, self.abstention_reasons)
                   for value in values):
            raise ValueError("I4 blockers, limitations, and abstention reasons must be nonempty strings")
        if self.assessment_timestamp != self.generated_at:
            raise ValueError("I4 assessment and generated timestamps must match")
        if self.risk_configuration_status is RiskConfigurationStatus.MATCHED and self.risk_config_sha256 is None:
            raise ValueError("matched I4 risk configuration requires a configuration identity")
        if self.risk_configuration_status is RiskConfigurationStatus.MISSING_SNAPSHOT_PROVENANCE \
                and self.risk_config_sha256 is not None:
            raise ValueError("missing snapshot provenance cannot carry a risk configuration identity")
        if self.risk_configuration_status is RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE \
                and self.risk_config_sha256 is None:
            raise ValueError("unavailable config object requires the snapshot's captured identity")
        expected = _digest(self._body())
        if self.assessment_id and self.assessment_id != expected:
            raise ValueError("I4 assessment ID does not match canonical content")
        object.__setattr__(self, "assessment_id", expected)

    def _body(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "assessment_id": "",
                "source_i1_selection_id": self.source_i1_selection_id,
                "source_i2_assessment_id": self.source_i2_assessment_id,
                "source_i3_assessment_id": self.source_i3_assessment_id,
                "portfolio_snapshot_sha256": self.portfolio_snapshot_sha256,
                "risk_config_sha256": self.risk_config_sha256,
                "instrument_id": self.instrument_id, "venue": self.venue,
                "assessment_timestamp": _timestamp(self.assessment_timestamp),
                "generated_at": _timestamp(self.generated_at),
                "risk_configuration_status": self.risk_configuration_status.value,
                "readiness_state": self.readiness_state.value,
                "status": "abstain", "selected_strategy_id": None, "actionable": False,
                "candidates": [item.to_dict() for item in self.candidates],
                "account_policy_diagnostics": [item.to_dict() for item in self.account_policy_diagnostics],
                "account_blockers": list(self.account_blockers),
                "limitations": list(self.limitations), "abstention_reasons": list(self.abstention_reasons)}

    def to_dict(self) -> dict[str, Any]:
        result = self._body()
        result["assessment_id"] = self.assessment_id
        return result


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _SHA256


def _is_evidence_gap(reason: str) -> bool:
    # A strategy being outside its descriptive allowed-regime metadata is a
    # candidate-specific result, not a missing or inconsistent input context.
    return not reason.startswith(("insufficient_qualification:", "regime_not_allowed:"))


def _timestamp(value: datetime) -> str:
    _utc(value, "timestamp")
    return value.isoformat().replace("+00:00", "Z")


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return _timestamp(value)
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("portfolio snapshot contains a non-finite value")
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _portfolio_digest(snapshot: PortfolioSnapshot) -> str:
    return _digest(_jsonable(snapshot))


def _check_i1(value: StrategySelectionAssessment) -> None:
    if type(value) is not StrategySelectionAssessment:
        raise TypeError("I4 requires the exact canonical I1 StrategySelectionAssessment type")
    body = value.to_dict()
    claimed = body.get("selection_id")
    body.pop("selection_id", None)
    if claimed != _digest(body) or value.status is not SelectionStatus.ABSTAIN \
            or value.selected_strategy_id is not None or value.actionable:
        raise ValueError("I1 identity or abstention invariants are invalid")
    _utc(value.generated_at, "I1 generated_at")
    known = {candidate.strategy_id for candidate in DEFAULT_STRATEGY_CANDIDATES}
    ids = [item.strategy_id for item in value.hypotheses]
    if len(ids) != len(set(ids)):
        raise ValueError("I1 contains duplicate strategy identifiers")
    unknown = set(ids) - known
    if unknown:
        raise ValueError(f"I1 contains unknown strategy identifiers: {sorted(unknown)}")
    if set(ids) != known:
        raise ValueError("I1 must provide a hypothesis record for every canonical strategy candidate")
    if not all(type(item) is SuitabilityHypothesis for item in value.hypotheses):
        raise TypeError("I1 hypotheses must use canonical immutable records")
    if not all(type(reference) is AssessmentReference for item in value.hypotheses
               for reference in item.supporting_assessments):
        raise TypeError("I1 evidence references must use canonical immutable records")


def _check_i2(value: PortfolioContextAssessment) -> None:
    if type(value) is not PortfolioContextAssessment:
        raise TypeError("I4 requires the exact canonical I2 PortfolioContextAssessment type")
    body = value.to_dict()
    claimed = body.get("assessment_id")
    body["assessment_id"] = ""
    if claimed != _digest(body) or value.status != "abstain" or value.selected_strategy_id is not None or value.actionable:
        raise ValueError("I2 identity or abstention invariants are invalid")
    _utc(value.portfolio_snapshot_timestamp, "I2 portfolio snapshot timestamp")
    _utc(value.generated_at, "I2 generated_at")
    if value.generated_at != value.portfolio_snapshot_timestamp:
        raise ValueError("I2 generated time and portfolio time differ")
    if type(value.diagnostics) is not AccountContextDiagnostics:
        raise TypeError("I2 account diagnostics must use the canonical immutable contract")
    if not all(type(item) is StrategyExposureObservation for item in value.strategy_exposures):
        raise TypeError("I2 strategy exposure observations must be canonical immutable records")


def _check_i3(value: RiskPolicyContextAssessment, snapshot: PortfolioSnapshot, instrument_id: str) -> None:
    if type(value) is not RiskPolicyContextAssessment:
        raise TypeError("I4 requires the exact canonical I3 RiskPolicyContextAssessment type")
    body = value.to_dict()
    claimed = body.get("assessment_id")
    body["assessment_id"] = ""
    if claimed != _digest(body) or value.status != "abstain" or value.selected_strategy_id is not None or value.actionable:
        raise ValueError("I3 identity or abstention invariants are invalid")
    _utc(value.portfolio_snapshot_timestamp, "I3 portfolio snapshot timestamp")
    _utc(value.generated_at, "I3 generated_at")
    if value.generated_at != value.portfolio_snapshot_timestamp:
        raise ValueError("I3 generated time and portfolio time differ")
    if not all(type(item) is ConstraintDiagnostic for item in value.constraints):
        raise TypeError("I3 constraints must use canonical immutable records")
    ids = [item.constraint_id for item in value.constraints]
    if len(ids) != len(set(ids)):
        raise ValueError("I3 contains duplicate constraint identifiers")
    instruments = {instrument_id} | {item.instrument_id for item in snapshot.positions} \
        | {item.instrument_id for item in snapshot.pending_orders}
    expected = set(_I3_STATIC_CONSTRAINT_IDS)
    expected.update(f"max_instrument_notional_usdt:{instrument}" for instrument in instruments)
    expected.update(f"maintenance_margin_rate:{instrument}" for instrument in instruments)
    actual = set(ids)
    if actual != expected:
        raise ValueError(f"I3 constraint catalog mismatch; missing={sorted(expected - actual)}, "
                         f"unknown_or_unexpected={sorted(actual - expected)}")


def _verify_config_status(i3: RiskPolicyContextAssessment, snapshot: PortfolioSnapshot,
                          instrument_id: str) -> None:
    captured = snapshot.risk_config_sha256
    supplied = i3.risk_config_sha256
    if captured != supplied:
        raise ValueError("I3 risk configuration identity differs from PortfolioSnapshot")
    constraints = i3.constraints
    by_id = {item.constraint_id: item for item in constraints}
    occupied = {item.instrument_id for item in snapshot.positions}
    occupied.update(item.instrument_id for item in snapshot.pending_orders)
    expected_observations: dict[str, float | int | None] = {
        "max_gross_exposure_usdt": snapshot.gross_exposure_usdt,
        "max_simultaneous_positions": len(occupied),
        "max_used_margin_fraction": snapshot.initial_margin_utilization,
        "minimum_free_collateral_usdt": snapshot.available_collateral_usdt,
        "max_aggregate_stop_risk_usdt": snapshot.aggregate_stop_risk_usdt,
        "max_leverage": snapshot.leverage,
        "max_entry_risk_usdt": None,
        "max_participation_rate": None,
        "minimum_quantity": None,
        "margin_warning_utilization": (
            max(snapshot.margin_utilization, snapshot.initial_margin_utilization)
            if snapshot.margin_utilization is not None and snapshot.initial_margin_utilization is not None else None
        ),
        "maintenance_margin_requirement": snapshot.equity_usdt,
    }
    instruments = sorted({instrument_id} | {item.instrument_id for item in snapshot.positions}
                         | {item.instrument_id for item in snapshot.pending_orders})
    for instrument in instruments:
        notional = math.fsum(item.notional_usdt for item in snapshot.positions
                             if item.instrument_id == instrument)
        notional += math.fsum(item.remaining_quantity * item.reference_price
                              for item in snapshot.pending_orders if item.instrument_id == instrument)
        expected_observations[f"max_instrument_notional_usdt:{instrument}"] = notional
    expected_dynamic_ids = {
        *(f"max_instrument_notional_usdt:{instrument}" for instrument in instruments),
        *(f"maintenance_margin_rate:{instrument}" for instrument in instruments),
    }
    observed_dynamic_ids = {
        item.constraint_id for item in constraints
        if item.constraint_id.startswith("max_instrument_notional_usdt:")
        or item.constraint_id.startswith("maintenance_margin_rate:")
        if item.constraint_id != "maintenance_margin_rate:default"
    }
    if observed_dynamic_ids != expected_dynamic_ids:
        raise ValueError("I3 instrument-scoped policies do not match snapshot instrument coverage")
    for name, expected in expected_observations.items():
        if name not in by_id or by_id[name].observed_value != expected:
            raise ValueError(f"I3 observed policy metric does not match PortfolioSnapshot: {name}")
    if captured is None:
        if i3.risk_configuration_status is not RiskConfigurationStatus.MISSING_SNAPSHOT_PROVENANCE:
            raise ValueError("I3 risk configuration status conflicts with missing snapshot provenance")
        if any(item.configured_threshold is not None or item.status is not PolicyStatus.UNAVAILABLE
               or item.headroom is not None or item.comparison != "unavailable" for item in constraints):
            raise ValueError("I3 reports usable policy diagnostics without snapshot config provenance")
        return
    if not _is_sha256(captured):
        raise ValueError("PortfolioSnapshot risk configuration identity is malformed")
    if i3.risk_configuration_status is RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE:
        if any(item.configured_threshold is not None or item.status is not PolicyStatus.UNAVAILABLE
               or item.headroom is not None or item.comparison != "unavailable" for item in constraints):
            raise ValueError("I3 reports usable policy diagnostics while the config object is unavailable")
        return
    if i3.risk_configuration_status is not RiskConfigurationStatus.MATCHED:
        raise ValueError("I3 risk configuration state is inconsistent with captured identity")
    if by_id["maintenance_margin_requirement"].configured_threshold != snapshot.maintenance_margin_usdt:
        raise ValueError("I3 maintenance requirement does not match PortfolioSnapshot")
    required = ("max_gross_exposure_usdt", "max_simultaneous_positions", "max_used_margin_fraction",
                "minimum_free_collateral_usdt", "max_aggregate_stop_risk_usdt", "max_leverage",
                "max_entry_risk_usdt", "max_participation_rate", "minimum_quantity",
                "margin_warning_utilization", "maintenance_margin_rate:default",
                f"max_instrument_notional_usdt:{instrument_id}",
                f"maintenance_margin_rate:{instrument_id}")
    if any(name not in by_id or by_id[name].configured_threshold is None for name in required):
        raise ValueError("I3 matched configuration lacks one or more configured policy references")
    for item in constraints:
        if item.comparison == "unavailable":
            raise ValueError(f"I3 reports unavailable policy data despite matched config: {item.constraint_id}")
        if item.comparison in {"maximum", "minimum"} and \
                (item.observed_value is None or item.configured_threshold is None):
            if item.status is not PolicyStatus.UNAVAILABLE or item.headroom is not None:
                raise ValueError(f"I3 unavailable policy diagnostic is internally inconsistent: {item.constraint_id}")
            continue
        if item.comparison == "maximum" and item.observed_value is not None and item.configured_threshold is not None:
            expected = (PolicyStatus.EXCEEDED if item.observed_value > item.configured_threshold else
                        PolicyStatus.AT_LIMIT if item.observed_value == item.configured_threshold else
                        PolicyStatus.WITHIN_LIMIT)
            headroom = item.configured_threshold - item.observed_value
            if item.status is not expected or item.headroom != headroom:
                raise ValueError(f"I3 maximum policy diagnostic is internally inconsistent: {item.constraint_id}")
        elif item.comparison == "minimum" and item.constraint_id == "maintenance_margin_requirement":
            if not snapshot.positions:
                if item.status is not PolicyStatus.INFORMATIONAL:
                    raise ValueError("I3 maintenance status is inconsistent with an empty portfolio")
            else:
                expected = (PolicyStatus.EXCEEDED if snapshot.equity_usdt <= snapshot.maintenance_margin_usdt
                            else PolicyStatus.WITHIN_LIMIT)
                if item.status is not expected or item.headroom != snapshot.equity_usdt - snapshot.maintenance_margin_usdt:
                    raise ValueError("I3 maintenance diagnostic is inconsistent with the supplied snapshot")
        elif item.comparison == "minimum" and item.observed_value is not None and item.configured_threshold is not None:
            expected = (PolicyStatus.EXCEEDED if item.observed_value < item.configured_threshold else
                        PolicyStatus.AT_LIMIT if item.observed_value == item.configured_threshold else
                        PolicyStatus.WITHIN_LIMIT)
            headroom = item.observed_value - item.configured_threshold
            if item.status is not expected or item.headroom != headroom:
                raise ValueError(f"I3 minimum policy diagnostic is internally inconsistent: {item.constraint_id}")
        elif item.comparison in {"informational", "configuration_reference"} \
                and item.status is not PolicyStatus.INFORMATIONAL:
            raise ValueError(f"I3 informational policy status is inconsistent: {item.constraint_id}")


def _relevant_policy_constraints(i3: RiskPolicyContextAssessment, instrument_id: str
                                 ) -> tuple[PolicyDiagnosticReference, ...]:
    global_ids = {"max_gross_exposure_usdt", "max_simultaneous_positions", "max_used_margin_fraction",
                  "minimum_free_collateral_usdt", "max_aggregate_stop_risk_usdt", "max_leverage",
                  "max_entry_risk_usdt", "max_participation_rate", "minimum_quantity",
                  "configured_entry_leverage", "margin_warning_utilization",
                  "maintenance_margin_requirement", "maintenance_margin_rate:default",
                  f"maintenance_margin_rate:{instrument_id}", f"max_instrument_notional_usdt:{instrument_id}"}
    selected = (item for item in i3.constraints if item.constraint_id in global_ids)
    return tuple(PolicyDiagnosticReference(item.constraint_id, item.observed_value,
                                           item.configured_threshold, item.headroom,
                                           item.status, item.comparison) for item in selected)


def _candidate_assessment(hypothesis: SuitabilityHypothesis,
                          exposure: StrategyExposureObservation | None,
                          i3: RiskPolicyContextAssessment,
                          risk_state: RiskConfigurationStatus,
                          instrument_id: str) -> CandidateReadiness:
    policies = _relevant_policy_constraints(i3, instrument_id)
    blockers: list[str] = []
    if not hypothesis.hypothesis_generated:
        blockers.append("i1_hypothesis_not_generated")
    blockers.extend(f"i1_evidence:{reason}" for reason in hypothesis.missing_or_conflicting_evidence)
    qualifications = tuple(EvidenceQualificationReference(
        reference.component_id, reference.component_version, reference.assessment_sha256,
        reference.qualification,
    ) for reference in hypothesis.supporting_assessments)
    if any(item.qualification is not EvidenceQualification.INDEPENDENTLY_VALIDATED for item in qualifications):
        blockers.append("predictive_evidence_not_independently_validated")
    if exposure is None:
        blockers.append("i2_strategy_exposure_observation_missing")
    if risk_state is not RiskConfigurationStatus.MATCHED:
        blockers.append(f"risk_configuration_unavailable:{risk_state.value}")
    # Candidate rows describe global constraints and this candidate's target
    # instrument. Other instruments remain visible in the account summary but
    # must not be attributed as candidate-specific policy breaches.
    exceeded = tuple(item.constraint_id for item in policies if item.status is PolicyStatus.EXCEEDED)
    blockers.extend(f"risk_policy_exceeded:{name}" for name in exceeded)
    if any(item.status is PolicyStatus.UNAVAILABLE for item in i3.constraints) and risk_state is not RiskConfigurationStatus.MATCHED:
        blockers.append("risk_policy_limits_unavailable")
    unresolved_evidence = any(_is_evidence_gap(reason)
                              for reason in hypothesis.missing_or_conflicting_evidence)
    if exposure is None or risk_state is not RiskConfigurationStatus.MATCHED or unresolved_evidence:
        readiness = CandidateReadinessState.CONTEXT_INCOMPLETE
    elif exceeded:
        readiness = CandidateReadinessState.CONTEXT_COMPLETE_WITH_POLICY_BLOCKERS
    else:
        readiness = CandidateReadinessState.CONTEXT_COMPLETE_UNQUALIFIED
    summary = None if exposure is None else ExposureSummary(
        exposure.same_instrument_position_count, exposure.same_instrument_gross_notional_usdt,
        exposure.same_instrument_stop_risk_usdt, exposure.same_instrument_pending_order_count,
        exposure.same_instrument_reserved_collateral_usdt, exposure.same_strategy_position_count,
        exposure.same_strategy_pending_order_count,
    )
    reasons = tuple(dict.fromkeys(blockers + ["I4 is shadow-only; candidate diagnostics never approve a strategy."]))
    return CandidateReadiness(
        strategy_id=hypothesis.strategy_id, hypothesis_generated=hypothesis.hypothesis_generated,
        readiness_state=readiness, evidence=qualifications,
        missing_or_conflicting_evidence=hypothesis.missing_or_conflicting_evidence,
        limitations=hypothesis.limitations, exposure=summary, policy_diagnostics=policies,
        readiness_blockers=reasons,
    )


class CrossLayerReadinessEngine:
    """Verify provenance and join existing layer outputs; always remains abstaining."""

    __slots__ = ()

    def assess(self, i1: StrategySelectionAssessment, i2: PortfolioContextAssessment,
               i3: RiskPolicyContextAssessment, portfolio: PortfolioSnapshot) -> CrossLayerReadinessAssessment:
        if type(portfolio) is not PortfolioSnapshot:
            raise TypeError("I4 requires the exact immutable PortfolioSnapshot type")
        _check_i1(i1)
        _check_i2(i2)
        _check_i3(i3, portfolio, i1.instrument_id)
        _utc(portfolio.timestamp, "portfolio snapshot timestamp")

        if i2.source_selection_id != i1.selection_id:
            raise ValueError("I2 source selection ID does not match supplied I1")
        if i2.target_instrument_id != i1.instrument_id:
            raise ValueError("I2 target instrument does not match I1 instrument")
        if i2.portfolio_snapshot_timestamp != portfolio.timestamp or i1.generated_at != portfolio.timestamp:
            raise ValueError("I1, I2, and portfolio timestamps must match exactly")
        portfolio_hash = _portfolio_digest(portfolio)
        if i2.portfolio_snapshot_sha256 != portfolio_hash:
            raise ValueError("I2 portfolio hash does not match supplied PortfolioSnapshot")

        if i3.source_i2_assessment_id != i2.assessment_id:
            raise ValueError("I3 source I2 assessment ID does not match supplied I2")
        if i3.source_i1_selection_id != i1.selection_id:
            raise ValueError("I3 source I1 selection ID does not match supplied I1")
        if i3.portfolio_snapshot_sha256 != i2.portfolio_snapshot_sha256 \
                or i3.portfolio_snapshot_sha256 != portfolio_hash:
            raise ValueError("I3 portfolio hash does not match I2 and supplied snapshot")
        if i3.portfolio_snapshot_timestamp != portfolio.timestamp:
            raise ValueError("I3 timestamp does not match supplied PortfolioSnapshot")
        _verify_config_status(i3, portfolio, i1.instrument_id)

        known = {candidate.strategy_id for candidate in DEFAULT_STRATEGY_CANDIDATES}
        hypotheses: dict[str, SuitabilityHypothesis] = {}
        for item in i1.hypotheses:
            if item.strategy_id not in known:
                raise ValueError(f"unknown strategy identifier in I1: {item.strategy_id}")
            if item.strategy_id in hypotheses:
                raise ValueError(f"duplicate strategy identifier in I1: {item.strategy_id}")
            hypotheses[item.strategy_id] = item
        exposures: dict[str, StrategyExposureObservation] = {}
        for item in i2.strategy_exposures:
            if item.strategy_id not in known:
                raise ValueError(f"unknown strategy identifier in I2: {item.strategy_id}")
            if item.strategy_id in exposures:
                raise ValueError(f"duplicate strategy exposure in I2: {item.strategy_id}")
            exposures[item.strategy_id] = item
        orphaned_exposures = set(exposures) - set(hypotheses)
        if orphaned_exposures:
            raise ValueError(f"I2 has exposures without I1 candidates: {sorted(orphaned_exposures)}")

        candidates: list[CandidateReadiness] = []
        missing_exposure = False
        for strategy_id in sorted(hypotheses):
            exposure = exposures.get(strategy_id)
            missing_exposure = missing_exposure or exposure is None
            candidate = _candidate_assessment(hypotheses[strategy_id], exposure, i3,
                                              i3.risk_configuration_status, i1.instrument_id)
            candidates.append(candidate)

        global_policy_blockers = tuple(f"risk_policy_exceeded:{item.constraint_id}"
                                       for item in i3.constraints if item.status is PolicyStatus.EXCEEDED)
        account_blockers: list[str] = []
        if i3.risk_configuration_status is not RiskConfigurationStatus.MATCHED:
            account_blockers.append(f"risk_configuration_unavailable:{i3.risk_configuration_status.value}")
            account_blockers.append("configured policy thresholds cannot be fully assessed")
        if missing_exposure:
            account_blockers.append("one or more I2 candidate exposure observations are missing")
        if not hypotheses:
            account_blockers.append("I1 supplied no strategy hypotheses")
        account_blockers.extend(global_policy_blockers)
        account_blockers.extend(f"i1_abstention:{reason}" for reason in i1.abstention_reasons)
        if any(reference.qualification is not EvidenceQualification.INDEPENDENTLY_VALIDATED
               for hypothesis in hypotheses.values() for reference in hypothesis.supporting_assessments):
            account_blockers.append("I1 evidence is research-only or otherwise below independent-validation qualification")
        if any(_is_evidence_gap(reason) for hypothesis in hypotheses.values()
               for reason in hypothesis.missing_or_conflicting_evidence):
            account_blockers.append("I1 reports missing, stale, conflicting, or insufficient evidence")
        if any(reason.startswith("regime_not_allowed:") for hypothesis in hypotheses.values()
               for reason in hypothesis.missing_or_conflicting_evidence):
            account_blockers.append("some candidates are outside their existing descriptive allowed-regime metadata")
        account_blockers.append("I1/I2/I3 are diagnostic layers and do not authorize a strategy")
        account_blockers = list(dict.fromkeys(account_blockers))

        unresolved_evidence = any(
            _is_evidence_gap(reason)
            for hypothesis in hypotheses.values()
            for reason in hypothesis.missing_or_conflicting_evidence
        )
        if i3.risk_configuration_status is not RiskConfigurationStatus.MATCHED or missing_exposure \
                or not hypotheses or unresolved_evidence:
            readiness = ReadinessState.CONTEXT_INCOMPLETE
        elif global_policy_blockers:
            readiness = ReadinessState.CONTEXT_COMPLETE_WITH_POLICY_BLOCKERS
        else:
            readiness = ReadinessState.CONTEXT_COMPLETE_UNQUALIFIED
        limitations = (
            "Readiness describes context completeness only; it is not strategy approval, risk approval, or permission to trade.",
            "I3 policy statuses are descriptive and the Portfolio Simulator remains authoritative.",
            "I4 does not re-run I1, I2, or I3 and does not infer a missing assessment or exposure observation.",
            "SHA-256 identities verify content relationships but are not producer signatures or independent governance evidence.",
            "No model evidence is promoted; existing BTC intelligence evidence remains research-only.",
        )
        reasons = tuple(dict.fromkeys(["I4 always abstains from strategy selection."] + account_blockers))
        return CrossLayerReadinessAssessment(
            source_i1_selection_id=i1.selection_id,
            source_i2_assessment_id=i2.assessment_id,
            source_i3_assessment_id=i3.assessment_id,
            portfolio_snapshot_sha256=portfolio_hash,
            risk_config_sha256=portfolio.risk_config_sha256,
            instrument_id=i1.instrument_id, venue=i1.venue,
            assessment_timestamp=portfolio.timestamp, generated_at=portfolio.timestamp,
            risk_configuration_status=i3.risk_configuration_status,
            readiness_state=readiness,
            candidates=tuple(candidates),
            account_policy_diagnostics=tuple(
                PolicyDiagnosticReference(item.constraint_id, item.observed_value,
                                          item.configured_threshold, item.headroom,
                                          item.status, item.comparison)
                for item in i3.constraints
            ),
            account_blockers=tuple(account_blockers),
            limitations=limitations, abstention_reasons=reasons,
        )
