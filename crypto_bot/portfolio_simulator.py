"""Deterministic shared-account multi-position portfolio simulation.

This module owns allocation and event orchestration only. Fill economics are
delegated to ``BarExecutionModel`` and all cash, position, margin, and journal
accounting are delegated to ``PortfolioLedger``. Decision producers are
model-independent and receive immutable snapshots plus only the bars that have
already closed.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Protocol, Sequence

from .controls import KillSwitch, KillSwitchConfig
from .execution import BarExecutionModel, valid_prior_volume
from .models import Candle, Position, Side, Trade
from .portfolio_ledger import D, PortfolioLedger
from .risk import PositionSizer, RiskConfig


UTC = timezone.utc
PORTFOLIO_RISK_CONFIG_SCHEMA_VERSION = "athena.portfolio_risk_config.v1"


@dataclass(frozen=True, slots=True)
class DecisionProvenance:
    """Immutable origin record required for every proposed decision."""

    origin: str
    artifact_sha256: str
    schema_version: str


class PortfolioSafetyState(str, Enum):
    NORMAL = "NORMAL"
    MARGIN_WARNING = "MARGIN_WARNING"
    LIQUIDATION_REQUIRED = "LIQUIDATION_REQUIRED"
    LIQUIDATION_IN_PROGRESS = "LIQUIDATION_IN_PROGRESS"
    LIQUIDATED_SOLVENT = "LIQUIDATED_SOLVENT"
    INSOLVENT = "INSOLVENT"
    PERMANENTLY_HALTED = "PERMANENTLY_HALTED"


@dataclass(frozen=True, slots=True)
class PortfolioDecision:
    """An intent to trade; it carries no authority to allocate or execute."""

    strategy_id: str
    instrument_id: str
    direction: Side | str
    confidence: float
    risk_budget_usdt: float
    signal_id: int | str
    available_at: datetime
    reference_price: float
    stop_price: float
    take_profit: float | None
    provenance: DecisionProvenance | None

    @property
    def decision_id(self) -> str:
        kind = "int" if isinstance(self.signal_id, int) and not isinstance(self.signal_id, bool) else "str"
        return json.dumps([self.instrument_id, kind, self.signal_id], separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class MarketBar:
    instrument_id: str
    candle: Candle


@dataclass(frozen=True, slots=True)
class MarketDataGap:
    """Observed discontinuity; missing candles and prices are never inferred."""

    instrument_id: str
    previous_timestamp: datetime
    next_timestamp: datetime
    missing_intervals: int


class DecisionProducer(Protocol):
    """Model-neutral producer interface; no future bars are supplied."""

    def propose(
        self, snapshot: "PortfolioSnapshot", closed_bars: tuple[MarketBar, ...],
    ) -> Sequence[PortfolioDecision]: ...


@dataclass(frozen=True, slots=True)
class PortfolioRiskConfig:
    initial_equity_usdt: float = 10_000.0
    fee_rate: float = 0.0005
    slippage_bps: float = 5.0
    funding_rate_per_8h: float = 0.0001
    candle_minutes: int = 15
    max_participation_rate: float = 0.05
    leverage: float = 1.0
    max_leverage: float = 3.0
    max_simultaneous_positions: int = 8
    max_instrument_notional_usdt: float = 10_000.0
    max_gross_exposure_usdt: float = 30_000.0
    max_used_margin_fraction: float = 0.80
    minimum_free_collateral_usdt: float = 100.0
    max_aggregate_stop_risk_usdt: float = 500.0
    max_entry_risk_usdt: float = 100.0
    maintenance_margin_rate: float = 0.005
    instrument_maintenance_margin_rates: tuple[tuple[str, float], ...] = ()
    margin_warning_utilization: float = 0.80
    estimated_round_trip_cost_pct: float = 0.002
    minimum_quantity: float = 0.000001

    @property
    def canonical_sha256(self) -> str:
        """Stable identity for the exact immutable config consumed by this run."""
        if type(self) is not PortfolioRiskConfig:
            raise TypeError("risk configuration identity requires the canonical PortfolioRiskConfig type")
        body = {
            "schema_version": PORTFOLIO_RISK_CONFIG_SCHEMA_VERSION,
            "configuration": {name: getattr(self, name) for name in self.__dataclass_fields__},
        }
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(encoded).hexdigest()

    def __post_init__(self) -> None:
        finite_positive = (
            "initial_equity_usdt", "max_leverage", "max_instrument_notional_usdt",
            "max_gross_exposure_usdt", "max_aggregate_stop_risk_usdt",
            "max_entry_risk_usdt", "minimum_quantity",
        )
        for name in finite_positive:
            value = getattr(self, name)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value <= 0):
                raise ValueError(f"{name} must be finite and positive")
        nonnegative = (
            "fee_rate", "slippage_bps", "funding_rate_per_8h",
            "minimum_free_collateral_usdt", "estimated_round_trip_cost_pct",
            "maintenance_margin_rate",
        )
        for name in nonnegative:
            value = getattr(self, name)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0):
                raise ValueError(f"{name} must be finite and nonnegative")
        if (isinstance(self.candle_minutes, bool) or not isinstance(self.candle_minutes, int)
                or self.candle_minutes <= 0):
            raise ValueError("candle_minutes must be a positive integer")
        if (isinstance(self.max_simultaneous_positions, bool)
                or not isinstance(self.max_simultaneous_positions, int)
                or self.max_simultaneous_positions <= 0):
            raise ValueError("max_simultaneous_positions must be a positive integer")
        if (isinstance(self.max_used_margin_fraction, bool)
                or not isinstance(self.max_used_margin_fraction, (int, float))
                or not math.isfinite(self.max_used_margin_fraction)
                or not 0 < self.max_used_margin_fraction <= 1):
            raise ValueError("max_used_margin_fraction must be in (0, 1]")
        if (isinstance(self.max_participation_rate, bool)
                or not isinstance(self.max_participation_rate, (int, float))
                or not math.isfinite(self.max_participation_rate)
                or not 0 < self.max_participation_rate <= 1):
            raise ValueError("max_participation_rate must be in (0, 1]")
        if (isinstance(self.leverage, bool) or not isinstance(self.leverage, (int, float))
                or not math.isfinite(self.leverage)
                or self.leverage <= 0 or self.leverage > self.max_leverage):
            raise ValueError("leverage must be positive and no greater than max_leverage")
        if (isinstance(self.margin_warning_utilization, bool)
                or not isinstance(self.margin_warning_utilization, (int, float))
                or not math.isfinite(self.margin_warning_utilization)
                or not 0 < self.margin_warning_utilization < 1):
            raise ValueError("margin_warning_utilization must be in (0, 1)")
        rates = self.instrument_maintenance_margin_rates
        if not isinstance(rates, tuple):
            raise ValueError("instrument maintenance rates must be an immutable tuple")
        seen_instruments: set[str] = set()
        for item in rates:
            if not isinstance(item, tuple) or len(item) != 2:
                raise ValueError("instrument maintenance rates must be (instrument, rate) pairs")
            instrument, rate = item
            if not isinstance(instrument, str) or not instrument or instrument.strip() != instrument:
                raise ValueError("maintenance-rate instrument must be canonical")
            if instrument in seen_instruments:
                raise ValueError("duplicate instrument maintenance rate")
            if (isinstance(rate, bool) or not isinstance(rate, (int, float))
                    or not math.isfinite(rate) or not 0 <= rate <= 1):
                raise ValueError("instrument maintenance rates must be in [0, 1]")
            seen_instruments.add(instrument)
        if tuple(sorted(rates, key=lambda row: row[0])) != rates:
            raise ValueError("instrument maintenance rates must be sorted by instrument")


@dataclass(frozen=True, slots=True)
class PositionSnapshot:
    position_id: str
    instrument_id: str
    strategy_id: str
    signal_id: int | str
    direction: str
    quantity: float
    average_entry_price: float
    mark_price: float
    stop_price: float
    notional_usdt: float
    stop_risk_usdt: float
    leverage: float | None
    maintenance_margin_usdt: float
    risk_contribution_fraction: float


@dataclass(frozen=True, slots=True)
class PendingOrderSnapshot:
    order_id: str
    instrument_id: str
    strategy_id: str
    signal_id: int | str
    direction: str
    remaining_quantity: float
    reference_price: float
    reserved_collateral_usdt: float
    available_at: datetime


@dataclass(frozen=True, slots=True)
class PortfolioSnapshot:
    """Read-only view; nested values are frozen records or tuples."""

    timestamp: datetime
    cash_usdt: float
    equity_usdt: float
    available_collateral_usdt: float
    used_margin_usdt: float
    reserved_margin_usdt: float
    reserved_collateral_usdt: float
    gross_exposure_usdt: float
    aggregate_stop_risk_usdt: float
    maintenance_margin_usdt: float
    margin_utilization: float | None
    initial_margin_utilization: float | None
    safety_state: PortfolioSafetyState
    liquidation_required: bool
    leverage: float | None
    drawdown_fraction: float
    return_fraction: float
    positions: tuple[PositionSnapshot, ...]
    pending_orders: tuple[PendingOrderSnapshot, ...]
    recent_rejections: tuple["PortfolioRejection", ...]
    risk_config_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class PortfolioRejection:
    timestamp: datetime
    decision_id: str
    instrument_id: str
    strategy_id: str
    signal_id: int | str
    reason: str
    detail: str


@dataclass(frozen=True, slots=True)
class PortfolioEvent:
    timestamp: datetime
    event_type: str
    instrument_id: str | None = None
    signal_id: int | str | None = None
    order_id: str | None = None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class _PositionState:
    instrument_id: str
    strategy_id: str
    signal_id: int | str
    stop_price: float
    opened_at: datetime
    leverage: float
    provenance: DecisionProvenance


@dataclass(slots=True)
class _PendingOrder:
    order_id: str
    decision: PortfolioDecision
    position_id: str
    trade_id: int
    order_sequence: int
    remaining_quantity: float
    reservation_usdt: float
    planned_risk_usdt: float


@dataclass(frozen=True, slots=True)
class PortfolioSimulationResult:
    ledger: PortfolioLedger
    trades: tuple[Trade, ...]
    events: tuple[PortfolioEvent, ...]
    rejections: tuple[PortfolioRejection, ...]
    snapshots: tuple[PortfolioSnapshot, ...]
    final_snapshot: PortfolioSnapshot
    deterministic_sha256: str


def decision_from_frozen_signal(event, *, risk_budget_usdt: float) -> PortfolioDecision:
    """Adapt a Phase 4 admitted signal without reading its source file again."""
    return PortfolioDecision(
        strategy_id=event.strategy, instrument_id=event.instrument_id,
        direction=event.direction, confidence=event.confidence,
        risk_budget_usdt=risk_budget_usdt, signal_id=event.signal_id,
        available_at=event.available_at, reference_price=event.reference_price,
        stop_price=event.stop_price, take_profit=event.take_profit,
        provenance=DecisionProvenance(
            "frozen_signal_capture", event.source_signal_sha256,
            "athena.frozen_signal_csv.v1",
        ),
    )


def _stable_signal_id(value: int | str) -> tuple[str, str]:
    if isinstance(value, bool):
        return ("invalid", str(value))
    return ("int" if isinstance(value, int) else "str", str(value))


def _decision_priority(decision: PortfolioDecision) -> tuple[object, ...]:
    confidence = decision.confidence
    priority = -float(confidence) if (isinstance(confidence, (int, float))
                                      and not isinstance(confidence, bool)
                                      and math.isfinite(confidence)) else math.inf
    return (priority, str(decision.instrument_id),
            str(decision.strategy_id), *_stable_signal_id(decision.signal_id))


def _is_sha256(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return True


class ConcurrentPortfolioSimulator:
    """Single-account event loop with deterministic multi-instrument allocation."""

    def __init__(
        self,
        config: PortfolioRiskConfig | None = None,
        *,
        account_id: str = "athena-phase6",
        kill_switch_config: KillSwitchConfig | None = None,
    ) -> None:
        self.config = config or PortfolioRiskConfig()
        if not account_id or account_id.strip() != account_id:
            raise ValueError("account_id must be nonempty and canonical")
        self.account_id = account_id
        self.ledger = PortfolioLedger(account_id, self.config.initial_equity_usdt)
        self.execution = BarExecutionModel(
            fee_rate=self.config.fee_rate,
            slippage_bps=self.config.slippage_bps,
            funding_rate_per_8h=self.config.funding_rate_per_8h,
            candle_minutes=self.config.candle_minutes,
            max_participation_rate=self.config.max_participation_rate,
        )
        self.kill_switch = KillSwitch(kill_switch_config or KillSwitchConfig())
        self.positions: dict[str, Position] = {}
        self.position_state: dict[str, _PositionState] = {}
        self.instrument_position: dict[str, str] = {}
        self.pending: dict[str, _PendingOrder] = {}
        self.instrument_pending: dict[str, str] = {}
        self.last_marks: dict[str, float] = {}
        self.rejections: list[PortfolioRejection] = []
        self.events: list[PortfolioEvent] = []
        self.trades: list[Trade] = []
        self.snapshots: list[PortfolioSnapshot] = []
        self.initial_equity = self.config.initial_equity_usdt
        self.peak_equity = self.initial_equity
        self.halted = False
        self.halt_reason = ""
        self._safety_state = PortfolioSafetyState.NORMAL
        self._position_sequence = 0
        self._order_sequence = 0
        self._trade_sequence = 0
        self._closed_trade_by_position: dict[str, int] = {}
        self._liquidation_usage: dict[tuple[datetime, bool, str], float] = {}
        self.recovery_parent_account_id: str | None = None
        self.recovery_authorization_id: str | None = None
        self._last_snapshot_time = datetime(1970, 1, 1, tzinfo=UTC)

    @property
    def safety_state(self) -> PortfolioSafetyState:
        """Current immutable safety status; transitions are engine-owned."""
        return self._safety_state

    def snapshot(self, timestamp: datetime | None = None) -> PortfolioSnapshot:
        when = self._utc(timestamp or self._last_snapshot_time, "snapshot timestamp")
        marks = self._ledger_marks()
        account = self.ledger.reconcile(marks)
        equity = float(account["equity"])
        gross = self._gross_exposure()
        risk = self._aggregate_risk()
        maintenance = self._maintenance_requirement()
        utilization = maintenance / equity if equity > 0 else None
        maintenance_contributions = {
            pid: position.quantity * self.last_marks.get(
                state.instrument_id, position.entry_price,
            ) * self._maintenance_rate(state.instrument_id)
            for pid, (position, state) in self._position_items()
        }
        stop_risk_contributions = {
            pid: self._position_risk(position, state.stop_price)
            for pid, (position, state) in self._position_items()
        }
        contribution_total = sum(stop_risk_contributions.values())
        used = float(account["used_margin"])
        free = float(account["free_collateral"])
        reserved_margin = sum(
            order.remaining_quantity * order.decision.reference_price
            / self.config.leverage for order in self.pending.values()
        )
        positions = tuple(sorted((
            PositionSnapshot(
                pid, state.instrument_id, state.strategy_id, state.signal_id,
                position.side.value, position.quantity, position.entry_price,
                self.last_marks.get(state.instrument_id, position.entry_price),
                state.stop_price,
                position.quantity * self.last_marks.get(state.instrument_id, position.entry_price),
                self._position_risk(position, state.stop_price), state.leverage,
                maintenance_contributions.get(pid, 0.0),
                (stop_risk_contributions.get(pid, 0.0) / contribution_total
                 if contribution_total > 0 else 0.0),
            ) for pid, (position, state) in self._position_items()
        ), key=lambda row: (row.instrument_id, row.strategy_id, *_stable_signal_id(row.signal_id))))
        pending = tuple(sorted((
            PendingOrderSnapshot(
                order.order_id, order.decision.instrument_id, order.decision.strategy_id,
                order.decision.signal_id, self._side(order.decision.direction).value,
                order.remaining_quantity, order.decision.reference_price,
                order.reservation_usdt, self._utc(order.decision.available_at, "available_at"),
            ) for order in self.pending.values()
        ), key=lambda row: (row.instrument_id, row.strategy_id, *_stable_signal_id(row.signal_id))))
        return PortfolioSnapshot(
            timestamp=when, cash_usdt=float(self.ledger.cash), equity_usdt=equity,
            available_collateral_usdt=free, used_margin_usdt=used,
            reserved_margin_usdt=reserved_margin,
            reserved_collateral_usdt=float(self.ledger.reserved_collateral),
            gross_exposure_usdt=gross, aggregate_stop_risk_usdt=risk,
            maintenance_margin_usdt=maintenance,
            margin_utilization=utilization, safety_state=self.safety_state,
            initial_margin_utilization=(
                (used + reserved_margin) / equity if equity > 0 else None
            ),
            liquidation_required=self.safety_state in {
                PortfolioSafetyState.LIQUIDATION_REQUIRED,
                PortfolioSafetyState.LIQUIDATION_IN_PROGRESS,
                PortfolioSafetyState.INSOLVENT,
                PortfolioSafetyState.PERMANENTLY_HALTED,
            },
            leverage=(gross / equity if equity > 0 else None),
            drawdown_fraction=(1 - equity / self.peak_equity if self.peak_equity > 0 else 0.0),
            return_fraction=(equity / self.initial_equity - 1), positions=positions,
            pending_orders=pending, recent_rejections=tuple(self.rejections[-100:]),
            risk_config_sha256=self.config.canonical_sha256,
        )

    def run(
        self,
        bars: Sequence[MarketBar],
        decisions: Sequence[PortfolioDecision] = (),
        *,
        producer: DecisionProducer | None = None,
        market_gaps: Sequence[MarketDataGap] = (),
        unavailable_decision_ids: frozenset[str] = frozenset(),
    ) -> PortfolioSimulationResult:
        """Run synthetic or authorized input bars; no file access is performed.

        Each call is a single-use simulator/account. ``bars`` and decisions are
        normalized to stable order before any state changes, making iterable
        and CSV row order irrelevant. Producer callbacks see only completed
        bars and immutable snapshots.
        """
        if self.events or self.ledger.cash != self.ledger.initial_cash:
            raise RuntimeError("a portfolio simulator instance can run only once")
        ordered_bars = self._normalize_bars(bars)
        if not ordered_bars:
            raise ValueError("at least one market bar is required")
        all_decisions = list(decisions)
        known_ids: set[tuple[str, tuple[str, str]]] = set()
        invalid_decisions: list[PortfolioDecision] = []
        for decision in all_decisions:
            if not isinstance(decision, PortfolioDecision):
                raise ValueError("decisions must be PortfolioDecision records")
            if not self._valid_timestamp(decision.available_at):
                invalid_decisions.append(decision)
                continue
            identity = (str(getattr(decision, "instrument_id", "")),
                        _stable_signal_id(getattr(decision, "signal_id", "")))
            if identity in known_ids:
                raise ValueError("duplicate decision identity in input")
            known_ids.add(identity)
        bars_by_time: dict[datetime, list[MarketBar]] = {}
        for bar in ordered_bars:
            bars_by_time.setdefault(bar.candle.timestamp.astimezone(UTC), []).append(bar)
        bar_index: dict[str, list[Candle]] = {}
        for bar in ordered_bars:
            bar_index.setdefault(bar.instrument_id, []).append(bar.candle)
        decisions_waiting = [
            decision for decision in all_decisions
            if decision not in invalid_decisions
            and decision.decision_id not in unavailable_decision_ids
        ]
        for decision in all_decisions:
            if decision.decision_id in unavailable_decision_ids:
                self._reject(
                    decision, self._utc(decision.available_at, "available_at"),
                    "NO_EXECUTION_CANDLE",
                    "the exact next-candle open is absent at a recorded market-data discontinuity",
                )
        for decision in invalid_decisions:
            self._reject(decision, datetime(1970, 1, 1, tzinfo=UTC),
                         "INVALID_TIMESTAMP", "decision availability timestamp is invalid")
        last_candle_close: dict[str, datetime] = {}

        gaps_by_time: dict[datetime, list[MarketDataGap]] = {}
        available_bar_keys = {
            (bar.instrument_id, bar.candle.timestamp.astimezone(UTC))
            for bar in ordered_bars
        }
        for gap in market_gaps:
            if not isinstance(gap, MarketDataGap):
                raise ValueError("market_gaps must contain MarketDataGap records")
            previous = self._utc(gap.previous_timestamp, "gap previous timestamp")
            following = self._utc(gap.next_timestamp, "gap next timestamp")
            elapsed = following - previous
            if (gap.instrument_id not in bar_index
                    or (gap.instrument_id, previous) not in available_bar_keys
                    or (gap.instrument_id, following) not in available_bar_keys
                    or elapsed.total_seconds() % (self.config.candle_minutes * 60)
                    or elapsed <= timedelta(minutes=self.config.candle_minutes)
                    or gap.missing_intervals != int(
                        elapsed.total_seconds() // (self.config.candle_minutes * 60) - 1
                    )):
                raise ValueError("market gap does not match the observed candle timeline")
            gaps_by_time.setdefault(following, []).append(gap)
        for gap_list in gaps_by_time.values():
            gap_list.sort(key=lambda item: item.instrument_id)

        for timestamp in sorted(bars_by_time):
            current_bars = tuple(sorted(bars_by_time[timestamp], key=lambda item: item.instrument_id))
            bars_now = {bar.instrument_id: bar for bar in current_bars}
            self._last_snapshot_time = timestamp
            # Continuation is permitted only for a flat account, checked before
            # any observed post-gap open can affect account state.
            for gap in gaps_by_time.get(timestamp, ()):
                if (self.positions or self.pending or self.ledger.positions
                        or self.ledger.reserved_collateral != 0):
                    raise ValueError(
                        "gap-aware replay rejected: account has positions, orders, or reservations "
                        f"at {gap.next_timestamp.isoformat()}"
                    )
                self.events.append(PortfolioEvent(
                    timestamp, "MARKET_DATA_GAP", gap.instrument_id,
                    detail=(
                        f"policy=flat-account-continuation.v1;"
                        f"previous_observed={gap.previous_timestamp.isoformat()};"
                        f"next_observed={gap.next_timestamp.isoformat()};"
                        f"missing_intervals={gap.missing_intervals};"
                        "account_flat=true;synthetic_candles=0"
                    ),
                ))
            # At the opening, re-mark existing positions using only this
            # instrument's observed open and other instruments' last known mark.
            for bar in current_bars:
                self.last_marks[bar.instrument_id] = bar.candle.open

            funding_targets: dict[str, tuple[Position, datetime, str]] = {}
            partial_funding_targets: list[tuple[str, Position, str, int]] = []
            # 1. Opening gaps. Stop has priority, and stop gaps fill at the
            # observed open via the shared execution policy.
            for instrument in sorted(bars_now):
                position_id = self.instrument_position.get(instrument)
                if position_id is None:
                    continue
                position = self.positions[position_id]
                bar = bars_now[instrument].candle
                request = self._open_gap_exit(position, bar)
                if request is not None:
                    raw_price, reason = request
                    funding_targets[position_id] = (position, bar.timestamp, instrument)
                    self._close_position(position_id, bar, raw_price, reason)
                    self._cancel_instrument_order(instrument, bar.timestamp,
                                                  "position exited at candle open")

            self._update_safety(
                timestamp, bars_now, bar_index, funding_targets,
                partial_funding_targets, at_open=True,
            )

            # 2. Existing eligible pending orders execute before the new batch.
            for order in sorted(tuple(self.pending.values()), key=self._pending_priority):
                if order.order_id not in self.pending:
                    continue
                bar_item = bars_now.get(order.decision.instrument_id)
                if bar_item is not None:
                    self._fill_pending(order, bar_item, bar_index, funding_targets)
                    self._assert_portfolio_invariants(timestamp)
                    self._update_safety(
                        timestamp, bars_now, bar_index, funding_targets,
                        partial_funding_targets, at_open=True,
                    )

            # Select every decision available for this timestamp. Delayed
            # decisions wait for the next observed open of their own instrument.
            ready = [
                decision for decision in decisions_waiting
                if self._valid_timestamp(getattr(decision, "available_at", None))
                and self._utc(decision.available_at, "available_at") <= timestamp
                and str(getattr(decision, "instrument_id", "")) in bars_now
            ]
            for decision in ready:
                decisions_waiting.remove(decision)
            by_available: dict[datetime, list[PortfolioDecision]] = {}
            for decision in ready:
                by_available.setdefault(self._utc(decision.available_at, "available_at"), []).append(decision)
            for available in sorted(by_available):
                batch = sorted(by_available[available], key=_decision_priority)
                # All preliminary checks consume this same immutable snapshot.
                pre_snapshot = self.snapshot(timestamp)
                preflight: dict[int, tuple[float, str | None, str]] = {}
                for decision in batch:
                    bar_item = bars_now[str(getattr(decision, "instrument_id", ""))]
                    qty, reason, detail = self._candidate_quantity(
                        decision, bar_item, snapshot=pre_snapshot,
                    )
                    preflight[id(decision)] = (qty, reason, detail)
                    self.events.append(PortfolioEvent(
                        timestamp, "BATCH_CANDIDATE_ASSESSED",
                        str(getattr(decision, "instrument_id", "")),
                        getattr(decision, "signal_id", None), detail=(
                            f"preallocation_quantity={qty:.17g};eligible={reason is None};"
                            f"reason={reason or 'NONE'}"
                        ),
                    ))

                # Resource commitments update after every accepted decision.
                for decision in batch:
                    bar_item = bars_now[str(getattr(decision, "instrument_id", ""))]
                    _, pre_reason, pre_detail = preflight[id(decision)]
                    if pre_reason is not None:
                        self._reject(decision, timestamp, pre_reason, pre_detail)
                        continue
                    qty, reason, detail = self._candidate_quantity(decision, bar_item)
                    if reason is not None or qty < self.config.minimum_quantity:
                        self._reject(decision, timestamp, reason or "INSUFFICIENT_FREE_COLLATERAL", detail)
                        continue
                    try:
                        self._accept_new_order(decision, bar_item, qty, detail, bar_index, funding_targets)
                    except ValueError as exc:
                        self._reject(decision, timestamp, "INSUFFICIENT_FREE_COLLATERAL", str(exc))
                    self._assert_portfolio_invariants(timestamp)
                    self._update_safety(
                        timestamp, bars_now, bar_index, funding_targets,
                        partial_funding_targets, at_open=True,
                    )

            # 4. Intrabar exits use the canonical stop-first/gap-aware rules.
            for instrument in sorted(bars_now):
                position_id = self.instrument_position.get(instrument)
                if position_id is None:
                    continue
                position = self.positions[position_id]
                bar = bars_now[instrument].candle
                request = self.execution.position_exit_request(
                    position, bar,
                )
                if request is not None:
                    raw_price, reason = request
                    funding_targets[position_id] = (position, bar.timestamp, instrument)
                    self._close_position(position_id, bar, raw_price, reason)
                    self._cancel_instrument_order(instrument, bar.timestamp,
                                                  "position exited before pending remainder filled")

            # 5. Preserve Phase 1's frozen elapsed-time funding convention:
            # charge to this candle close even for positions exited within the
            # bar. Post-exit funding is an additive ledger operation; the exit
            # decision/fill remains at its observed open or OHLC stop/target.
            for instrument in sorted(bars_now):
                bar = bars_now[instrument].candle
                position_id = self.instrument_position.get(instrument)
                if position_id is not None:
                    position = self.positions[position_id]
                    self._accrue_open_funding(position_id, position, bar)
                for closed_id, (closed_position, opened_time, closed_instrument) in tuple(funding_targets.items()):
                    if closed_id in self.positions:
                        continue
                    if closed_instrument != instrument:
                        continue
                    accrual_position = deepcopy(closed_position)
                    delta = self.execution.accrue_funding(accrual_position, bar)
                    with self._engine_transaction():
                        self.ledger.apply_funding_after_close(
                            closed_id, -delta, bar.timestamp + timedelta(minutes=self.config.candle_minutes),
                            f"funding:{closed_id}:{timestamp.isoformat()}",
                        )
                    closed_position.funding_paid = accrual_position.funding_paid
                    closed_position.last_funding_timestamp = accrual_position.last_funding_timestamp
                    trade_idx = self._closed_trade_by_position.get(closed_id)
                    if trade_idx is not None:
                        prior_trade = self.trades[trade_idx]
                        self.trades[trade_idx] = replace(
                            prior_trade, funding_paid=closed_position.funding_paid,
                            net_pnl=prior_trade.net_pnl - delta,
                        )
            for position_id, exited_part, instrument, trade_idx in partial_funding_targets:
                bar = bars_now.get(instrument)
                if bar is None:
                    continue
                accrual_position = deepcopy(exited_part)
                delta = self.execution.accrue_funding(accrual_position, bar.candle)
                event_id = (
                    f"funding-liquidation:{position_id}:"
                    f"{bar.candle.timestamp.isoformat()}:{trade_idx}"
                )
                with self._engine_transaction():
                    if position_id in self.ledger.positions:
                        self.ledger.apply_funding(
                            position_id, -delta,
                            bar.candle.timestamp + timedelta(minutes=self.config.candle_minutes),
                            event_id,
                        )
                    else:
                        self.ledger.apply_funding_after_close(
                            position_id, -delta,
                            bar.candle.timestamp + timedelta(minutes=self.config.candle_minutes),
                            event_id,
                        )
                prior_trade = self.trades[trade_idx]
                self.trades[trade_idx] = replace(
                    prior_trade, funding_paid=accrual_position.funding_paid,
                    net_pnl=prior_trade.net_pnl - delta,
                )

            # 6. Close marks and portfolio safety observations.
            for bar in current_bars:
                self.last_marks[bar.instrument_id] = bar.candle.close
                last_candle_close[bar.instrument_id] = bar.candle.timestamp
            marks = self._ledger_marks()
            account = self.ledger.reconcile(marks)
            self._assert_portfolio_invariants(timestamp)
            equity = float(account["equity"])
            self.peak_equity = max(self.peak_equity, equity)
            self.kill_switch.observe(timestamp, equity)
            self._update_safety(
                timestamp, bars_now, bar_index, funding_targets,
                partial_funding_targets, at_open=False,
            )
            self._last_snapshot_time = timestamp + timedelta(minutes=self.config.candle_minutes)
            end_snapshot = self.snapshot(self._last_snapshot_time)
            self.snapshots.append(end_snapshot)

            # Producer gets only closed bars at this timestamp and the same
            # immutable snapshot; its output becomes eligible no earlier than
            # each just-closed candle's next open.
            if producer is not None:
                produced = producer.propose(end_snapshot, current_bars)
                for decision in produced:
                    self._validate_producer_timing(decision, current_bars)
                    identity = (str(getattr(decision, "instrument_id", "")),
                                _stable_signal_id(getattr(decision, "signal_id", "")))
                    if identity in known_ids:
                        raise ValueError("decision producer returned a duplicate signal identity")
                    known_ids.add(identity)
                    decisions_waiting.append(decision)

        # A decision/order without a later eligible bar is retained as a
        # rejected/expired record and never silently dropped.
        for decision in sorted(decisions_waiting, key=lambda item: (
                self._utc(item.available_at, "available_at"), *_decision_priority(item))):
            self._reject(decision, self._utc(decision.available_at, "available_at"),
                         "NO_EXECUTION_CANDLE", "no eligible observed candle after decision availability")
        for order in tuple(self.pending.values()):
            self._cancel_order(order, self._last_snapshot_time, "END_OF_DATA")

        final_time = max(last_candle_close.values())
        final_snapshot = self.snapshot(final_time)
        digest = self._result_digest(final_snapshot)
        return PortfolioSimulationResult(
            self.ledger, tuple(self.trades), tuple(self.events), tuple(self.rejections),
            tuple(self.snapshots), final_snapshot, digest,
        )

    def _normalize_bars(self, bars: Sequence[MarketBar]) -> tuple[MarketBar, ...]:
        normalized: list[MarketBar] = []
        for item in bars:
            if not isinstance(item, MarketBar):
                raise ValueError("bars must be MarketBar records")
            instrument = item.instrument_id
            if not isinstance(instrument, str) or not instrument or instrument.strip() != instrument:
                raise ValueError("instrument identifier must be nonempty and canonical")
            candle = item.candle
            self._utc(candle.timestamp, "candle timestamp")
            for name in ("open", "high", "low", "close"):
                value = getattr(candle, name)
                if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"{name} must be finite and positive")
            if candle.volume is None or not math.isfinite(candle.volume) or candle.volume < 0:
                raise ValueError("volume must be finite and nonnegative")
            normalized.append(MarketBar(instrument, replace(candle, timestamp=candle.timestamp.astimezone(UTC))))
        normalized.sort(key=lambda item: (item.candle.timestamp, item.instrument_id))
        seen: set[tuple[datetime, str]] = set()
        prior_by_instrument: dict[str, datetime] = {}
        for item in normalized:
            key = (item.candle.timestamp, item.instrument_id)
            if key in seen:
                raise ValueError("duplicate candle timestamp for instrument")
            seen.add(key)
            prior = prior_by_instrument.get(item.instrument_id)
            if prior is not None and item.candle.timestamp <= prior:
                raise ValueError("instrument candles must be strictly chronological")
            prior_by_instrument[item.instrument_id] = item.candle.timestamp
        return tuple(normalized)

    @staticmethod
    def _utc(value: datetime, label: str) -> datetime:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{label} must be timezone aware")
        return value.astimezone(UTC)

    @staticmethod
    def _valid_timestamp(value: object) -> bool:
        return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None

    @staticmethod
    def _side(value: Side | str) -> Side:
        if isinstance(value, Side):
            return value
        if value == "long":
            return Side.LONG
        if value == "short":
            return Side.SHORT
        raise ValueError("direction must be long or short")

    @staticmethod
    def _open_gap_exit(position: Position, candle: Candle) -> tuple[float, str] | None:
        if position.side is Side.LONG:
            if candle.open <= position.stop_price:
                return candle.open, "stop_loss"
            if position.take_profit is not None and candle.open >= position.take_profit:
                return position.take_profit, "take_profit"
        else:
            if candle.open >= position.stop_price:
                return candle.open, "stop_loss"
            if position.take_profit is not None and candle.open <= position.take_profit:
                return position.take_profit, "take_profit"
        return None

    def _position_items(self):
        for pid in sorted(self.positions):
            yield pid, (self.positions[pid], self.position_state[pid])

    @contextmanager
    def _engine_transaction(self):
        """Keep allocator state and the shared ledger atomic as one event."""
        snapshot = {
            "positions": deepcopy(self.positions),
            "position_state": deepcopy(self.position_state),
            "instrument_position": dict(self.instrument_position),
            "pending": deepcopy(self.pending),
            "instrument_pending": dict(self.instrument_pending),
            "last_marks": dict(self.last_marks),
            "events_len": len(self.events),
            "trades_len": len(self.trades),
            "closed_trade_by_position": dict(self._closed_trade_by_position),
            "trade_sequence": self._trade_sequence,
            "liquidation_usage": dict(self._liquidation_usage),
        }
        try:
            with self.ledger.transaction():
                yield
        except Exception:
            self.positions = snapshot["positions"]
            self.position_state = snapshot["position_state"]
            self.instrument_position = snapshot["instrument_position"]
            self.pending = snapshot["pending"]
            self.instrument_pending = snapshot["instrument_pending"]
            self.last_marks = snapshot["last_marks"]
            del self.events[snapshot["events_len"]:]
            del self.trades[snapshot["trades_len"]:]
            self._closed_trade_by_position = snapshot["closed_trade_by_position"]
            self._trade_sequence = snapshot["trade_sequence"]
            self._liquidation_usage = snapshot["liquidation_usage"]
            raise

    def _ledger_marks(self) -> dict[str, float]:
        return {pid: self.last_marks.get(state.instrument_id, self.positions[pid].entry_price)
                for pid, state in self.position_state.items() if pid in self.ledger.positions}

    def _position_risk(self, position: Position, stop_price: float) -> float:
        return position.quantity * (
            abs(position.entry_price - stop_price)
            + position.entry_price * self.config.estimated_round_trip_cost_pct
        )

    def _aggregate_risk(self) -> float:
        value = sum(self._position_risk(position, self.position_state[pid].stop_price)
                    for pid, position in self.positions.items())
        value += sum(order.remaining_quantity * (
            abs(self.execution.slipped_price(order.decision.reference_price,
                                             self._side(order.decision.direction))
                - order.decision.stop_price)
            + order.decision.reference_price * self.config.estimated_round_trip_cost_pct
        ) for order in self.pending.values())
        return value

    def _gross_exposure(self) -> float:
        value = sum(position.quantity * self.last_marks.get(
            self.position_state[pid].instrument_id, position.entry_price)
                    for pid, position in self.positions.items())
        value += sum(order.remaining_quantity * order.decision.reference_price
                     for order in self.pending.values())
        return value

    def _candidate_quantity(
        self, decision: PortfolioDecision, bar_item: MarketBar,
        *, snapshot: PortfolioSnapshot | None = None,
    ) -> tuple[float, str | None, str]:
        reason = self._validate_decision(decision, bar_item.candle.timestamp)
        if reason:
            return 0.0, reason, "decision validation failed"
        instrument = decision.instrument_id
        if instrument in self.instrument_position or instrument in self.instrument_pending:
            return 0.0, "INSTRUMENT_ALREADY_OCCUPIED", "position or pending order exists for instrument"
        active_instruments = set(self.instrument_position) | set(self.instrument_pending)
        if len(active_instruments) >= self.config.max_simultaneous_positions:
            return 0.0, "MAX_POSITIONS_REACHED", "simultaneous position limit reached"

        base = snapshot or self.snapshot(bar_item.candle.timestamp)
        equity = base.equity_usdt
        if not math.isfinite(equity) or equity <= 0:
            return 0.0, "INSOLVENT_ACCOUNT", "account equity is nonpositive"
        if self.safety_state not in {
            PortfolioSafetyState.NORMAL, PortfolioSafetyState.MARGIN_WARNING,
        }:
            return 0.0, "PORTFOLIO_SAFETY_STATE_BLOCKED", self.safety_state.value
        if decision.risk_budget_usdt > self.config.max_entry_risk_usdt:
            return 0.0, "ENTRY_RISK_LIMIT_EXCEEDED", "requested risk budget exceeds configured per-entry maximum"
        # Keep the existing PositionSizer's hard five-percent single-entry cap.
        risk_budget = min(decision.risk_budget_usdt, equity * 0.05)
        if risk_budget < self.config.minimum_quantity:
            return 0.0, "RISK_BUDGET_TOO_SMALL", "risk budget cannot support minimum quantity"

        side = self._side(decision.direction)
        entry_fill_price = self.execution.slipped_price(bar_item.candle.open, side)
        wrong_stop = ((side is Side.LONG and decision.stop_price >= entry_fill_price)
                      or (side is Side.SHORT and decision.stop_price <= entry_fill_price))
        if wrong_stop:
            return 0.0, "INVALID_STOP_AFTER_GAP", "slipped opening price crossed the proposed stop"
        try:
            sizer = PositionSizer(RiskConfig(
                risk_per_trade_pct=risk_budget / equity,
                max_position_notional_pct=1_000_000.0,
                max_margin_fraction=1.0,
                leverage=self.config.leverage,
                estimated_round_trip_cost_pct=self.config.estimated_round_trip_cost_pct,
                min_quantity=self.config.minimum_quantity,
            ))
            sizing = sizer.size(
                equity=equity, entry_price=entry_fill_price,
                stop_price=decision.stop_price, side=side,
            )
            initial = sizing.quantity
        except ValueError as exc:
            return 0.0, "RISK_LIMIT_EXCEEDED", str(exc)
        if initial < self.config.minimum_quantity:
            return 0.0, "RISK_BUDGET_TOO_SMALL", "sizing result is below minimum quantity"

        used = base.used_margin_usdt + base.reserved_margin_usdt
        free_headroom = base.available_collateral_usdt - self.config.minimum_free_collateral_usdt
        remaining_risk = self.config.max_aggregate_stop_risk_usdt - base.aggregate_stop_risk_usdt
        instrument_exposure = sum(
            row.notional_usdt for row in base.positions if row.instrument_id == instrument
        ) + sum(
            row.remaining_quantity * row.reference_price for row in base.pending_orders
            if row.instrument_id == instrument
        )
        caps: list[tuple[str, float]] = [
            ("AGGREGATE_RISK_LIMIT_EXCEEDED", remaining_risk / sizing.risk_per_unit),
            ("MAX_INSTRUMENT_NOTIONAL_EXCEEDED",
             (self.config.max_instrument_notional_usdt - instrument_exposure) / entry_fill_price),
            ("MAX_GROSS_EXPOSURE_EXCEEDED",
             (self.config.max_gross_exposure_usdt - base.gross_exposure_usdt) / entry_fill_price),
            ("MAX_LEVERAGE_EXCEEDED",
             (equity * self.config.max_leverage - base.gross_exposure_usdt) / entry_fill_price),
            ("MAX_USED_MARGIN_FRACTION_EXCEEDED",
             (equity * self.config.max_used_margin_fraction - used)
             * self.config.leverage / entry_fill_price),
            ("INSUFFICIENT_FREE_COLLATERAL",
             free_headroom / (entry_fill_price / self.config.leverage
                              + entry_fill_price * self.config.fee_rate)),
        ]
        capped = initial
        binding_reason: str | None = None
        for reason_name, cap in caps:
            cap = max(0.0, cap)
            if cap < capped:
                capped = cap
                binding_reason = reason_name
        if capped < self.config.minimum_quantity:
            return 0.0, binding_reason or "INSUFFICIENT_FREE_COLLATERAL", "account limits leave no admissible quantity"
        planned_risk = capped * sizing.risk_per_unit
        if planned_risk > decision.risk_budget_usdt + 1e-8:
            capped = decision.risk_budget_usdt / max(planned_risk / capped, 1e-30)
            planned_risk = capped * sizing.risk_per_unit
        return capped, None, f"planned_quantity={capped:.17g};risk_usdt={planned_risk:.17g};binding={binding_reason or 'requested_risk'}"

    def _validate_decision(self, decision: PortfolioDecision, timestamp: datetime) -> str | None:
        if not isinstance(decision, PortfolioDecision):
            return "INVALID_DECISION"
        for name, value in (("strategy_id", decision.strategy_id),
                            ("instrument_id", decision.instrument_id)):
            if not isinstance(value, str) or not value or value.strip() != value:
                return "INVALID_DECISION"
        if isinstance(decision.signal_id, bool) or not isinstance(decision.signal_id, (int, str)):
            return "INVALID_DECISION"
        if isinstance(decision.signal_id, str) and (not decision.signal_id or decision.signal_id.strip() != decision.signal_id):
            return "INVALID_DECISION"
        if not self._valid_timestamp(decision.available_at):
            return "INVALID_TIMESTAMP"
        if self._utc(decision.available_at, "available_at") > timestamp.astimezone(UTC):
            return "DECISION_NOT_YET_AVAILABLE"
        if isinstance(decision.confidence, bool) or not isinstance(decision.confidence, (int, float)) or not math.isfinite(decision.confidence) or not 0 <= decision.confidence <= 1:
            return "INVALID_CONFIDENCE"
        if isinstance(decision.risk_budget_usdt, bool) or not isinstance(decision.risk_budget_usdt, (int, float)) or not math.isfinite(decision.risk_budget_usdt) or decision.risk_budget_usdt <= 0:
            return "INVALID_RISK_BUDGET"
        try:
            side = self._side(decision.direction)
        except ValueError:
            return "INVALID_DIRECTION"
        if not self._positive_finite(decision.reference_price) or not self._positive_finite(decision.stop_price):
            return "INVALID_PRICE"
        if decision.take_profit is not None and not self._positive_finite(decision.take_profit):
            return "INVALID_PRICE"
        if side is Side.LONG and decision.stop_price >= decision.reference_price:
            return "INVALID_STOP"
        if side is Side.SHORT and decision.stop_price <= decision.reference_price:
            return "INVALID_STOP"
        if decision.take_profit is not None:
            if side is Side.LONG and decision.take_profit <= decision.reference_price:
                return "INVALID_TARGET"
            if side is Side.SHORT and decision.take_profit >= decision.reference_price:
                return "INVALID_TARGET"
        provenance = decision.provenance
        if (not isinstance(provenance, DecisionProvenance)
                or not isinstance(provenance.origin, str) or not provenance.origin.strip()
                or not isinstance(provenance.schema_version, str) or not provenance.schema_version.strip()
                or not _is_sha256(provenance.artifact_sha256)):
            return "INVALID_PROVENANCE"
        return None

    @staticmethod
    def _positive_finite(value: object) -> bool:
        return (not isinstance(value, bool) and isinstance(value, (int, float))
                and math.isfinite(value) and value > 0)

    def _pending_priority(self, order: _PendingOrder):
        return (order.decision.available_at, order.order_sequence,
                order.decision.instrument_id, *_stable_signal_id(order.decision.signal_id))

    def _reservation_for(self, quantity: float, price: float) -> float:
        return quantity * price / self.config.leverage + quantity * price * self.config.fee_rate

    def _accept_new_order(self, decision, bar_item, quantity, detail, bar_index, funding_targets):
        self._order_sequence += 1
        self._trade_sequence += 1
        self._position_sequence += 1
        order_id = f"order-{self._order_sequence:08d}"
        position_id = f"position-{self._position_sequence:08d}"
        trade_id = self._trade_sequence
        price = self.execution.slipped_price(
            bar_item.candle.open, self._side(decision.direction),
        )
        reservation = self._reservation_for(quantity, price)
        order = _PendingOrder(order_id, decision, position_id, trade_id,
                              self._order_sequence, quantity, reservation,
                              min(decision.risk_budget_usdt, self.config.max_entry_risk_usdt))
        marks = self._ledger_marks()
        with self._engine_transaction():
            self.ledger.reserve(order_id, reservation, marks=marks)
            self.pending[order_id] = order
            self.instrument_pending[decision.instrument_id] = order_id
            self.events.append(PortfolioEvent(
                bar_item.candle.timestamp, "ENTRY_RESERVED", decision.instrument_id,
                decision.signal_id, order_id, detail,
            ))
            self._fill_pending(order, bar_item, bar_index, funding_targets)

    def _fill_pending(self, order, bar_item, bar_index, funding_targets):
        instrument = order.decision.instrument_id
        bar = bar_item.candle
        candles = bar_index[instrument]
        index = next(i for i, candle in enumerate(candles) if candle.timestamp == bar.timestamp)
        previous_volume, stale = valid_prior_volume(candles, index, self.config.candle_minutes)
        available = self.execution.participation_quantity(previous_volume)
        if available <= 0:
            self.events.append(PortfolioEvent(
                bar.timestamp, "ORDER_WAITING_FOR_LIQUIDITY", instrument,
                order.decision.signal_id, order.order_id,
                "stale prior-bar volume" if stale else "no valid prior-bar volume",
            ))
            return
        side = self._side(order.decision.direction)
        slipped_open = self.execution.slipped_price(bar.open, side)
        wrong_stop = ((side is Side.LONG and order.decision.stop_price >= slipped_open)
                      or (side is Side.SHORT and order.decision.stop_price <= slipped_open))
        if wrong_stop:
            self._cancel_order(order, bar.timestamp, "INVALID_STOP_AFTER_GAP")
            return
        quantity = min(order.remaining_quantity, available)
        if quantity < self.config.minimum_quantity:
            self.events.append(PortfolioEvent(bar.timestamp, "ORDER_WAITING_FOR_LIQUIDITY",
                                              instrument, order.decision.signal_id,
                                              order.order_id, "fill below minimum quantity"))
            return
        fill = self.execution.fill(bar.open, side, quantity)
        marks = self._ledger_marks()
        marks.setdefault(order.position_id, fill.price)
        remaining = max(0.0, order.remaining_quantity - quantity)
        new_reservation = self._reservation_for(remaining, fill.price) if remaining >= self.config.minimum_quantity else 0.0
        with self._engine_transaction():
            self.ledger.release_reservation(order.order_id)
            self.ledger.apply_entry_fill(
                position_id=order.position_id, instrument_id=instrument, side=side,
                fill=fill, leverage=self.config.leverage, when=bar.timestamp,
                event_id=f"entry:{order.order_id}:{bar.timestamp.isoformat()}:{quantity:.17g}",
                order_id=order.order_id,
                source_signal_id=order.decision.signal_id,
            )
            position = self.positions.get(order.position_id)
            if position is None:
                position = Position(
                    side, quantity, fill.price, order.decision.stop_price,
                    order.decision.take_profit, bar.timestamp,
                    order.decision.strategy_id, fill.fee,
                    trade_id=order.trade_id, signal_id=order.decision.signal_id,
                    order_id=order.order_sequence,
                )
                self.positions[order.position_id] = position
                self.position_state[order.position_id] = _PositionState(
                    instrument, order.decision.strategy_id, order.decision.signal_id,
                    order.decision.stop_price, bar.timestamp, self.config.leverage,
                    order.decision.provenance,
                )
                self.instrument_position[instrument] = order.position_id
            else:
                total = position.quantity + quantity
                position.entry_price = (position.entry_price * position.quantity + fill.price * quantity) / total
                position.quantity = total
                position.entry_fee += fill.fee
            self.last_marks[instrument] = bar.open
            order.remaining_quantity = remaining
            order.reservation_usdt = new_reservation
            if new_reservation > 0:
                self.ledger.reserve(order.order_id, new_reservation, marks=marks)
                self.pending[order.order_id] = order
                self.instrument_pending[instrument] = order.order_id
            else:
                self.ledger.release_reservation(order.order_id)
                self.pending.pop(order.order_id, None)
                self.instrument_pending.pop(instrument, None)
            self.events.append(PortfolioEvent(
                bar.timestamp, "ENTRY_FILL", instrument, order.decision.signal_id,
                order.order_id, f"quantity={quantity:.17g};price={fill.price:.17g};"
                f"fee={fill.fee:.17g};slippage={fill.slippage:.17g};"
                f"remaining={remaining:.17g};prior_volume={previous_volume}",
            ))
            if remaining == 0:
                self.events.append(PortfolioEvent(
                    bar.timestamp, "ORDER_FILLED", instrument, order.decision.signal_id,
                    order.order_id, "requested quantity fully filled",
                ))

    def _close_position(self, position_id, candle, raw_price, reason):
        position = self.positions[position_id]
        state = self.position_state[position_id]
        trade = self.execution.close_position(position, candle.timestamp, raw_price, reason)
        exit_side = Side.SHORT if position.side is Side.LONG else Side.LONG
        fill = self.execution.fill(raw_price, exit_side, position.quantity)
        with self._engine_transaction():
            self.ledger.apply_exit_fill(
                position_id, fill, candle.timestamp,
                f"exit:{position_id}:{candle.timestamp.isoformat()}:{reason}",
                order_id=f"order-{position.order_id:08d}",
                trade_id=f"trade-{position.trade_id:08d}",
                source_signal_id=state.signal_id,
            )
            self.trades.append(trade)
            self.events.append(PortfolioEvent(
                candle.timestamp, "POSITION_CLOSED", state.instrument_id,
                state.signal_id, f"order-{position.order_id:08d}",
                f"reason={reason};raw_price={raw_price:.17g};fill_price={fill.price:.17g};net_pnl={trade.net_pnl:.17g}",
            ))
            self.positions.pop(position_id, None)
            self.position_state.pop(position_id, None)
            self.instrument_position.pop(state.instrument_id, None)
            self._closed_trade_by_position[position_id] = len(self.trades) - 1

    def _accrue_open_funding(self, position_id, position, candle):
        with self._engine_transaction():
            delta = self.execution.accrue_funding(position, candle)
            self.ledger.apply_funding(
                position_id, -delta,
                candle.timestamp + timedelta(minutes=self.config.candle_minutes),
                f"funding:{position_id}:{candle.timestamp.isoformat()}",
            )

    def _cancel_instrument_order(self, instrument, timestamp, reason):
        order_id = self.instrument_pending.get(instrument)
        if order_id is not None:
            self._cancel_order(self.pending[order_id], timestamp, reason)

    def _cancel_order(self, order, timestamp, reason):
        with self._engine_transaction():
            self.ledger.release_reservation(order.order_id)
            self.pending.pop(order.order_id, None)
            self.instrument_pending.pop(order.decision.instrument_id, None)
            self.events.append(PortfolioEvent(
                timestamp, "ORDER_CANCELLED", order.decision.instrument_id,
                order.decision.signal_id, order.order_id,
                f"reason={reason};remaining={order.remaining_quantity:.17g}",
            ))

    def _reject(self, decision, timestamp, reason, detail):
        rejection = PortfolioRejection(
            timestamp, str(getattr(decision, "decision_id", "INVALID")),
            str(getattr(decision, "instrument_id", "")),
            str(getattr(decision, "strategy_id", "")),
            getattr(decision, "signal_id", ""), reason, detail,
        )
        self.rejections.append(rejection)
        self.events.append(PortfolioEvent(
            timestamp, "DECISION_REJECTED", rejection.instrument_id,
            rejection.signal_id, detail=f"reason={reason};{detail}",
        ))

    def _maintenance_rate(self, instrument: str) -> float:
        return dict(self.config.instrument_maintenance_margin_rates).get(
            instrument, self.config.maintenance_margin_rate,
        )

    def _maintenance_requirement(self) -> float:
        return sum(
            position.quantity * self.last_marks.get(
                self.position_state[pid].instrument_id, position.entry_price,
            ) * self._maintenance_rate(self.position_state[pid].instrument_id)
            for pid, position in self.positions.items()
        )

    def _transition_safety(self, state: PortfolioSafetyState,
                           timestamp: datetime, detail: str) -> None:
        if self.safety_state is state:
            return
        prior = self.safety_state
        self._safety_state = state
        self.halted = state in {
            PortfolioSafetyState.INSOLVENT,
            PortfolioSafetyState.PERMANENTLY_HALTED,
        }
        self.halt_reason = detail if self.halted else ""
        self.events.append(PortfolioEvent(
            timestamp, "SAFETY_STATE_TRANSITION",
            detail=f"from={prior.value};to={state.value};{detail}",
        ))

    def _cancel_all_pending(self, timestamp: datetime, reason: str) -> None:
        for order in sorted(tuple(self.pending.values()), key=self._pending_priority):
            self._cancel_order(order, timestamp, reason)

    def _update_safety(self, timestamp, bars_now, bar_index, funding_targets,
                       partial_funding_targets, *, at_open):
        """Revalue account safety and deterministically reduce breached exposure."""
        marks = self._ledger_marks()
        account = self.ledger.reconcile(marks)
        equity = float(account["equity"])
        free = float(account["free_collateral"])
        maintenance = self._maintenance_requirement()
        prior_state = self.safety_state
        insolvent = equity <= 0
        initial_margin_utilization = (
            (float(account["used_margin"]) + self.snapshot(timestamp).reserved_margin_usdt)
            / equity if equity > 0 else math.inf
        )
        initial_margin_breach = (
            equity > 0
            and initial_margin_utilization > self.config.max_used_margin_fraction
        )
        maintenance_breach = bool(self.positions) and equity <= maintenance
        collateral_breach = (
            bool(self.positions)
            and free < self.config.minimum_free_collateral_usdt
        )
        requires_liquidation = (
            insolvent or initial_margin_breach or maintenance_breach or collateral_breach
        )

        if prior_state is PortfolioSafetyState.PERMANENTLY_HALTED:
            return
        liquidation_states = {
            PortfolioSafetyState.LIQUIDATION_REQUIRED,
            PortfolioSafetyState.LIQUIDATION_IN_PROGRESS,
            PortfolioSafetyState.INSOLVENT,
        }
        if requires_liquidation or prior_state in liquidation_states:
            target = (PortfolioSafetyState.INSOLVENT if insolvent
                      else PortfolioSafetyState.LIQUIDATION_REQUIRED)
            reason = ("equity is nonpositive" if insolvent else
                      "initial margin utilization breached" if initial_margin_breach else
                      "maintenance margin or collateral requirement breached")
            self._transition_safety(target, timestamp, reason)
            self._cancel_all_pending(timestamp, "portfolio liquidation required")
            if self.positions:
                self._transition_safety(
                    PortfolioSafetyState.LIQUIDATION_IN_PROGRESS, timestamp,
                    "forced liquidation started",
                )
                self._liquidate(timestamp, bars_now, bar_index, funding_targets,
                                partial_funding_targets,
                                at_open=at_open, insolvent=insolvent)
                marks = self._ledger_marks()
                account = self.ledger.reconcile(marks)
                equity = float(account["equity"])
                maintenance = self._maintenance_requirement()
                free = float(account["free_collateral"])
                still_insolvent = equity <= 0
                post_initial_utilization = (
                    (float(account["used_margin"])
                     + self.snapshot(timestamp).reserved_margin_usdt) / equity
                    if equity > 0 else math.inf
                )
                still_unsafe = (
                    still_insolvent
                    or (equity > 0
                        and post_initial_utilization > self.config.max_used_margin_fraction)
                    or (bool(self.positions) and equity <= maintenance)
                    or (bool(self.positions)
                        and free < self.config.minimum_free_collateral_usdt)
                )
                if not still_unsafe:
                    self._transition_safety(
                        PortfolioSafetyState.LIQUIDATED_SOLVENT, timestamp,
                        "liquidation restored maintenance and collateral headroom",
                    )
                elif not self.positions and still_insolvent:
                    self._transition_safety(
                        PortfolioSafetyState.PERMANENTLY_HALTED, timestamp,
                        "insolvent account has no remaining positions to liquidate",
                    )
                else:
                    self._transition_safety(
                        PortfolioSafetyState.INSOLVENT if still_insolvent
                        else PortfolioSafetyState.LIQUIDATION_REQUIRED,
                        timestamp, "liquidation did not restore account safety",
                    )
            elif insolvent:
                self._transition_safety(
                    PortfolioSafetyState.PERMANENTLY_HALTED, timestamp,
                    "insolvent account has no positions and cannot self-recover",
                )
            else:
                self._transition_safety(
                    PortfolioSafetyState.LIQUIDATED_SOLVENT, timestamp,
                    "account is solvent after liquidation",
                )
            return

        if prior_state is PortfolioSafetyState.LIQUIDATED_SOLVENT:
            # A liquidation is a one-way trading halt for this run. Recovery
            # requires a separately authorized account to preserve history.
            return
        utilization = max(maintenance / equity, initial_margin_utilization) if equity > 0 else math.inf
        if utilization >= self.config.margin_warning_utilization:
            self._transition_safety(
                PortfolioSafetyState.MARGIN_WARNING, timestamp,
                f"maintenance utilization={utilization:.17g}",
            )
        else:
            self._transition_safety(
                PortfolioSafetyState.NORMAL, timestamp,
                f"maintenance utilization={utilization:.17g}",
            )

    def _liquidation_priority(self):
        return sorted(
            self.positions,
            key=lambda pid: (
                -self.positions[pid].quantity
                * self.last_marks.get(self.position_state[pid].instrument_id,
                                      self.positions[pid].entry_price)
                * self._maintenance_rate(self.position_state[pid].instrument_id),
                self.position_state[pid].instrument_id,
                pid,
            ),
        )

    def _liquidate(self, timestamp, bars_now, bar_index, funding_targets,
                   partial_funding_targets, *, at_open: bool,
                   insolvent: bool) -> None:
        for position_id in self._liquidation_priority():
            if position_id not in self.positions:
                continue
            state = self.position_state[position_id]
            bar_item = bars_now.get(state.instrument_id)
            if bar_item is None:
                self.events.append(PortfolioEvent(
                    timestamp, "LIQUIDATION_WAITING_FOR_MARKET",
                    state.instrument_id, state.signal_id,
                    detail="no current candle for position",
                ))
                continue
            bar = bar_item.candle
            if at_open:
                candles = bar_index[state.instrument_id]
                index = next(i for i, candle in enumerate(candles)
                             if candle.timestamp == bar.timestamp)
                prior_volume, stale = valid_prior_volume(
                    candles, index, self.config.candle_minutes,
                )
                available = self.execution.participation_quantity(prior_volume)
                raw_price = bar.open
                volume_detail = f"prior_volume={prior_volume};stale={stale}"
            else:
                available = self.execution.participation_quantity(bar.volume or 0.0)
                raw_price = bar.close
                volume_detail = f"closed_bar_volume={bar.volume or 0.0}"
            used_liquidity = self._liquidation_usage.get(
                (timestamp, at_open, state.instrument_id), 0.0,
            )
            available = max(0.0, available - used_liquidity)
            position = self.positions[position_id]
            quantity = min(position.quantity, available)
            if quantity < self.config.minimum_quantity:
                self.events.append(PortfolioEvent(
                    timestamp, "LIQUIDATION_WAITING_FOR_LIQUIDITY",
                    state.instrument_id, state.signal_id,
                    detail=f"{volume_detail};required={position.quantity:.17g}",
                ))
                continue
            if not insolvent:
                quantity = self._minimum_safe_liquidation_quantity(
                    position_id, raw_price, quantity,
                )
            if quantity < self.config.minimum_quantity:
                quantity = min(position.quantity, available)
            self._liquidate_position(
                position_id, bar, raw_price, quantity,
                funding_targets=funding_targets if at_open else None,
                partial_funding_targets=partial_funding_targets,
                detail=volume_detail, at_open=at_open,
            )
            self._assert_portfolio_invariants(timestamp)
            account = self.ledger.reconcile(self._ledger_marks())
            equity = float(account["equity"])
            initial_utilization = (
                (float(account["used_margin"]) + float(account["reservations"]))
                / equity if equity > 0 else math.inf
            )
            if (equity > self._maintenance_requirement()
                    and float(account["free_collateral"])
                    >= self.config.minimum_free_collateral_usdt
                    and initial_utilization <= self.config.max_used_margin_fraction):
                break

    def _minimum_safe_liquidation_quantity(self, position_id, raw_price, maximum):
        position = self.positions[position_id]
        state = self.position_state[position_id]
        marks = self._ledger_marks()
        account = self.ledger.reconcile(marks)
        equity = float(account["equity"])
        mark = marks[position_id]
        rate = self._maintenance_rate(state.instrument_id)

        def safe(quantity):
            exit_side = Side.SHORT if position.side is Side.LONG else Side.LONG
            fill = self.execution.fill(raw_price, exit_side, quantity)
            unrealized = position.side.sign * quantity * (mark - position.entry_price)
            realized = position.side.sign * quantity * (fill.price - position.entry_price)
            projected_equity = equity - unrealized + realized - fill.fee
            projected_requirement = self._maintenance_requirement() - quantity * mark * rate
            projected_free = projected_equity - (
                float(account["used_margin"]) - quantity * mark / self.config.leverage
            ) - float(account["reservations"])
            projected_initial_utilization = (
                (float(account["used_margin"]) - quantity * mark / self.config.leverage)
                / projected_equity if projected_equity > 0 else math.inf
            )
            return (projected_equity > 0
                    and projected_equity > projected_requirement
                    and projected_initial_utilization
                    <= self.config.max_used_margin_fraction
                    and projected_free >= self.config.minimum_free_collateral_usdt)

        high = min(position.quantity, maximum)
        if safe(self.config.minimum_quantity):
            return self.config.minimum_quantity
        if safe(high):
            low = 0.0
            for _ in range(52):
                mid = (low + high) / 2
                if safe(mid):
                    high = mid
                else:
                    low = mid
            return high
        return maximum

    def _liquidate_position(self, position_id, candle, raw_price, quantity,
                            *, funding_targets, partial_funding_targets,
                            detail, at_open):
        position = self.positions[position_id]
        state = self.position_state[position_id]
        old_quantity = position.quantity
        quantity = min(old_quantity, quantity)
        fraction = quantity / old_quantity
        entry_fee = position.entry_fee * fraction
        funding_paid = position.funding_paid * fraction
        partial = deepcopy(position)
        partial.quantity = quantity
        partial.entry_fee = entry_fee
        partial.funding_paid = funding_paid
        trade_sequence = self._trade_sequence + 1
        partial.trade_id = trade_sequence
        trade = self.execution.close_position(partial, candle.timestamp,
                                              raw_price, "liquidation")
        exit_side = Side.SHORT if position.side is Side.LONG else Side.LONG
        fill = self.execution.fill(raw_price, exit_side, quantity)
        closed = quantity >= old_quantity - self.config.minimum_quantity * 0.5
        with self._engine_transaction():
            self._trade_sequence = trade_sequence
            usage_key = (candle.timestamp, at_open, state.instrument_id)
            self._liquidation_usage[usage_key] = (
                self._liquidation_usage.get(usage_key, 0.0) + quantity
            )
            self.ledger.apply_exit_fill(
                position_id, fill, candle.timestamp,
                f"liquidation:{position_id}:{candle.timestamp.isoformat()}:"
                f"{at_open}:{trade_sequence}:{quantity:.17g}",
                order_id=f"liquidation-order-{trade_sequence:08d}",
                trade_id=f"liquidation-trade-{trade_sequence:08d}",
                source_signal_id=state.signal_id,
            )
            self.trades.append(trade)
            self.events.append(PortfolioEvent(
                candle.timestamp, "LIQUIDATION_FILL", state.instrument_id,
                state.signal_id, f"liquidation-order-{trade_sequence:08d}",
                f"quantity={quantity:.17g};raw_price={raw_price:.17g};"
                f"fill_price={fill.price:.17g};fee={fill.fee:.17g};"
                f"slippage={fill.slippage:.17g};{detail}",
            ))
            if closed:
                self.positions.pop(position_id, None)
                self.position_state.pop(position_id, None)
                self.instrument_position.pop(state.instrument_id, None)
                self._closed_trade_by_position[position_id] = len(self.trades) - 1
                if funding_targets is not None:
                    funding_targets[position_id] = (
                        position, candle.timestamp, state.instrument_id,
                    )
            else:
                exited_part = deepcopy(position)
                exited_part.quantity = quantity
                exited_part.entry_fee = entry_fee
                exited_part.funding_paid = funding_paid
                position.quantity -= quantity
                position.entry_fee -= entry_fee
                position.funding_paid -= funding_paid
                if at_open:
                    partial_funding_targets.append((
                        position_id, exited_part, state.instrument_id,
                        len(self.trades) - 1,
                    ))

    def create_recovery_account(self, *, new_account_id: str,
                                authorization_id: str,
                                initial_equity_usdt: float | None = None):
        """Create a separately funded account after explicit human authorization."""
        if self.safety_state is not PortfolioSafetyState.PERMANENTLY_HALTED:
            raise RuntimeError("recovery is permitted only from PERMANENTLY_HALTED")
        if not isinstance(authorization_id, str) or not authorization_id.strip():
            raise ValueError("an explicit nonempty recovery authorization ID is required")
        if not isinstance(new_account_id, str) or not new_account_id.strip():
            raise ValueError("recovery must create a separately named account")
        if new_account_id == self.account_id:
            raise ValueError("recovery cannot reuse the permanently halted account ID")
        amount = self.config.initial_equity_usdt if initial_equity_usdt is None else initial_equity_usdt
        if (isinstance(amount, bool) or not isinstance(amount, (int, float))
                or not math.isfinite(amount) or amount <= 0):
            raise ValueError("recovery account equity must be finite and positive")
        next_config = replace(self.config, initial_equity_usdt=float(amount))
        self.events.append(PortfolioEvent(
            self._last_snapshot_time, "RECOVERY_ACCOUNT_CREATED",
            detail=f"parent_account={self.account_id};new_account={new_account_id};"
                   f"authorization_id={authorization_id};initial_equity={amount:.17g}",
        ))
        child = ConcurrentPortfolioSimulator(next_config, account_id=new_account_id)
        child.recovery_parent_account_id = self.account_id
        child.recovery_authorization_id = authorization_id
        return child

    def _assert_portfolio_invariants(self, timestamp):
        marks = self._ledger_marks()
        account = self.ledger.reconcile(marks)
        expected_reservations = sum(
            (D(order.reservation_usdt) for order in self.pending.values()), D(0),
        )
        if self.ledger.reserved_collateral != D(expected_reservations):
            raise AssertionError("pending order reservations do not reconcile to the shared ledger")
        if set(self.instrument_position.values()) != set(self.positions):
            raise AssertionError("instrument-to-position index is inconsistent")
        if set(self.positions) != set(self.position_state):
            raise AssertionError("position metadata is inconsistent")
        if any(self.instrument_position.get(state.instrument_id) != pid
               for pid, state in self.position_state.items()):
            raise AssertionError("more than one active position exists for an instrument")
        if set(self.instrument_pending.values()) != set(self.pending):
            raise AssertionError("instrument-to-pending-order index is inconsistent")
        for instrument, order_id in self.instrument_pending.items():
            if self.pending[order_id].decision.instrument_id != instrument:
                raise AssertionError("pending order instrument index is inconsistent")
        if set(self.positions) - set(self.ledger.positions):
            raise AssertionError("portfolio metadata refers to positions absent from ledger")
        # A temporary negative free-collateral condition after a market move is
        # retained and triggers a safety halt; it is never concealed here.
        if not math.isfinite(float(account["equity"])):
            raise AssertionError("portfolio equity is non-finite")

    def _validate_producer_timing(self, decision, closed_bars):
        if not isinstance(decision, PortfolioDecision):
            raise ValueError("decision producer must return PortfolioDecision records")
        source = next((bar for bar in closed_bars if bar.instrument_id == decision.instrument_id), None)
        if source is None:
            raise ValueError("producer decision instrument is absent from closed bars")
        expected = source.candle.timestamp + timedelta(minutes=self.config.candle_minutes)
        if not self._valid_timestamp(decision.available_at) or self._utc(decision.available_at, "available_at") != expected:
            raise ValueError("producer decision must become available at the completed candle close")

    def _result_digest(self, snapshot):
        payload = {
            "events": [
                [event.timestamp.isoformat(), event.event_type, event.instrument_id,
                 event.signal_id, event.order_id, event.detail] for event in self.events
            ],
            "trades": [
                [trade.side.value, trade.quantity, trade.entry_time.isoformat(),
                 trade.exit_time.isoformat(), trade.entry_price, trade.exit_price,
                 trade.gross_pnl, trade.entry_fee, trade.exit_fee, trade.funding_paid,
                 trade.net_pnl, trade.exit_reason, trade.signal_id] for trade in self.trades
            ],
            "journal": [entry.as_schema_record() for entry in self.ledger.journal],
            "completed_positions": [
                [str(row.position_id), row.instrument_id, row.side.value,
                 float(row.quantity_closed), float(row.realized_gross_pnl),
                 float(row.entry_fees_paid), float(row.exit_fees_paid),
                 float(row.funding_paid), float(row.final_net_pnl)]
                for row in self.ledger.completed_positions
            ],
            "final": {
                "timestamp": snapshot.timestamp.isoformat(),
                "cash": snapshot.cash_usdt, "equity": snapshot.equity_usdt,
                "available_collateral": snapshot.available_collateral_usdt,
                "used_margin": snapshot.used_margin_usdt,
                "reserved_margin": snapshot.reserved_margin_usdt,
                "reserved_collateral": snapshot.reserved_collateral_usdt,
                "gross_exposure": snapshot.gross_exposure_usdt,
                "aggregate_stop_risk": snapshot.aggregate_stop_risk_usdt,
                "maintenance_margin": snapshot.maintenance_margin_usdt,
                "margin_utilization": snapshot.margin_utilization,
                "initial_margin_utilization": snapshot.initial_margin_utilization,
                "safety_state": snapshot.safety_state.value,
                "liquidation_required": snapshot.liquidation_required,
                "positions": [
                    [row.position_id, row.instrument_id, row.strategy_id, row.signal_id,
                     row.direction, row.quantity, row.average_entry_price, row.mark_price,
                     row.stop_price, row.notional_usdt, row.stop_risk_usdt, row.leverage]
                    for row in snapshot.positions
                ],
                "pending_orders": [
                    [row.order_id, row.instrument_id, row.strategy_id, row.signal_id,
                     row.direction, row.remaining_quantity, row.reference_price,
                     row.reserved_collateral_usdt, row.available_at.isoformat()]
                    for row in snapshot.pending_orders
                ],
            },
            "rejections": [
                [row.timestamp.isoformat(), row.decision_id, row.instrument_id,
                 row.strategy_id, row.signal_id, row.reason, row.detail]
                for row in self.rejections
            ],
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(encoded).hexdigest()
