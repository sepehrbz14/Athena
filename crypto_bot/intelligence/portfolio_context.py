"""I2 account-context diagnostics for non-actionable I1 hypotheses.

This module reads immutable snapshots only. It summarizes recorded portfolio
state and never allocates, sizes, admits, or executes an intent.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any

from ..portfolio_simulator import (PendingOrderSnapshot, PortfolioSafetyState,
                                   PortfolioRejection, PortfolioSnapshot, PositionSnapshot)
from .strategy_selection import SelectionStatus, StrategySelectionAssessment


SCHEMA_VERSION = "athena.portfolio_context_assessment.v1"
ENGINE_VERSION = "i2-shadow.1"


@dataclass(frozen=True, slots=True)
class StrategyExposureObservation:
    strategy_id: str
    same_instrument_position_count: int
    same_instrument_gross_notional_usdt: float
    same_instrument_stop_risk_usdt: float
    same_instrument_pending_order_count: int
    same_instrument_reserved_collateral_usdt: float
    same_strategy_position_count: int
    same_strategy_pending_order_count: int
    observation_notes: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_notes", tuple(self.observation_notes))

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_id": self.strategy_id,
            "same_instrument_position_count": self.same_instrument_position_count,
            "same_instrument_gross_notional_usdt": self.same_instrument_gross_notional_usdt,
            "same_instrument_stop_risk_usdt": self.same_instrument_stop_risk_usdt,
            "same_instrument_pending_order_count": self.same_instrument_pending_order_count,
            "same_instrument_reserved_collateral_usdt": self.same_instrument_reserved_collateral_usdt,
            "same_strategy_position_count": self.same_strategy_position_count,
            "same_strategy_pending_order_count": self.same_strategy_pending_order_count,
            "observation_notes": list(self.observation_notes),
        }


@dataclass(frozen=True, slots=True)
class PortfolioExposureGroup:
    instrument_id: str
    strategy_id: str
    position_count: int
    long_position_count: int
    short_position_count: int
    gross_notional_usdt: float
    aggregate_stop_risk_usdt: float
    pending_order_count: int
    reserved_collateral_usdt: float

    def to_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in (
            "instrument_id", "strategy_id", "position_count", "long_position_count",
            "short_position_count", "gross_notional_usdt", "aggregate_stop_risk_usdt",
            "pending_order_count", "reserved_collateral_usdt")}


@dataclass(frozen=True, slots=True)
class AccountContextDiagnostics:
    equity_usdt: float
    drawdown_fraction: float
    gross_exposure_usdt: float
    aggregate_stop_risk_usdt: float
    available_collateral_usdt: float
    used_margin_usdt: float
    reserved_margin_usdt: float
    reserved_collateral_usdt: float
    maintenance_margin_usdt: float
    margin_utilization: float | None
    initial_margin_utilization: float | None
    safety_state: PortfolioSafetyState
    liquidation_required: bool
    position_count: int
    exposure_group_count: int
    pending_order_count: int
    exposure_groups: tuple[PortfolioExposureGroup, ...]
    observation_notes: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "exposure_groups", tuple(self.exposure_groups))
        object.__setattr__(self, "observation_notes", tuple(self.observation_notes))

    def to_dict(self) -> dict[str, Any]:
        return {
            "equity_usdt": self.equity_usdt,
            "drawdown_fraction": self.drawdown_fraction,
            "gross_exposure_usdt": self.gross_exposure_usdt,
            "aggregate_stop_risk_usdt": self.aggregate_stop_risk_usdt,
            "available_collateral_usdt": self.available_collateral_usdt,
            "used_margin_usdt": self.used_margin_usdt,
            "reserved_margin_usdt": self.reserved_margin_usdt,
            "reserved_collateral_usdt": self.reserved_collateral_usdt,
            "maintenance_margin_usdt": self.maintenance_margin_usdt,
            "margin_utilization": self.margin_utilization,
            "initial_margin_utilization": self.initial_margin_utilization,
            "safety_state": self.safety_state.value,
            "liquidation_required": self.liquidation_required,
            "position_count": self.position_count,
            "exposure_group_count": self.exposure_group_count,
            "pending_order_count": self.pending_order_count,
            "exposure_groups": [item.to_dict() for item in self.exposure_groups],
            "observation_notes": list(self.observation_notes),
        }


@dataclass(frozen=True, slots=True)
class PortfolioContextAssessment:
    source_selection_id: str
    portfolio_snapshot_sha256: str
    target_instrument_id: str
    portfolio_snapshot_timestamp: datetime
    generated_at: datetime
    diagnostics: AccountContextDiagnostics
    strategy_exposures: tuple[StrategyExposureObservation, ...]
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
        object.__setattr__(self, "strategy_exposures", tuple(self.strategy_exposures))
        object.__setattr__(self, "abstention_reasons", tuple(self.abstention_reasons))
        if self.schema_version != SCHEMA_VERSION or self.status != "abstain":
            raise ValueError("I2 emits only the v1 abstaining contract")
        if self.selected_strategy_id is not None or self.actionable:
            raise ValueError("I2 cannot select, allocate, or authorize a strategy")
        if not isinstance(self.diagnostics, AccountContextDiagnostics):
            raise TypeError("I2 diagnostics must use the immutable diagnostics contract")
        if not all(isinstance(item, StrategyExposureObservation) for item in self.strategy_exposures):
            raise TypeError("I2 exposure observations must be immutable contract records")
        if not all(isinstance(item, str) and item for item in self.abstention_reasons):
            raise ValueError("I2 abstention reasons must be explicit")
        if any(len(value) != 64 or any(char not in "0123456789abcdef" for char in value)
               for value in (self.source_selection_id, self.portfolio_snapshot_sha256)):
            raise ValueError("I2 provenance identities must be lowercase SHA-256")
        if not isinstance(self.target_instrument_id, str) or not self.target_instrument_id:
            raise ValueError("I2 target instrument identity is required")
        body = self._body()
        expected = _digest(body)
        if self.assessment_id and self.assessment_id != expected:
            raise ValueError("I2 assessment identity does not match canonical content")
        object.__setattr__(self, "assessment_id", expected)

    def _body(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "assessment_id": "",
            "source_selection_id": self.source_selection_id,
            "portfolio_snapshot_sha256": self.portfolio_snapshot_sha256,
            "target_instrument_id": self.target_instrument_id,
            "portfolio_snapshot_timestamp": _timestamp(self.portfolio_snapshot_timestamp),
            "generated_at": _timestamp(self.generated_at),
            "engine_version": self.engine_version,
            "status": "abstain",
            "selected_strategy_id": None,
            "actionable": False,
            "diagnostics": self.diagnostics.to_dict(),
            "strategy_exposures": [item.to_dict() for item in self.strategy_exposures],
            "abstention_reasons": list(self.abstention_reasons),
        }

    def to_dict(self) -> dict[str, Any]:
        result = self._body()
        result["assessment_id"] = self.assessment_id
        return result


def _utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be timezone-aware UTC")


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
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("portfolio snapshot contains a non-finite value")
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _selection_is_canonical(selection: StrategySelectionAssessment) -> bool:
    # Subclasses can override ``to_dict`` and otherwise present a fabricated
    # digest body. Keep provenance checks bound to the exact I1 contract type.
    if type(selection) is not StrategySelectionAssessment:
        return False
    body = selection.to_dict()
    supplied = body.pop("selection_id", None)
    return (supplied == _digest(body) and selection.status is SelectionStatus.ABSTAIN
            and selection.selected_strategy_id is None and not selection.actionable)


class PortfolioContextEngine:
    """Read-only I1-to-portfolio context adapter; every result abstains."""

    __slots__ = ()

    def assess(self, selection: StrategySelectionAssessment, portfolio: PortfolioSnapshot,
               *, target_instrument_id: str) -> PortfolioContextAssessment:
        if type(selection) is not StrategySelectionAssessment:
            raise TypeError("I2 requires an immutable I1 StrategySelectionAssessment")
        if not isinstance(portfolio, PortfolioSnapshot):
            raise TypeError("I2 requires an immutable PortfolioSnapshot")
        if not isinstance(target_instrument_id, str) or not target_instrument_id.strip():
            raise ValueError("target instrument identity is required")
        if not _selection_is_canonical(selection):
            raise ValueError("I1 selection provenance or abstention invariants are invalid")
        if selection.instrument_id != target_instrument_id:
            raise ValueError("target instrument does not match I1 selection instrument")
        _utc(portfolio.timestamp, "portfolio snapshot timestamp")
        if selection.generated_at != portfolio.timestamp:
            raise ValueError("I1 assessment and portfolio snapshot timestamps must match exactly")
        if not isinstance(portfolio.safety_state, PortfolioSafetyState):
            raise ValueError("portfolio safety state is invalid")
        if not isinstance(portfolio.positions, tuple) or not all(isinstance(item, PositionSnapshot) for item in portfolio.positions):
            raise TypeError("portfolio positions must be immutable PositionSnapshot tuples")
        if not isinstance(portfolio.pending_orders, tuple) or not all(isinstance(item, PendingOrderSnapshot) for item in portfolio.pending_orders):
            raise TypeError("pending orders must be immutable PendingOrderSnapshot tuples")
        if not isinstance(portfolio.recent_rejections, tuple) or not all(
                isinstance(item, PortfolioRejection) for item in portfolio.recent_rejections):
            raise TypeError("recent rejections must be immutable PortfolioRejection tuples")
        _validate_finite_snapshot(portfolio)

        snapshot_payload = _jsonable(portfolio)
        portfolio_hash = _digest(snapshot_payload)
        target_positions = tuple(item for item in portfolio.positions if item.instrument_id == target_instrument_id)
        target_orders = tuple(item for item in portfolio.pending_orders if item.instrument_id == target_instrument_id)
        group_keys = sorted({(item.instrument_id, item.strategy_id) for item in portfolio.positions}
                            | {(item.instrument_id, item.strategy_id) for item in portfolio.pending_orders})
        account_groups = []
        for instrument_id, strategy_id in group_keys:
            positions = tuple(item for item in portfolio.positions
                              if item.instrument_id == instrument_id and item.strategy_id == strategy_id)
            orders = tuple(item for item in portfolio.pending_orders
                           if item.instrument_id == instrument_id and item.strategy_id == strategy_id)
            account_groups.append(PortfolioExposureGroup(
                instrument_id=instrument_id, strategy_id=strategy_id,
                position_count=len(positions),
                long_position_count=sum(item.direction.lower() == "long" for item in positions),
                short_position_count=sum(item.direction.lower() == "short" for item in positions),
                gross_notional_usdt=math.fsum(item.notional_usdt for item in positions),
                aggregate_stop_risk_usdt=math.fsum(item.stop_risk_usdt for item in positions),
                pending_order_count=len(orders),
                reserved_collateral_usdt=math.fsum(item.reserved_collateral_usdt for item in orders),
            ))
        strategy_exposures = []
        for hypothesis in selection.hypotheses:
            strategy_positions = tuple(item for item in target_positions if item.strategy_id == hypothesis.strategy_id)
            strategy_orders = tuple(item for item in target_orders if item.strategy_id == hypothesis.strategy_id)
            notes = ["Observed fields only; no risk approval or allocation is implied."]
            if strategy_positions:
                notes.append("Existing positions already use this strategy and target instrument.")
            if strategy_orders:
                notes.append("Pending orders already reserve collateral for this strategy and target instrument.")
            if portfolio.safety_state is not PortfolioSafetyState.NORMAL or portfolio.liquidation_required:
                notes.append("Portfolio safety/liquidation restriction remains authoritative and is not overridden by I2.")
            if not hypothesis.hypothesis_generated:
                notes.append("I1 did not generate a context-complete hypothesis for this candidate.")
            if any("conflict" in item for item in hypothesis.missing_or_conflicting_evidence):
                notes.append("I1 reported conflicting context; I2 does not resolve it.")
            strategy_exposures.append(StrategyExposureObservation(
                strategy_id=hypothesis.strategy_id,
                same_instrument_position_count=len(target_positions),
                same_instrument_gross_notional_usdt=math.fsum(item.notional_usdt for item in target_positions),
                same_instrument_stop_risk_usdt=math.fsum(item.stop_risk_usdt for item in target_positions),
                same_instrument_pending_order_count=len(target_orders),
                same_instrument_reserved_collateral_usdt=math.fsum(item.reserved_collateral_usdt for item in target_orders),
                same_strategy_position_count=len(strategy_positions),
                same_strategy_pending_order_count=len(strategy_orders),
                observation_notes=tuple(notes),
            ))

        notes = []
        if portfolio.drawdown_fraction > 0:
            notes.append("Nonzero drawdown is reported from the portfolio snapshot; I2 does not set a threshold.")
        if portfolio.safety_state is not PortfolioSafetyState.NORMAL or portfolio.liquidation_required:
            notes.append("Existing safety or liquidation state is preserved without modification.")
        if not portfolio.positions:
            notes.append("No positions are present in this snapshot.")
        if not portfolio.pending_orders:
            notes.append("No pending orders are present in this snapshot.")
        if not any(item.hypothesis_generated for item in selection.hypotheses):
            notes.append("I1 supplied no context-complete suitability hypothesis.")
        if not any(item.qualification.value == "independently_validated"
                   for hypothesis in selection.hypotheses for item in hypothesis.supporting_assessments):
            notes.append("I1 evidence is not independently validated; suitability remains unqualified.")
        diagnostics = AccountContextDiagnostics(
            equity_usdt=portfolio.equity_usdt,
            drawdown_fraction=portfolio.drawdown_fraction,
            gross_exposure_usdt=portfolio.gross_exposure_usdt,
            aggregate_stop_risk_usdt=portfolio.aggregate_stop_risk_usdt,
            available_collateral_usdt=portfolio.available_collateral_usdt,
            used_margin_usdt=portfolio.used_margin_usdt,
            reserved_margin_usdt=portfolio.reserved_margin_usdt,
            reserved_collateral_usdt=portfolio.reserved_collateral_usdt,
            maintenance_margin_usdt=portfolio.maintenance_margin_usdt,
            margin_utilization=portfolio.margin_utilization,
            initial_margin_utilization=portfolio.initial_margin_utilization,
            safety_state=portfolio.safety_state,
            liquidation_required=portfolio.liquidation_required,
            position_count=len(portfolio.positions),
            exposure_group_count=len(account_groups),
            pending_order_count=len(portfolio.pending_orders),
            exposure_groups=tuple(account_groups),
            observation_notes=tuple(notes),
        )
        reasons = ["I2 is diagnostic-only and never selects, allocates, or authorizes a strategy."]
        reasons.append("I1 remains abstaining and its evidence is research-only.")
        if portfolio.safety_state is not PortfolioSafetyState.NORMAL or portfolio.liquidation_required:
            reasons.append(f"portfolio_safety_restriction:{portfolio.safety_state.value}")
        return PortfolioContextAssessment(
            source_selection_id=selection.selection_id,
            portfolio_snapshot_sha256=portfolio_hash,
            target_instrument_id=target_instrument_id,
            portfolio_snapshot_timestamp=portfolio.timestamp,
            generated_at=portfolio.timestamp,
            diagnostics=diagnostics,
            strategy_exposures=tuple(strategy_exposures),
            abstention_reasons=tuple(reasons),
        )


def _validate_finite_snapshot(snapshot: PortfolioSnapshot) -> None:
    numeric_fields = (
        "cash_usdt", "equity_usdt", "available_collateral_usdt", "used_margin_usdt",
        "reserved_margin_usdt", "reserved_collateral_usdt", "gross_exposure_usdt",
        "aggregate_stop_risk_usdt", "maintenance_margin_usdt", "drawdown_fraction", "return_fraction",
    )
    for name in numeric_fields:
        value = getattr(snapshot, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"portfolio snapshot {name} must be finite numeric data")
    for name in ("margin_utilization", "initial_margin_utilization", "leverage"):
        value = getattr(snapshot, name)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError(f"portfolio snapshot {name} must be finite or null")
    for position in snapshot.positions:
        _validate_finite_values(position, ("quantity", "average_entry_price", "mark_price", "stop_price",
                                           "notional_usdt", "stop_risk_usdt", "maintenance_margin_usdt",
                                           "risk_contribution_fraction", "leverage"))
    for order in snapshot.pending_orders:
        _validate_finite_values(order, ("remaining_quantity", "reference_price", "reserved_collateral_usdt"))
        _utc(order.available_at, "pending order availability")


def _validate_finite_values(record: Any, fields: tuple[str, ...]) -> None:
    for name in fields:
        value = getattr(record, name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"portfolio snapshot {name} must be finite numeric data")
