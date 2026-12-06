"""Synthetic parity checks for the one-position ledger compatibility bridge."""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from crypto_bot.backtest import BacktestConfig, IntrabarBacktester
from crypto_bot.frozen_signal_ingestion import FrozenSignalEvent
from crypto_bot.models import Candle, Side, Signal
from crypto_bot.risk import PositionSizer, RiskConfig
from crypto_bot.single_position_portfolio import run_single_position_portfolio
from crypto_bot.strategies import EnsembleDecision


class OneSignal:
    def __init__(self, signal: Signal) -> None:
        self.signal = signal
        self.used = False

    def decide(self, _market):
        if self.used:
            return EnsembleDecision(None, (), ())
        self.used = True
        return EnsembleDecision(self.signal, (self.signal.strategy,), ())


def _event(candles: list[Candle], signal_data: dict[str, object]) -> FrozenSignalEvent:
    source = candles[0]
    side = Side(signal_data["side"])
    available = source.timestamp + timedelta(minutes=15)
    return FrozenSignalEvent(
        instrument_id="BTCUSDT", signal_id=17, candle_open_time=source.timestamp,
        available_at=available, execution_at=available,
        strategy=str(signal_data["strategy"]), direction=side,
        confidence=float(signal_data["confidence"]), reference_price=source.close,
        stop_price=float(signal_data["stop_price"]),
        take_profit=(None if signal_data["take_profit"] is None
                     else float(signal_data["take_profit"])),
        source_signal_sha256="0" * 64, source_candle_sha256="1" * 64,
    )


class SinglePositionPortfolioParityTests(unittest.TestCase):
    def test_synthetic_execution_goldens_match_legacy_backtester(self) -> None:
        fixture_path = ("tests/fixtures/portfolio_parity/"
                        "legacy_execution_cases_v1.json")
        fixture = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        self.assertEqual(len(fixture["cases"]), 6)
        for case in fixture["cases"]:
            with self.subTest(case=case["name"]):
                candles = [
                    Candle(
                        datetime.fromisoformat(row["timestamp"]),
                        float(row["open"]), float(row["high"]),
                        float(row["low"]), float(row["close"]),
                        float(row["volume"]),
                    ) for row in case["candles"]
                ]
                config = BacktestConfig(**case["config"])
                sizer = PositionSizer(RiskConfig(**case["risk"]))
                sd = case["signal"]
                # The frozen input boundary requires the exact next interval
                # execution candle. A signal whose immediate next bar is
                # absent cannot enter the M3/M4 stream, even though the legacy
                # backtester has separate stale-volume behavior for such raw
                # signal schedules.
                if case["name"] == "stale_liquidity":
                    with self.assertRaisesRegex(ValueError, "admitted candle timeline"):
                        run_single_position_portfolio(candles, [_event(candles, sd)],
                                                      config=config, sizer=sizer)
                    continue
                signal = Signal(
                    Side(sd["side"]), float(sd["stop_price"]),
                    None if sd["take_profit"] is None else float(sd["take_profit"]),
                    float(sd["confidence"]), str(sd["strategy"]), str(sd["rationale"]),
                )

                legacy = IntrabarBacktester(config, sizer).run(candles, OneSignal(signal))
                portfolio = run_single_position_portfolio(
                    candles, [_event(candles, sd)], config=config, sizer=sizer,
                    account_id=f"synthetic-{case['name']}",
                )
                actual = portfolio.backtest
                self.assertEqual(len(actual.trades), len(legacy.trades))
                self.assertEqual(len(actual.equity_curve), len(legacy.equity_curve))
                self.assertAlmostEqual(actual.final_equity, legacy.final_equity, places=8)
                for got, expected in zip(actual.trades, legacy.trades):
                    self.assertEqual((got.side, got.exit_reason, got.entry_time, got.exit_time),
                                     (expected.side, expected.exit_reason,
                                      expected.entry_time, expected.exit_time))
                    for field in ("quantity", "entry_price", "exit_price", "gross_pnl",
                                  "entry_fee", "exit_fee", "funding_paid", "net_pnl"):
                        self.assertAlmostEqual(getattr(got, field), getattr(expected, field), places=8)
                for got, expected in zip(actual.equity_curve, legacy.equity_curve):
                    self.assertEqual(got.timestamp, expected.timestamp)
                    self.assertAlmostEqual(got.equity, expected.equity, places=8)
                    self.assertAlmostEqual(got.drawdown_pct, expected.drawdown_pct, places=8)
                self.assertEqual(portfolio.reconciliation["cash_delta"], 0)
                self.assertEqual(portfolio.reconciliation["equity_delta"], 0)
                if not portfolio.ledger.positions:
                    self.assertAlmostEqual(
                        float(portfolio.reconciliation["completed_position_net_pnl"]),
                        sum(trade.net_pnl for trade in actual.trades), places=8,
                    )

    def test_each_call_uses_a_fresh_independent_ledger(self) -> None:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        candles = [Candle(start + timedelta(minutes=15 * n), 100, 101, 99, 100, 1000)
                   for n in range(4)]
        signal_data = {"side": "long", "stop_price": 95, "take_profit": 105,
                       "confidence": .8, "strategy": "fixed", "rationale": "fixture"}
        first = run_single_position_portfolio(candles, [_event(candles, signal_data)])
        second = run_single_position_portfolio(candles, [_event(candles, signal_data)])
        self.assertIsNot(first.ledger, second.ledger)
        self.assertIsNot(first.ledger.journal, second.ledger.journal)
        self.assertEqual([entry.as_schema_record() for entry in first.ledger.journal],
                         [entry.as_schema_record() for entry in second.ledger.journal])

    def test_duplicate_opportunities_at_one_timestamp_fail_closed(self) -> None:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        candles = [Candle(start + timedelta(minutes=15 * n), 100, 101, 99, 100, 1000)
                   for n in range(3)]
        signal_data = {"side": "long", "stop_price": 95, "take_profit": 105,
                       "confidence": .8, "strategy": "fixed", "rationale": "fixture"}
        with self.assertRaisesRegex(ValueError, "at most one"):
            run_single_position_portfolio(
                candles, [_event(candles, signal_data), _event(candles, signal_data)],
            )


if __name__ == "__main__":
    unittest.main()
