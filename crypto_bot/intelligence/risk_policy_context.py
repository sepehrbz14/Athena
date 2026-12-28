"""I3 read-only diagnostics against the risk config captured by a snapshot."""
from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any

from ..portfolio_simulator import PortfolioRiskConfig, PortfolioSnapshot
from .portfolio_context import PortfolioContextAssessment, _utc


SCHEMA_VERSION = "athena.risk_policy_context_assessment.v1"
ENGINE_VERSION = "i3-shadow.1"


class PolicyStatus(str, Enum):
    WITHIN_LIMIT = "within_limit"
    AT_LIMIT = "at_limit"
    EXCEEDED = "exceeded"
    UNAVAILABLE = "unavailable"
    INFORMATIONAL = "informational"


class RiskConfigurationStatus(str, Enum):
    MATCHED = "matched"
    MISSING_SNAPSHOT_PROVENANCE = "missing_snapshot_provenance"
    CONFIG_OBJECT_UNAVAILABLE = "config_object_unavailable"


@dataclass(frozen=True, slots=True)
class ConstraintDiagnostic:
    constraint_id: str
    observed_value: float | int | None
    configured_threshold: float | int | None
    headroom: float | None
    status: PolicyStatus
    comparison: str
    notes: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.constraint_id, str) or not self.constraint_id:
            raise ValueError("constraint_id is required")
        if not isinstance(self.status, PolicyStatus):
            raise TypeError("constraint status must use PolicyStatus")
        if self.comparison not in {"maximum", "minimum", "informational", "configuration_reference", "unavailable"}:
            raise ValueError("unsupported constraint comparison")
        for field_name in ("observed_value", "configured_threshold", "headroom"):
            value = getattr(self, field_name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value)):
                raise ValueError(f"{field_name} must be finite numeric data or null")
        object.__setattr__(self, "notes", tuple(self.notes))
        if not all(isinstance(item, str) and item for item in self.notes):
            raise ValueError("constraint notes must be nonempty strings")

    def to_dict(self) -> dict[str, Any]:
        return {"constraint_id": self.constraint_id, "observed_value": self.observed_value,
                "configured_threshold": self.configured_threshold, "headroom": self.headroom,
                "status": self.status.value, "comparison": self.comparison, "notes": list(self.notes)}


@dataclass(frozen=True, slots=True)
class RiskPolicyContextAssessment:
    source_i2_assessment_id: str
    source_i1_selection_id: str
    portfolio_snapshot_sha256: str
    risk_config_sha256: str | None
    risk_configuration_status: RiskConfigurationStatus
    portfolio_snapshot_timestamp: datetime
    generated_at: datetime
    constraints: tuple[ConstraintDiagnostic, ...]
    limitations: tuple[str, ...]
    abstention_reasons: tuple[str, ...]
    schema_version: str = SCHEMA_VERSION
    engine_version: str = ENGINE_VERSION
    assessment_id: str = ""
    status: str = "abstain"
    selected_strategy_id: None = None
    actionable: bool = False

    def __post_init__(self) -> None:
        _utc(self.portfolio_snapshot_timestamp, "portfolio_snapshot_timestamp")
        _utc(self.generated_at, "generated_at")
        object.__setattr__(self, "constraints", tuple(self.constraints))
        object.__setattr__(self, "limitations", tuple(self.limitations))
        object.__setattr__(self, "abstention_reasons", tuple(self.abstention_reasons))
        if self.schema_version != SCHEMA_VERSION or self.status != "abstain":
            raise ValueError("I3 emits only a v1 abstaining assessment")
        if self.engine_version != ENGINE_VERSION:
            raise ValueError("I3 engine version is fixed by this contract implementation")
        if self.selected_strategy_id is not None or self.actionable:
            raise ValueError("I3 cannot select, allocate, size, or authorize")
        if not all(isinstance(item, ConstraintDiagnostic) for item in self.constraints):
            raise TypeError("I3 constraints must use immutable diagnostic records")
        if not isinstance(self.risk_configuration_status, RiskConfigurationStatus):
            raise TypeError("risk_configuration_status must use RiskConfigurationStatus")
        if not all(isinstance(item, str) and item for item in self.limitations + self.abstention_reasons):
            raise ValueError("limitations and abstention reasons must be nonempty strings")
        if not self.abstention_reasons or not self.limitations:
            raise ValueError("I3 requires explicit abstention reasons and limitations")
        for value in (self.source_i2_assessment_id, self.source_i1_selection_id, self.portfolio_snapshot_sha256):
            if not _is_sha256(value):
                raise ValueError("I3 provenance values must be lowercase SHA-256")
        if self.risk_config_sha256 is not None and not _is_sha256(self.risk_config_sha256):
            raise ValueError("risk config identity must be lowercase SHA-256 or null")
        expected = _digest(self._body())
        if self.assessment_id and self.assessment_id != expected:
            raise ValueError("I3 assessment ID does not match canonical content")
        object.__setattr__(self, "assessment_id", expected)

    def _body(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "assessment_id": "",
                "source_i2_assessment_id": self.source_i2_assessment_id,
                "source_i1_selection_id": self.source_i1_selection_id,
                "portfolio_snapshot_sha256": self.portfolio_snapshot_sha256,
                "risk_config_sha256": self.risk_config_sha256,
                "risk_configuration_status": self.risk_configuration_status.value,
                "portfolio_snapshot_timestamp": _timestamp(self.portfolio_snapshot_timestamp),
                "generated_at": _timestamp(self.generated_at), "engine_version": self.engine_version,
                "status": "abstain", "selected_strategy_id": None, "actionable": False,
                "constraints": [item.to_dict() for item in self.constraints],
                "limitations": list(self.limitations), "abstention_reasons": list(self.abstention_reasons)}

    def to_dict(self) -> dict[str, Any]:
        result = self._body()
        result["assessment_id"] = self.assessment_id
        return result


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _timestamp(value: datetime) -> str:
    _utc(value, "timestamp")
    return value.isoformat().replace("+00:00", "Z")


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime): return _timestamp(value)
    if isinstance(value, Enum): return value.value
    if is_dataclass(value): return _jsonable(asdict(value))
    if isinstance(value, dict): return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)): return [_jsonable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value): raise ValueError("non-finite value in provenance")
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _portfolio_digest(snapshot: PortfolioSnapshot) -> str:
    return _digest(_jsonable(snapshot))


def _i2_is_canonical(assessment: PortfolioContextAssessment) -> bool:
    body = assessment.to_dict()
    supplied = body.get("assessment_id")
    body["assessment_id"] = ""
    return (supplied == _digest(body) and assessment.status == "abstain"
            and assessment.selected_strategy_id is None and not assessment.actionable)


def _compare_max(identifier: str, observed: float | int | None, threshold: float | int | None,
                 notes: tuple[str, ...] = ()) -> ConstraintDiagnostic:
    if observed is None or threshold is None:
        return ConstraintDiagnostic(identifier, observed, threshold, None, PolicyStatus.UNAVAILABLE, "maximum", notes)
    if observed > threshold: status = PolicyStatus.EXCEEDED
    elif observed == threshold: status = PolicyStatus.AT_LIMIT
    else: status = PolicyStatus.WITHIN_LIMIT
    return ConstraintDiagnostic(identifier, observed, threshold, threshold - observed, status, "maximum", notes)


def _compare_min(identifier: str, observed: float | int | None, threshold: float | int | None,
                 notes: tuple[str, ...] = ()) -> ConstraintDiagnostic:
    if observed is None or threshold is None:
        return ConstraintDiagnostic(identifier, observed, threshold, None, PolicyStatus.UNAVAILABLE, "minimum", notes)
    if observed < threshold: status = PolicyStatus.EXCEEDED
    elif observed == threshold: status = PolicyStatus.AT_LIMIT
    else: status = PolicyStatus.WITHIN_LIMIT
    return ConstraintDiagnostic(identifier, observed, threshold, observed - threshold, status, "minimum", notes)


def _unavailable_constraints(portfolio: PortfolioSnapshot, target_instrument_id: str
                             ) -> tuple[ConstraintDiagnostic, ...]:
    observed: dict[str, float | int | None] = {
        "max_gross_exposure_usdt": portfolio.gross_exposure_usdt,
        "max_simultaneous_positions": len(
            {item.instrument_id for item in portfolio.positions}
            | {item.instrument_id for item in portfolio.pending_orders}
        ),
        "max_used_margin_fraction": portfolio.initial_margin_utilization,
        "minimum_free_collateral_usdt": portfolio.available_collateral_usdt,
        "max_aggregate_stop_risk_usdt": portfolio.aggregate_stop_risk_usdt,
        "max_leverage": portfolio.leverage,
        "max_entry_risk_usdt": None,
        "max_participation_rate": None,
        "minimum_quantity": None,
        "maintenance_margin_requirement": portfolio.equity_usdt,
        "margin_warning_utilization": (max(portfolio.margin_utilization, portfolio.initial_margin_utilization)
                                        if portfolio.margin_utilization is not None
                                        and portfolio.initial_margin_utilization is not None else None),
    }
    instruments = sorted({target_instrument_id} | {item.instrument_id for item in portfolio.positions}
                         | {item.instrument_id for item in portfolio.pending_orders})
    for instrument in instruments:
        notional = math.fsum(item.notional_usdt for item in portfolio.positions
                             if item.instrument_id == instrument)
        notional += math.fsum(item.remaining_quantity * item.reference_price
                              for item in portfolio.pending_orders if item.instrument_id == instrument)
        observed[f"max_instrument_notional_usdt:{instrument}"] = notional
    result = [ConstraintDiagnostic(name, value, None, None, PolicyStatus.UNAVAILABLE,
                                   "unavailable", ("Risk threshold is unavailable because config provenance is absent or unverified.",))
              for name, value in observed.items()]
    result.extend((
        ConstraintDiagnostic("configured_entry_leverage", None, None, None, PolicyStatus.UNAVAILABLE,
                             "unavailable", ("Risk config object is not verifiably available.",)),
        ConstraintDiagnostic("maintenance_margin_rate:default", None, None, None, PolicyStatus.UNAVAILABLE,
                             "unavailable", ("Risk config object is not verifiably available.",)),
    ))
    result.extend(ConstraintDiagnostic(f"maintenance_margin_rate:{instrument}", None, None, None,
                                       PolicyStatus.UNAVAILABLE, "unavailable",
                                       ("Effective maintenance rate is unavailable without verified config.",))
                  for instrument in instruments)
    return tuple(result)


class RiskPolicyContextEngine:
    """Compares stored portfolio metrics to the config identity captured by that snapshot."""

    __slots__ = ()

    def assess(self, i2: PortfolioContextAssessment, portfolio: PortfolioSnapshot,
               risk_config: PortfolioRiskConfig | None = None) -> RiskPolicyContextAssessment:
        if not isinstance(i2, PortfolioContextAssessment) or type(i2) is not PortfolioContextAssessment:
            raise TypeError("I3 requires the canonical immutable I2 assessment")
        if type(portfolio) is not PortfolioSnapshot:
            raise TypeError("I3 requires an immutable PortfolioSnapshot")
        if not _i2_is_canonical(i2):
            raise ValueError("I2 assessment identity or abstention invariants are invalid")
        snapshot_hash = _portfolio_digest(portfolio)
        if portfolio.timestamp != i2.portfolio_snapshot_timestamp:
            raise ValueError("I2 and portfolio timestamps differ")
        if snapshot_hash != i2.portfolio_snapshot_sha256:
            raise ValueError("I2 assessment does not refer to this portfolio snapshot")
        if i2.target_instrument_id == "" or not _is_sha256(i2.source_selection_id):
            raise ValueError("I2 source identity is invalid")

        captured_hash = portfolio.risk_config_sha256
        config_status = RiskConfigurationStatus.MATCHED
        if captured_hash is None:
            config_status = RiskConfigurationStatus.MISSING_SNAPSHOT_PROVENANCE
            constraints = _unavailable_constraints(portfolio, i2.target_instrument_id)
        elif not _is_sha256(captured_hash):
            raise ValueError("snapshot risk config provenance is malformed")
        elif risk_config is None:
            config_status = RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE
            constraints = _unavailable_constraints(portfolio, i2.target_instrument_id)
        else:
            if type(risk_config) is not PortfolioRiskConfig:
                raise TypeError("risk config must be the canonical PortfolioRiskConfig type")
            supplied_hash = risk_config.canonical_sha256
            if supplied_hash != captured_hash:
                raise ValueError("supplied risk config does not match snapshot-captured identity")
            constraints = self._diagnostics(portfolio, risk_config, i2.target_instrument_id)

        limitations = (
            "Policy diagnostics compare recorded metrics; the Portfolio Simulator remains authoritative for admission, liquidation, accounting, and execution.",
            "A SHA-256 identity binds configuration content but is not a signature or proof of producer identity.",
            "Per-entry risk and order-size constraints cannot be evaluated without a proposed entry, which I3 does not create.",
        )
        reasons = ["I3 is shadow-only and cannot select a strategy or propose an allocation."]
        reasons.append("I1 remains abstaining; I3 does not promote I1/I2 evidence.")
        if config_status is not RiskConfigurationStatus.MATCHED:
            reasons.append(f"risk_configuration_unavailable:{config_status.value}")
        return RiskPolicyContextAssessment(
            source_i2_assessment_id=i2.assessment_id,
            source_i1_selection_id=i2.source_selection_id,
            portfolio_snapshot_sha256=snapshot_hash,
            risk_config_sha256=captured_hash,
            risk_configuration_status=config_status,
            portfolio_snapshot_timestamp=portfolio.timestamp,
            generated_at=portfolio.timestamp,
            constraints=constraints,
            limitations=limitations,
            abstention_reasons=tuple(reasons),
        )

    @staticmethod
    def _diagnostics(portfolio: PortfolioSnapshot, config: PortfolioRiskConfig,
                     target_instrument_id: str) -> tuple[ConstraintDiagnostic, ...]:
        active_instruments = {item.instrument_id for item in portfolio.positions}
        active_instruments.update(item.instrument_id for item in portfolio.pending_orders)
        result = [
            _compare_max("max_gross_exposure_usdt", portfolio.gross_exposure_usdt, config.max_gross_exposure_usdt),
            _compare_max("max_simultaneous_positions", len(active_instruments), config.max_simultaneous_positions,
                         ("The simulator counts occupied instruments across positions and pending orders.",)),
            _compare_max("max_used_margin_fraction", portfolio.initial_margin_utilization, config.max_used_margin_fraction),
            _compare_min("minimum_free_collateral_usdt", portfolio.available_collateral_usdt, config.minimum_free_collateral_usdt),
            _compare_max("max_aggregate_stop_risk_usdt", portfolio.aggregate_stop_risk_usdt, config.max_aggregate_stop_risk_usdt),
            _compare_max("max_leverage", portfolio.leverage, config.max_leverage),
            _compare_max("max_entry_risk_usdt", None, config.max_entry_risk_usdt,
                         ("No proposed entry exists in the I1/I2 input; no per-entry comparison is made.",)),
            _compare_max("max_participation_rate", None, config.max_participation_rate,
                         ("No proposed order or market-bar volume is present in the I1/I2 input.",)),
            ConstraintDiagnostic("minimum_quantity", None, config.minimum_quantity, None,
                                 PolicyStatus.UNAVAILABLE, "minimum",
                                 ("I3 creates no quantity or order proposal.",)),
            ConstraintDiagnostic("configured_entry_leverage", None, config.leverage, None,
                                 PolicyStatus.INFORMATIONAL, "informational",
                                 ("This is the simulator's configured entry leverage; I3 creates no entry.",)),
        ]
        instruments = sorted({target_instrument_id}
                             | {item.instrument_id for item in portfolio.positions}
                             | {item.instrument_id for item in portfolio.pending_orders})
        for instrument in instruments:
            observed = math.fsum(item.notional_usdt for item in portfolio.positions
                                 if item.instrument_id == instrument)
            observed += math.fsum(item.remaining_quantity * item.reference_price
                                  for item in portfolio.pending_orders if item.instrument_id == instrument)
            result.append(_compare_max(f"max_instrument_notional_usdt:{instrument}", observed,
                                       config.max_instrument_notional_usdt,
                                       ("Observed notional includes positions and pending orders, matching simulator admission accounting.",)))
        warning_utilization = (max(portfolio.margin_utilization, portfolio.initial_margin_utilization)
                               if portfolio.margin_utilization is not None
                               and portfolio.initial_margin_utilization is not None else None)
        result.append(_compare_max("margin_warning_utilization", warning_utilization,
                                   config.margin_warning_utilization,
                                   ("The simulator warns when max(maintenance, initial margin utilization) is >= this threshold.",)))
        maintenance_headroom = portfolio.equity_usdt - portfolio.maintenance_margin_usdt
        maintenance_status = (PolicyStatus.INFORMATIONAL if not portfolio.positions else
                              PolicyStatus.EXCEEDED if portfolio.equity_usdt <= portfolio.maintenance_margin_usdt
                              else PolicyStatus.WITHIN_LIMIT)
        maintenance_notes = ("No positions exist, so the maintenance requirement is not currently an active liquidation threshold.",)
        if portfolio.positions:
            maintenance_notes = ("Equality is a simulator maintenance breach when positions exist. This comparison is descriptive.",)
        result.append(ConstraintDiagnostic("maintenance_margin_requirement", portfolio.equity_usdt,
                                           portfolio.maintenance_margin_usdt, maintenance_headroom,
                                           maintenance_status, "minimum",
                                           maintenance_notes))
        result.append(ConstraintDiagnostic("maintenance_margin_rate:default", None,
                                           config.maintenance_margin_rate, None, PolicyStatus.INFORMATIONAL,
                                           "configuration_reference", ("Default rate is used where no instrument override exists; application is simulator-owned.",)))
        overrides = dict(config.instrument_maintenance_margin_rates)
        for instrument in instruments:
            result.append(ConstraintDiagnostic(f"maintenance_margin_rate:{instrument}", None,
                                               overrides.get(instrument, config.maintenance_margin_rate), None,
                                               PolicyStatus.INFORMATIONAL, "configuration_reference",
                                               ("Effective configured rate; application is simulator-owned.",)))
        return tuple(result)
