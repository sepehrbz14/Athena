"""Synthetic concurrency, risk, causality, and AI-contract tests."""
from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import unittest

from crypto_bot.models import Candle, Side
from crypto_bot.portfolio_simulator import (
    ConcurrentPortfolioSimulator, DecisionProvenance, MarketBar,
    PortfolioDecision, PortfolioRiskConfig,
)


START = datetime(2025, 1, 1, tzinfo=timezone.utc)
PROVENANCE = DecisionProvenance("synthetic_fixture", "a" * 64, "test.v1")


def bar(instrument: str, index: int, *, open_: float = 100.0, high: float = 101.0,
        low: float = 99.0, close: float = 100.0, volume: float = 1_000.0) -> MarketBar:
    return MarketBar(instrument, Candle(
        START + timedelta(minutes=15 * index), open_, high, low, close, volume,
    ))


def decision(instrument: str, signal_id: int | str, *, strategy: str = "strategy",
             confidence: float = .8, budget: float = 100.0, side: Side = Side.LONG,
             available_at: datetime | None = None, reference: float = 100.0,
             stop: float = 90.0, target: float | None = 120.0,
             provenance=PROVENANCE) -> PortfolioDecision:
    return PortfolioDecision(
        strategy, instrument, side, confidence, budget, signal_id,
        available_at or START + timedelta(minutes=15), reference, stop, target,
        provenance,
    )


def config(**kwargs) -> PortfolioRiskConfig:
    values = dict(
        max_participation_rate=1.0,
        max_simultaneous_positions=8,
        max_instrument_notional_usdt=20_000,
        max_gross_exposure_usdt=30_000,
    )
    values.update(kwargs)
    return PortfolioRiskConfig(**values)


class MockProducer:
    def __init__(self) -> None:
        self.observed = []

    def propose(self, snapshot, closed_bars):
        self.observed.append((snapshot, closed_bars))
        result = []
        for item in closed_bars:
            if item.candle.timestamp == START:
                result.append(decision(
                    item.instrument_id, 900 + len(result),
                    available_at=item.candle.timestamp + timedelta(minutes=15),
                    reference=item.candle.close,
                ))
        return tuple(result)


class ConcurrentPortfolioTests(unittest.TestCase):
    def replay(self, instruments=("BTCUSDT", "ETHUSDT"), *, cfg=None, decisions=None,
               bars=None, producer=None):
        bars = bars or [bar(symbol, index) for index in range(3) for symbol in instruments]
        decisions = decisions or [decision(symbol, i + 1) for i, symbol in enumerate(instruments)]
        return ConcurrentPortfolioSimulator(cfg or config()).run(bars, decisions, producer=producer)

    def test_multiple_instruments_share_one_account_and_close_reconcile(self):
        bars = [
            bar("BTCUSDT", 0), bar("ETHUSDT", 0),
            bar("BTCUSDT", 1), bar("ETHUSDT", 1),
            bar("BTCUSDT", 2, high=121), bar("ETHUSDT", 2, high=121),
        ]
        result = self.replay(bars=bars, decisions=[
            decision("ETHUSDT", 2, confidence=.7),
            decision("BTCUSDT", 1, confidence=.9),
        ])
        self.assertEqual(len(result.trades), 2)
        self.assertFalse(result.ledger.positions)
        self.assertEqual(result.ledger.reserved_collateral, 0)
        account = result.ledger.reconcile({})
        self.assertEqual(account["cash_delta"], 0)
        self.assertEqual(account["equity_delta"], 0)
        self.assertAlmostEqual(float(account["completed_position_net_pnl"]),
                               sum(trade.net_pnl for trade in result.trades), places=8)
        self.assertEqual({entry.source_signal_id for entry in result.ledger.journal
                          if entry.entry_type == "ENTRY_FEE"}, {1, 2})

    def test_input_order_does_not_change_digest_or_event_sequence(self):
        bars = [bar("BTCUSDT", i) for i in range(3)] + [bar("ETHUSDT", i) for i in range(3)]
        decisions = [decision("ETHUSDT", "b", confidence=.8),
                     decision("BTCUSDT", "a", confidence=.8)]
        first = self.replay(bars=bars, decisions=decisions)
        second = self.replay(bars=list(reversed(bars)), decisions=list(reversed(decisions)))
        self.assertEqual(first.deterministic_sha256, second.deterministic_sha256)
        self.assertEqual(first.events, second.events)
        self.assertEqual(first.final_snapshot, second.final_snapshot)

    def test_same_instrument_conflict_uses_confidence_then_stable_tie_breaks(self):
        bars = [bar("BTCUSDT", i) for i in range(3)]
        result = self.replay(bars=bars, decisions=[
            decision("BTCUSDT", 20, strategy="zeta", confidence=.9, side=Side.SHORT,
                     stop=110, target=80),
            decision("BTCUSDT", 10, strategy="alpha", confidence=.9),
            decision("BTCUSDT", 30, strategy="beta", confidence=.7),
        ])
        fills = [event for event in result.events if event.event_type == "ENTRY_FILL"]
        self.assertEqual([event.signal_id for event in fills], [10])
        self.assertEqual(len(result.rejections), 2)
        self.assertTrue(all(item.reason == "INSTRUMENT_ALREADY_OCCUPIED"
                            for item in result.rejections))

    def test_integer_and_string_signal_ids_have_distinct_decision_ids(self):
        bars = [bar("BTCUSDT", i) for i in range(3)]
        integer_id = decision("BTCUSDT", 1)
        string_id = decision("BTCUSDT", "1")
        self.assertNotEqual(integer_id.decision_id, string_id.decision_id)
        result = self.replay(bars=bars, decisions=[string_id, integer_id])
        self.assertEqual(len(result.rejections), 1)
        self.assertEqual(result.rejections[0].decision_id, string_id.decision_id)

    def test_position_count_limit_rejects_later_lower_priority_allocation(self):
        cfg = config(max_simultaneous_positions=1)
        result = self.replay(cfg=cfg, decisions=[
            decision("BTCUSDT", 1, confidence=.95),
            decision("ETHUSDT", 2, confidence=.5),
        ])
        self.assertEqual(len([e for e in result.events if e.event_type == "ENTRY_FILL"]), 1)
        self.assertEqual(result.rejections[0].reason, "MAX_POSITIONS_REACHED")
        self.assertEqual(result.rejections[0].instrument_id, "ETHUSDT")

    def test_gross_exposure_and_aggregate_risk_are_enforced_across_batch(self):
        cfg = config(max_gross_exposure_usdt=1_000,
                     max_instrument_notional_usdt=1_000,
                     max_aggregate_stop_risk_usdt=150)
        result = self.replay(cfg=cfg, decisions=[
            decision("BTCUSDT", 1, confidence=.9),
            decision("ETHUSDT", 2, confidence=.8),
        ])
        self.assertLessEqual(result.final_snapshot.gross_exposure_usdt, 1_000.01)
        self.assertLessEqual(result.final_snapshot.aggregate_stop_risk_usdt, 150.01)
        self.assertEqual(len(result.ledger.positions), 2)
        self.assertTrue(any("binding=MAX_GROSS_EXPOSURE_EXCEEDED" in e.detail
                            or "binding=AGGREGATE_RISK_LIMIT_EXCEEDED" in e.detail
                            for e in result.events if e.event_type == "ENTRY_RESERVED"))

    def test_minimum_free_collateral_is_preserved_by_sizing(self):
        cfg = config(initial_equity_usdt=1_000, max_gross_exposure_usdt=10_000,
                     max_instrument_notional_usdt=10_000,
                     max_entry_risk_usdt=50, max_aggregate_stop_risk_usdt=200,
                     minimum_free_collateral_usdt=950)
        result = self.replay(instruments=("BTCUSDT",), cfg=cfg,
                             bars=[bar("BTCUSDT", i) for i in range(3)])
        self.assertGreaterEqual(result.final_snapshot.available_collateral_usdt, 950 - 1e-8)

    def test_used_margin_limit_counts_existing_pending_reservations(self):
        cfg = config(initial_equity_usdt=1_000, leverage=1, max_leverage=1,
                     max_used_margin_fraction=.06, max_entry_risk_usdt=100,
                     max_aggregate_stop_risk_usdt=500,
                     max_instrument_notional_usdt=10_000,
                     max_gross_exposure_usdt=10_000,
                     max_participation_rate=.1, minimum_quantity=.2)
        bars = [bar(symbol, index, volume=1) for index in range(3)
                for symbol in ("BTCUSDT", "ETHUSDT")]
        result = self.replay(bars=bars, cfg=cfg, decisions=[
            decision("BTCUSDT", 1, budget=100),
            decision("ETHUSDT", 2, budget=100),
        ])
        self.assertLessEqual(
            result.final_snapshot.used_margin_usdt
            + result.final_snapshot.reserved_margin_usdt,
            1_000 * .06 + 1e-6,
        )
        self.assertTrue(any(item.reason == "MAX_USED_MARGIN_FRACTION_EXCEEDED"
                            for item in result.rejections))

    def test_config_rejects_boolean_values_for_numeric_limits(self):
        with self.assertRaises(ValueError):
            config(max_used_margin_fraction=True)
        with self.assertRaises(ValueError):
            config(max_participation_rate=True)
        with self.assertRaises(ValueError):
            config(leverage=True)

    def test_partial_fills_hold_and_release_reservation_on_gap_exit(self):
        cfg = config(max_participation_rate=.1)
        bars = [bar("BTCUSDT", 0, volume=1),
                bar("BTCUSDT", 1, volume=1),
                bar("BTCUSDT", 2, volume=1),
                bar("BTCUSDT", 3, open_=80, high=82, low=78, close=80, volume=1)]
        result = self.replay(instruments=("BTCUSDT",), cfg=cfg, bars=bars,
                             decisions=[decision("BTCUSDT", 1, stop=90, target=120)])
        self.assertTrue(any(event.event_type == "ORDER_CANCELLED" for event in result.events))
        self.assertEqual(result.ledger.reserved_collateral, 0)
        self.assertFalse(result.ledger.positions)
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].exit_reason, "stop_loss")
        self.assertEqual(result.ledger.reconcile({})["cash_delta"], 0)

    def test_insufficient_prior_volume_waits_without_lookahead_and_reserves(self):
        cfg = config(max_participation_rate=.1)
        bars = [bar("BTCUSDT", 0, volume=0), bar("BTCUSDT", 1, volume=50),
                bar("BTCUSDT", 2, volume=50)]
        result = self.replay(instruments=("BTCUSDT",), cfg=cfg, bars=bars,
                             decisions=[decision("BTCUSDT", 7)])
        self.assertTrue(any(event.event_type == "ORDER_WAITING_FOR_LIQUIDITY"
                            for event in result.events))
        first_fill = next(event for event in result.events if event.event_type == "ENTRY_FILL")
        self.assertEqual(first_fill.timestamp, bars[2].candle.timestamp)
        self.assertTrue(any(snapshot.reserved_collateral_usdt > 0
                            and snapshot.pending_orders for snapshot in result.snapshots))
        self.assertEqual(result.ledger.reserved_collateral, 0)  # end-of-data cancellation
        self.assertTrue(any(event.event_type == "ORDER_CANCELLED"
                            and "END_OF_DATA" in event.detail for event in result.events))

    def test_invalid_decision_confidence_budget_and_provenance_are_rejected(self):
        bars = [bar("BTCUSDT", i) for i in range(3)]
        decisions = [
            decision("BTCUSDT", 1, confidence=1.1),
            decision("ETHUSDT", 2, budget=101),
            decision("SOLUSDT", 3, provenance=DecisionProvenance("mock", "bad", "v1")),
        ]
        result = self.replay(bars=bars, decisions=decisions)
        by_id = {item.signal_id: item.reason for item in result.rejections}
        self.assertEqual(by_id[1], "INVALID_CONFIDENCE")
        self.assertEqual(by_id[2], "NO_EXECUTION_CANDLE")
        self.assertEqual(by_id[3], "NO_EXECUTION_CANDLE")

        invalids = [decision("BTCUSDT", 4, confidence=1.1),
                    decision("BTCUSDT", 5, budget=101),
                    decision("BTCUSDT", 6, provenance=DecisionProvenance("mock", "bad", "v1"))]
        result = self.replay(instruments=("BTCUSDT",), bars=bars, decisions=invalids)
        by_id = {item.signal_id: item.reason for item in result.rejections}
        self.assertEqual(by_id, {4: "INVALID_CONFIDENCE", 5: "ENTRY_RISK_LIMIT_EXCEEDED",
                                 6: "INVALID_PROVENANCE"})

    def test_close_generated_producer_decisions_execute_no_earlier_than_next_open(self):
        producer = MockProducer()
        bars = [bar("BTCUSDT", 0), bar("BTCUSDT", 1), bar("BTCUSDT", 2)]
        result = self.replay(instruments=("BTCUSDT",), bars=bars,
                             decisions=[], producer=producer)
        fill = next(event for event in result.events if event.event_type == "ENTRY_FILL")
        self.assertEqual(fill.timestamp, bars[1].candle.timestamp)
        self.assertEqual(producer.observed[0][1][0].candle.timestamp, START)
        with self.assertRaises(FrozenInstanceError):
            producer.observed[0][0].equity_usdt = -1

    def test_gap_stop_is_processed_before_new_same_instrument_entry(self):
        cfg = config(max_participation_rate=1.0)
        bars = [bar("BTCUSDT", 0), bar("BTCUSDT", 1),
                bar("BTCUSDT", 2, open_=80, high=82, low=78, close=80)]
        first = decision("BTCUSDT", 1, stop=90, target=120)
        second = decision("BTCUSDT", 2, available_at=bars[2].candle.timestamp,
                          reference=100, stop=70, target=120)
        result = self.replay(instruments=("BTCUSDT",), cfg=cfg, bars=bars,
                             decisions=[first, second])
        types = [(event.event_type, event.signal_id) for event in result.events]
        gap_close_index = types.index(("POSITION_CLOSED", 1))
        second_entry_index = types.index(("ENTRY_FILL", 2))
        self.assertLess(gap_close_index, second_entry_index)


if __name__ == "__main__":
    unittest.main()
