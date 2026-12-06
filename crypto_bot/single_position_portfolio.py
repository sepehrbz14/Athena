"""One-position compatibility replay on the portfolio ledger.

This bridge consumes already admitted frozen selected signals. It never calls
the strategy ensemble. Fill, slippage, fee, funding, and exit decisions are
delegated to :mod:`crypto_bot.execution`; cash and realized accounting are
owned by :class:`crypto_bot.portfolio_ledger.PortfolioLedger`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Sequence

from .backtest import BacktestConfig
from .controls import KillSwitch, KillSwitchConfig, KillSwitchMode
from .execution import BarExecutionModel, valid_prior_volume
from .indicators import atr
from .models import (
    BacktestResult, Candle, EntryRejectionReason, EquityPoint, Position,
    RejectedOrder, Side, Trade,
)
from .portfolio_ledger import PortfolioLedger
from .risk import PositionSizer
from .frozen_signal_ingestion import FrozenSignalEvent


@dataclass(slots=True)
class _Pending:
    event: FrozenSignalEvent
    signal_id: int
    order_id: int
    trade_id: int
    requested_quantity: float | None = None
    remaining_quantity: float | None = None


@dataclass(frozen=True, slots=True)
class OpportunityDisposition:
    signal_id: int
    timestamp: datetime
    strategy: str
    disposition: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class SinglePositionPortfolioResult:
    """New-stack outputs plus the fresh ledger used for this replay."""

    backtest: BacktestResult
    ledger: PortfolioLedger
    opportunities: tuple[OpportunityDisposition, ...]
    reconciliation: Mapping[str, object]


def run_single_position_portfolio(
    candles: Sequence[Candle],
    selected_signals: Sequence[FrozenSignalEvent],
    *,
    config: BacktestConfig | None = None,
    sizer: PositionSizer | None = None,
    kill_switch_config: KillSwitchConfig | None = None,
    account_id: str = "single-position-compatibility",
) -> SinglePositionPortfolioResult:
    """Replay frozen decisions using shared execution and a fresh cash ledger.

    This is a one-symbol, one-position bridge. It preserves the existing
    backtest order: next-open entry, volume-capped partial fills, funding at
    each observed candle close before intrabar exit resolution, and optional
    end-of-data liquidation. A new ``PortfolioLedger`` is created for every
    invocation; callers cannot inject or reuse the Phase 4 ledger.
    """
    cfg = config or BacktestConfig()
    risk = sizer or PositionSizer()
    switch = KillSwitch(kill_switch_config or KillSwitchConfig())
    execution = BarExecutionModel(
        fee_rate=cfg.fee_rate,
        slippage_bps=cfg.slippage_bps,
        funding_rate_per_8h=cfg.funding_rate_per_8h,
        candle_minutes=cfg.candle_minutes,
        max_participation_rate=cfg.max_participation_rate,
    )
    ledger = PortfolioLedger(account_id, cfg.initial_equity)

    if len(candles) < 2:
        raise ValueError("at least two candles are required")
    if any(left.timestamp >= right.timestamp for left, right in zip(candles, candles[1:])):
        raise ValueError("candles must be strictly chronological")
    candle_index = {candle.timestamp: index for index, candle in enumerate(candles)}
    decisions: dict[datetime, FrozenSignalEvent] = {}
    for event in selected_signals:
        if event.candle_open_time in decisions:
            raise ValueError("one-position policy requires at most one selected event per candle")
        index = candle_index.get(event.candle_open_time)
        if index is None or index >= len(candles) - 1:
            raise ValueError("selected signal lacks its source or following execution candle")
        candle = candles[index]
        expected_execution = candle.timestamp + timedelta(minutes=cfg.candle_minutes)
        if (event.available_at != expected_execution or event.execution_at != expected_execution
                or candles[index + 1].timestamp != expected_execution
                or abs(event.reference_price - candle.close) > 1e-8):
            raise ValueError("selected signal does not match the admitted candle timeline")
        decisions[event.candle_open_time] = event

    result = BacktestResult(cfg.initial_equity, cfg.initial_equity)
    opportunities: list[OpportunityDisposition] = []
    position: Position | None = None
    pending: _Pending | None = None
    next_order_id = 1
    next_trade_id = 1
    peak_equity = cfg.initial_equity
    closed_equity = cfg.initial_equity
    atr_history: list[Candle] = []

    def note(event: FrozenSignalEvent, value: str, detail: str | None = None) -> None:
        opportunities.append(OpportunityDisposition(
            event.signal_id, event.candle_open_time, event.strategy, value, detail,
        ))

    def reject(event: FrozenSignalEvent, timestamp: datetime, reason: EntryRejectionReason) -> None:
        result.rejected_orders.append(RejectedOrder(timestamp, event.strategy, reason))

    for index, candle in enumerate(candles):
        if index and candle.timestamp - candles[index - 1].timestamp > timedelta(minutes=cfg.candle_minutes):
            atr_history.clear()
        atr_history.append(candle)

        if pending is not None:
            allowed, detail = switch.allow_new_trade()
            if cfg.kill_switch_mode is KillSwitchMode.OBSERVATIONAL:
                allowed = True
            if not allowed:
                reject(pending.event, candle.timestamp, EntryRejectionReason.KILL_SWITCH_ACTIVE)
                note(pending.event, "CANCELLED_KILL_SWITCH", detail)
                pending = None
            else:
                previous_volume, stale_volume = valid_prior_volume(candles, index, cfg.candle_minutes)
                entry_reference = execution.slipped_price(candle.open, pending.event.direction)
                if pending.requested_quantity is None:
                    wrong_side = (
                        pending.event.direction is Side.LONG and pending.event.stop_price >= entry_reference
                    ) or (
                        pending.event.direction is Side.SHORT and pending.event.stop_price <= entry_reference
                    )
                    if wrong_side:
                        reject(pending.event, candle.timestamp, EntryRejectionReason.INVALID_SIGNAL)
                        note(pending.event, "REJECTED", "gap made signal stop invalid")
                        pending = None
                    else:
                        try:
                            sizing = risk.size(
                                # The legacy single-position backtester sizes
                                # from realized closed equity, not open mark-to-
                                # market equity. Keep that parity convention.
                                equity=closed_equity, entry_price=entry_reference,
                                stop_price=pending.event.stop_price, side=pending.event.direction,
                            )
                        except ValueError as exc:
                            reject(pending.event, candle.timestamp, EntryRejectionReason.RISK_LIMIT_EXCEEDED)
                            note(pending.event, "REJECTED", str(exc))
                            pending = None
                        else:
                            pending.requested_quantity = pending.remaining_quantity = sizing.quantity
                            if sizing.quantity <= 0:
                                reject(pending.event, candle.timestamp, EntryRejectionReason.POSITION_SIZE_ZERO)
                                note(pending.event, "REJECTED", "position size is zero")
                                pending = None

                if pending is not None:
                    capacity = execution.participation_quantity(previous_volume)
                    quantity = min(pending.remaining_quantity or 0.0, capacity)
                    if quantity <= 0:
                        # A stale prior volume after a gap and a zero-volume
                        # prior candle both wait under the legacy policy.
                        note(pending.event, "WAITING_FOR_LIQUIDITY",
                             "stale_prior_volume_after_gap" if stale_volume else "no_prior_volume")
                    else:
                        fill = execution.fill(candle.open, pending.event.direction, quantity)
                        position_id = f"position-{pending.trade_id:08d}"
                        ledger.apply_entry_fill(
                            position_id=position_id, instrument_id=pending.event.instrument_id,
                            side=pending.event.direction, fill=fill, leverage=risk.config.leverage,
                            when=candle.timestamp, event_id=f"entry:{pending.trade_id}:{index}:{quantity:.17g}",
                            order_id=f"order-{pending.order_id:08d}",
                        )
                        if position is None:
                            position = Position(
                                side=pending.event.direction, quantity=quantity, entry_price=fill.price,
                                stop_price=pending.event.stop_price, take_profit=pending.event.take_profit,
                                opened_at=candle.timestamp, strategy=pending.event.strategy,
                                entry_fee=fill.fee, trade_id=pending.trade_id,
                                signal_id=pending.event.signal_id, order_id=pending.order_id,
                            )
                        else:
                            old_quantity = position.quantity
                            position.entry_price = (
                                position.entry_price * old_quantity + fill.price * quantity
                            ) / (old_quantity + quantity)
                            position.quantity += quantity
                            position.entry_fee += fill.fee
                        pending.remaining_quantity = max(0.0, (pending.remaining_quantity or 0.0) - quantity)
                        if pending.remaining_quantity > 0:
                            note(pending.event, "PARTIAL_FILL", f"remaining={pending.remaining_quantity:.17g}")
                        else:
                            note(pending.event, "FILLED")
                            pending = None

        if position is not None:
            charge = execution.accrue_funding(position, candle)
            ledger.apply_funding(
                f"position-{position.trade_id:08d}", -charge, candle.timestamp + timedelta(minutes=cfg.candle_minutes),
                f"funding:{position.trade_id}:{index}",
            )
            exit_request = execution.position_exit_request(position, candle)
            if exit_request is not None:
                raw_price, reason = exit_request
                exit_side = Side.SHORT if position.side is Side.LONG else Side.LONG
                fill = execution.fill(raw_price, exit_side, position.quantity)
                ledger.apply_exit_fill(
                    f"position-{position.trade_id:08d}", fill, candle.timestamp,
                    f"exit:{position.trade_id}:{index}", order_id=f"order-{position.order_id:08d}",
                    trade_id=f"trade-{position.trade_id:08d}",
                )
                trade = Trade(
                    side=position.side, quantity=position.quantity,
                    entry_time=position.opened_at, exit_time=candle.timestamp,
                    entry_price=position.entry_price, exit_price=fill.price,
                    stop_price=position.stop_price, take_profit=position.take_profit,
                    strategy=position.strategy, exit_reason=reason,
                    gross_pnl=position.side.sign * position.quantity * (fill.price - position.entry_price),
                    entry_fee=position.entry_fee, exit_fee=fill.fee,
                    funding_paid=position.funding_paid, net_pnl=(
                        position.side.sign * position.quantity * (fill.price - position.entry_price)
                        - position.entry_fee - fill.fee - position.funding_paid
                    ), trade_id=position.trade_id, signal_id=position.signal_id,
                    order_id=position.order_id,
                )
                result.trades.append(trade)
                closed_equity += trade.net_pnl
                position = None
                if pending is not None:
                    note(pending.event, "CANCELLED_POSITION_EXIT", "position closed before remainder filled")
                    pending = None

        marks = {} if position is None else {f"position-{position.trade_id:08d}": candle.close}
        account = ledger.reconcile(marks)
        mark_equity = float(account["equity"])
        atr_value = atr(atr_history[-15:], 14)
        switch.observe(candle.timestamp, mark_equity, atr_value / candle.close if atr_value else None)
        peak_equity = max(peak_equity, mark_equity)
        result.equity_curve.append(EquityPoint(candle.timestamp, mark_equity, 1 - mark_equity / peak_equity))

        event = decisions.get(candle.timestamp)
        if event is not None:
            if position is not None or pending is not None:
                note(event, "IGNORED_POSITION_ACTIVE")
            else:
                allowed, detail = switch.allow_new_trade()
                if not allowed and cfg.kill_switch_mode is KillSwitchMode.SAFETY:
                    reject(event, candle.timestamp, EntryRejectionReason.KILL_SWITCH_ACTIVE)
                    note(event, "BLOCKED_KILL_SWITCH", detail)
                else:
                    pending = _Pending(event, event.signal_id, next_order_id, next_trade_id)
                    next_order_id += 1
                    next_trade_id += 1
                    note(event, "ORDER_PENDING")

    if position is not None and cfg.force_close_at_end:
        candle = candles[-1]
        raw_price = candle.close
        exit_side = Side.SHORT if position.side is Side.LONG else Side.LONG
        fill = execution.fill(raw_price, exit_side, position.quantity)
        ledger.apply_exit_fill(
            f"position-{position.trade_id:08d}", fill, candle.timestamp,
            f"exit:{position.trade_id}:end", order_id=f"order-{position.order_id:08d}",
            trade_id=f"trade-{position.trade_id:08d}",
        )
        gross = position.side.sign * position.quantity * (fill.price - position.entry_price)
        trade = Trade(
            side=position.side, quantity=position.quantity, entry_time=position.opened_at,
            exit_time=candle.timestamp, entry_price=position.entry_price, exit_price=fill.price,
            stop_price=position.stop_price, take_profit=position.take_profit,
            strategy=position.strategy, exit_reason="end_of_test", gross_pnl=gross,
            entry_fee=position.entry_fee, exit_fee=fill.fee, funding_paid=position.funding_paid,
            net_pnl=gross - position.entry_fee - fill.fee - position.funding_paid,
            trade_id=position.trade_id, signal_id=position.signal_id, order_id=position.order_id,
        )
        result.trades.append(trade)
        closed_equity += trade.net_pnl
        position = None
        peak_equity = max(peak_equity, closed_equity)
        result.equity_curve[-1] = EquityPoint(
            candle.timestamp, closed_equity, 1 - closed_equity / peak_equity,
        )
    if pending is not None:
        note(pending.event, "UNFILLED_AT_END")

    # BacktestResult historically reports realized closed equity even if an
    # end-of-run position remains open. The ledger reconciliation below also
    # exposes the separate marked equity for the portfolio accounting view.
    result.final_equity = closed_equity
    result.kill_events = [(stamp, reason.value, message) for stamp, reason, message in switch.events]
    final_marks = {} if not ledger.positions else {pid: candles[-1].close for pid in ledger.positions}
    reconciliation = ledger.reconcile(final_marks)
    return SinglePositionPortfolioResult(
        backtest=result, ledger=ledger, opportunities=tuple(opportunities),
        reconciliation=reconciliation,
    )
