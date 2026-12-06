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


@dataclass(frozen=True, slots=True)
class DecisionProvenance:
    """Immutable origin record required for every proposed decision."""

    origin: str
    artifact_sha256: str
    schema_version: str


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
    estimated_round_trip_cost_pct: float = 0.002
    minimum_quantity: float = 0.000001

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
    leverage: float | None
    drawdown_fraction: float
    return_fraction: float
    positions: tuple[PositionSnapshot, ...]
    pending_orders: tuple[PendingOrderSnapshot, ...]
    recent_rejections: tuple["PortfolioRejection", ...]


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
        self._position_sequence = 0
        self._order_sequence = 0
        self._trade_sequence = 0
        self._closed_trade_by_position: dict[str, int] = {}
        self._last_snapshot_time = datetime(1970, 1, 1, tzinfo=UTC)

    def snapshot(self, timestamp: datetime | None = None) -> PortfolioSnapshot:
        when = self._utc(timestamp or self._last_snapshot_time, "snapshot timestamp")
        marks = self._ledger_marks()
        account = self.ledger.reconcile(marks)
        equity = float(account["equity"])
        gross = self._gross_exposure()
        risk = self._aggregate_risk()
        used = float(account["used_margin"])
        free = float(account["free_collateral"])
        positions = tuple(sorted((
            PositionSnapshot(
                pid, state.instrument_id, state.strategy_id, state.signal_id,
                position.side.value, position.quantity, position.entry_price,
                self.last_marks.get(state.instrument_id, position.entry_price),
                state.stop_price,
                position.quantity * self.last_marks.get(state.instrument_id, position.entry_price),
                self._position_risk(position, state.stop_price), state.leverage,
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
            reserved_margin_usdt=sum(order.remaining_quantity * order.decision.reference_price
                                     / self.config.leverage for order in self.pending.values()),
            reserved_collateral_usdt=float(self.ledger.reserved_collateral),
            gross_exposure_usdt=gross, aggregate_stop_risk_usdt=risk,
            leverage=(gross / equity if equity > 0 else None),
            drawdown_fraction=(1 - equity / self.peak_equity if self.peak_equity > 0 else 0.0),
            return_fraction=(equity / self.initial_equity - 1), positions=positions,
            pending_orders=pending, recent_rejections=tuple(self.rejections[-100:]),
        )

    def run(
        self,
        bars: Sequence[MarketBar],
        decisions: Sequence[PortfolioDecision] = (),
        *,
        producer: DecisionProducer | None = None,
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
        decisions_waiting = [decision for decision in all_decisions if decision not in invalid_decisions]
        for decision in invalid_decisions:
            self._reject(decision, datetime(1970, 1, 1, tzinfo=UTC),
                         "INVALID_TIMESTAMP", "decision availability timestamp is invalid")
        last_candle_close: dict[str, datetime] = {}

        for timestamp in sorted(bars_by_time):
            current_bars = tuple(sorted(bars_by_time[timestamp], key=lambda item: item.instrument_id))
            bars_now = {bar.instrument_id: bar for bar in current_bars}
            self._last_snapshot_time = timestamp
            # At the opening, re-mark existing positions using only this
            # instrument's observed open and other instruments' last known mark.
            for bar in current_bars:
                self.last_marks[bar.instrument_id] = bar.candle.open

            funding_targets: dict[str, tuple[Position, datetime, str]] = {}
            closed_this_bar: set[str] = set()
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
                    closed_this_bar.add(position_id)
                    self._cancel_instrument_order(instrument, bar.timestamp,
                                                  "position exited at candle open")

            # 2. Existing eligible pending orders execute before the new batch.
            for order in sorted(tuple(self.pending.values()), key=self._pending_priority):
                bar_item = bars_now.get(order.decision.instrument_id)
                if bar_item is not None:
                    self._fill_pending(order, bar_item, bar_index, funding_targets)
            self._assert_portfolio_invariants(timestamp)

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
                    closed_this_bar.add(position_id)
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
                    if closed_id not in closed_this_bar or closed_id in self.positions:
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
            self._update_halt(timestamp, account)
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
        if not math.isfinite(equity) or equity <= 0 or self.halted:
            return 0.0, "INSOLVENT_ACCOUNT" if self.halted or equity <= 0 else "INVALID_EQUITY", self.halt_reason or "account equity is nonpositive"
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

    def _update_halt(self, timestamp, account):
        equity = float(account["equity"])
        free = float(account["free_collateral"])
        used = float(account["used_margin"])
        margin_fraction = used / equity if equity > 0 else math.inf
        if equity <= 0:
            self.halted = True
            self.halt_reason = "equity is nonpositive"
        elif margin_fraction > self.config.max_used_margin_fraction:
            self.halted = True
            self.halt_reason = "used margin exceeds configured fraction"
        elif free < self.config.minimum_free_collateral_usdt:
            self.halted = True
            self.halt_reason = "free collateral is below configured minimum"
        if self.halted:
            self.events.append(PortfolioEvent(timestamp, "PORTFOLIO_RISK_HALT",
                                              detail=self.halt_reason))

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
