"""Synthetic chronology, safety, and publication tests for paper replay."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from crypto_bot.models import Candle, Side
from crypto_bot.portfolio_cli import PortfolioCliError
from crypto_bot.portfolio_paper_replay import (
    MarketGapPolicy,
    PaperReplayError,
    _gap_signal_evidence,
    replay_frozen_signal_files,
    run_portfolio_paper_replay,
    validate_replay_inputs,
)
from crypto_bot.portfolio_simulator import (
    DecisionProvenance, MarketBar, PortfolioDecision, PortfolioRiskConfig,
)
from environment_fixtures import ScopedEnvironment


START = datetime(2025, 1, 1, tzinfo=timezone.utc)
PROVENANCE = DecisionProvenance("synthetic_replay", "a" * 64, "test.v1")


def bar(instrument: str, index: int, *, open_price: float = 100.0,
        high: float = 101.0, low: float = 99.0, close: float = 100.0,
        volume: float = 1000.0) -> MarketBar:
    return MarketBar(instrument, Candle(
        START + timedelta(minutes=15 * index), open_price, high, low, close, volume,
    ))


def decision(instrument: str, signal_id: int | str, *, confidence: float = .8,
             budget: float = 100.0, stop: float = 90.0, target=130.0,
             available_at: datetime | None = None, reference: float = 100.0,
             strategy: str = "synthetic", side: Side = Side.LONG):
    return PortfolioDecision(
        strategy, instrument, side, confidence, budget, signal_id,
        available_at or START + timedelta(minutes=15), reference, stop, target,
        PROVENANCE,
    )


def config(**kwargs):
    values = {
        "initial_equity_usdt": 10_000.0,
        "max_participation_rate": 1.0,
        "max_simultaneous_positions": 8,
        "max_instrument_notional_usdt": 20_000.0,
        "max_gross_exposure_usdt": 30_000.0,
        "minimum_free_collateral_usdt": 0.0,
    }
    values.update(kwargs)
    return PortfolioRiskConfig(**values)


class PortfolioPaperReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_multi_instrument_replay_orders_simultaneous_events_deterministically(self):
        bars = [bar(symbol, index, high=131 if index == 2 else 101)
                for index in range(3) for symbol in ("BTCUSDT", "ETHUSDT")]
        decisions = [
            decision("ETHUSDT", 1, confidence=.8, target=110),
            decision("BTCUSDT", 1, confidence=.8, target=110),
        ]
        first = run_portfolio_paper_replay(
            bars, decisions, output_path=self.root / "one", config=config(),
        )
        second = run_portfolio_paper_replay(
            list(reversed(bars)), list(reversed(decisions)),
            output_path=self.root / "two", config=config(),
        )
        self.assertEqual(first.simulation.deterministic_sha256,
                         second.simulation.deterministic_sha256)
        self.assertEqual(first.replay_sha256, second.replay_sha256)
        self.assertEqual(len(first.simulation.trades), 2)
        assessed = [event.instrument_id for event in first.simulation.events
                    if event.event_type == "BATCH_CANDIDATE_ASSESSED"]
        self.assertEqual(assessed[:2], ["BTCUSDT", "ETHUSDT"])
        with (first.report_path / "trade_history.csv").open(encoding="utf-8", newline="") as handle:
            trade_rows = list(csv.DictReader(handle))
        self.assertEqual({row["instrument_id"] for row in trade_rows}, {"BTCUSDT", "ETHUSDT"})
        self.assertEqual(first.simulation.ledger.reconcile({})["cash_delta"], 0)
        self.assertEqual(
            {path.name: path.read_bytes() for path in first.report_path.iterdir()},
            {path.name: path.read_bytes() for path in second.report_path.iterdir()},
        )
        manifest = json.loads((first.report_path / "manifest.json").read_text())
        self.assertEqual(manifest["replay"]["schema_version"], "athena.shared_account_paper_replay.v1")
        self.assertEqual(manifest["replay"]["portfolio_configuration"]["candle_minutes"], 15)
        self.assertIn("replay_event_history.jsonl", manifest["files_sha256"])
        for name, digest in manifest["files_sha256"].items():
            self.assertEqual(hashlib.sha256((first.report_path / name).read_bytes()).hexdigest(), digest)
        timeline = [json.loads(line) for line in
                    (first.report_path / "replay_event_history.jsonl").read_text().splitlines()]
        available = next(i for i, row in enumerate(timeline) if row["event_type"] == "SIGNAL_AVAILABLE")
        opened = next(i for i, row in enumerate(timeline)
                      if row["event_type"] == "MARKET_CANDLE_OPEN"
                      and row["timestamp"] == "2025-01-01T00:15:00+00:00")
        self.assertLess(available, opened)

    def test_confidence_priority_and_rejection_are_shared_account_deterministic(self):
        bars = [bar(symbol, index) for index in range(3) for symbol in ("BTCUSDT", "ETHUSDT")]
        result = run_portfolio_paper_replay(
            bars,
            [decision("ETHUSDT", 2, confidence=.7), decision("BTCUSDT", 1, confidence=.9)],
            output_path=self.root / "limited",
            config=config(max_simultaneous_positions=1),
        )
        self.assertEqual(len(result.simulation.rejections), 1)
        self.assertEqual(result.simulation.rejections[0].instrument_id, "ETHUSDT")
        self.assertEqual(result.simulation.rejections[0].reason, "MAX_POSITIONS_REACHED")

    def test_partial_fill_fees_and_funding_are_exported(self):
        bars = [bar("BTCUSDT", index, volume=10.0) for index in range(5)]
        result = run_portfolio_paper_replay(
            bars, [decision("BTCUSDT", 1, stop=50, target=200)],
            output_path=self.root / "partial",
            config=config(max_participation_rate=.1, funding_rate_per_8h=.08),
        )
        with (result.report_path / "fills.csv").open(encoding="utf-8", newline="") as handle:
            fills = list(csv.DictReader(handle))
        entries = [row for row in fills if row["event_type"] == "ENTRY_FILL"]
        self.assertGreaterEqual(len(entries), 2)
        self.assertTrue(any(row["fee_usdt"] for row in entries))
        with (result.report_path / "cash_ledger.csv").open(encoding="utf-8", newline="") as handle:
            journal = list(csv.DictReader(handle))
        self.assertTrue(any(row["entry_type"] == "FUNDING" for row in journal))

    def test_gap_duplicate_missing_execution_and_wrong_reference_fail_closed(self):
        good_bars = [bar("BTCUSDT", index) for index in range(3)]
        good_decisions = [decision("BTCUSDT", 1)]
        with self.assertRaisesRegex(PaperReplayError, "market-data gap"):
            validate_replay_inputs([good_bars[0], good_bars[2]], good_decisions)
        failed_report = self.root / "gap-failure"
        with self.assertRaisesRegex(PaperReplayError, "market-data gap"):
            run_portfolio_paper_replay(
                [good_bars[0], good_bars[2]], good_decisions,
                output_path=failed_report,
            )
        self.assertFalse(failed_report.exists())
        with self.assertRaisesRegex(PaperReplayError, "duplicate market event"):
            validate_replay_inputs(good_bars + [good_bars[0]], good_decisions)
        with self.assertRaisesRegex(PaperReplayError, "next-candle execution"):
            validate_replay_inputs(good_bars[:1], good_decisions)
        with self.assertRaisesRegex(PaperReplayError, "reference price"):
            validate_replay_inputs(good_bars, [decision("BTCUSDT", 1, reference=99)])
        with self.assertRaisesRegex(PaperReplayError, "duplicate signal identity"):
            validate_replay_inputs(good_bars, good_decisions * 2)

    def test_gap_aware_flat_account_continues_same_ledger_and_records_gap(self):
        bars = [bar("BTCUSDT", index) for index in (0, 1, 98, 99, 100)]
        decisions = [decision(
            "BTCUSDT", 7, available_at=START + timedelta(minutes=99 * 15),
        )]
        one = run_portfolio_paper_replay(
            bars, decisions, output_path=self.root / "gap-aware-one",
            config=config(), gap_policy=MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1,
        )
        two = run_portfolio_paper_replay(
            list(reversed(bars)), decisions,
            output_path=self.root / "gap-aware-two", config=config(),
            gap_policy=MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1,
        )
        gap_events = [event for event in one.simulation.events
                      if event.event_type == "MARKET_DATA_GAP"]
        self.assertEqual(len(gap_events), 1)
        self.assertEqual(gap_events[0].timestamp, bars[2].candle.timestamp)
        self.assertIn("missing_intervals=96", gap_events[0].detail)
        self.assertIn("synthetic_candles=0", gap_events[0].detail)
        self.assertTrue(any(event.event_type == "ENTRY_FILL" and event.signal_id == 7
                            for event in one.simulation.events))
        marks = {position.position_id: position.mark_price
                 for position in one.simulation.final_snapshot.positions}
        self.assertEqual(one.simulation.ledger.reconcile(marks)["cash_delta"], 0)
        self.assertEqual(one.simulation.deterministic_sha256,
                         two.simulation.deterministic_sha256)
        self.assertEqual(one.replay_sha256, two.replay_sha256)
        manifest = json.loads((one.report_path / "manifest.json").read_text())
        self.assertEqual(
            manifest["replay"]["market_gap_policy"],
            MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1.value,
        )
        self.assertEqual(
            manifest["replay"]["market_gap_policy_status"],
            "PROPOSED_NOT_AUTHORIZED_FOR_HISTORICAL_USE",
        )
        timeline = [json.loads(line) for line in
                    (one.report_path / "replay_event_history.jsonl").read_text().splitlines()]
        recorded = [row for row in timeline if row["event_type"] == "MARKET_DATA_GAP"]
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0]["timestamp"], bars[2].candle.timestamp.isoformat())

    def test_gap_signal_audit_uses_hash_pinned_readiness_without_outcomes(self):
        path = self.root / "gap-evidence.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(("signal_id", "timestamp", "available_at", "gap_id",
                             "ensemble_selected", "feature_readiness", "regime_allowed",
                             "forward_outcomes"))
            writer.writerow((1, "2025-01-01T00:00:00Z", "2025-01-01T00:15:00Z", 1,
                             "true", json.dumps({"atr": True, "regime_known": True}),
                             "true", "not-json"))
            writer.writerow((2, "2025-01-01T00:00:00Z", "2025-01-01T00:15:00Z", 1,
                             "false", json.dumps({"atr": False, "regime_known": False}),
                             "false", "not-json"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        evidence = _gap_signal_evidence(path, digest)
        self.assertEqual(evidence["gap_tagged_rows"], 2)
        self.assertEqual(evidence["ensemble_selected_gap_rows"], 1)
        self.assertEqual(evidence["selected_gap_rows_feature_ready"], 1)
        self.assertEqual(evidence["selected_gap_rows_regime_allowed"], 1)
        self.assertEqual(evidence["selected_gap_signal_records"][0]["signal_id"], 1)
        self.assertEqual(evidence["selected_gap_signal_records"][0]["gap_id"], 1)
        self.assertFalse(evidence["stale_volume_after_gap_field_present"])
        self.assertFalse(evidence["forward_outcomes_accessed"])
        with self.assertRaisesRegex(PaperReplayError, "changed after frozen input admission"):
            _gap_signal_evidence(path, "0" * 64)

    def test_gap_aware_rejects_open_position_before_gap_without_publishing(self):
        bars = [bar("BTCUSDT", index) for index in (0, 1, 2, 5, 6)]
        output = self.root / "open-position-gap"
        with self.assertRaisesRegex(ValueError, "account has positions, orders, or reservations"):
            run_portfolio_paper_replay(
                bars, [decision("BTCUSDT", 2)], output_path=output,
                config=config(), gap_policy=MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1,
            )
        self.assertFalse(output.exists())

    def test_gap_aware_rejects_outstanding_order_at_gap(self):
        # The order is reserved at index 1 and the next observed open is after
        # the gap, so it has not had an execution opportunity before the gap.
        bars = [bar("BTCUSDT", index) for index in (0, 1, 5, 6)]
        output = self.root / "pending-order-gap"
        with self.assertRaisesRegex(ValueError, "account has positions, orders, or reservations"):
            run_portfolio_paper_replay(
                bars, [decision("BTCUSDT", 3)], output_path=output,
                config=config(), gap_policy=MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1,
            )
        self.assertFalse(output.exists())

    def test_signal_with_missing_open_inside_gap_is_recorded_as_rejected_not_delayed(self):
        bars = [bar("BTCUSDT", index) for index in (0, 1, 5, 6)]
        missing_open_decision = decision(
            "BTCUSDT", 4, available_at=START + timedelta(minutes=30),
        )
        outcome = run_portfolio_paper_replay(
            bars, [missing_open_decision], output_path=self.root / "gap-signal",
            config=config(), gap_policy=MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1,
        )
        rejection = next(row for row in outcome.simulation.rejections
                         if row.signal_id == 4)
        self.assertEqual(rejection.reason, "NO_EXECUTION_CANDLE")
        self.assertIn("exact next-candle open is absent", rejection.detail)
        self.assertFalse(any(event.event_type == "ENTRY_RESERVED"
                             and event.signal_id == 4
                             for event in outcome.simulation.events))

    def test_signal_availability_cannot_be_shifted_or_run_before_source_close(self):
        bars = [bar("BTCUSDT", index) for index in range(3)]
        with self.assertRaisesRegex(PaperReplayError, "source candle"):
            validate_replay_inputs(bars, [decision(
                "BTCUSDT", 1, available_at=START,
            )])
        with self.assertRaisesRegex(PaperReplayError, "source candle"):
            validate_replay_inputs(bars, [decision(
                "BTCUSDT", 1, available_at=START + timedelta(minutes=20),
            )])

    def test_liquidation_uses_canonical_engine_and_report_preserves_safety_state(self):
        bars = [bar("BTCUSDT", index, open_price=20, high=21, low=19, close=20,
                    volume=10_000) if index >= 2 else bar("BTCUSDT", index, volume=10_000)
                for index in range(40)]
        result = run_portfolio_paper_replay(
            bars, [decision("BTCUSDT", 1, budget=50, stop=1, target=1000)],
            output_path=self.root / "liquidation",
            config=config(initial_equity_usdt=1000, max_entry_risk_usdt=50,
                   max_aggregate_stop_risk_usdt=950, max_gross_exposure_usdt=20_000,
                   max_instrument_notional_usdt=20_000, leverage=2, max_leverage=2,
                   maintenance_margin_rate=.5, funding_rate_per_8h=100),
        )
        self.assertTrue(any(event.event_type == "LIQUIDATION_FILL"
                            for event in result.simulation.events))
        summary = json.loads((result.report_path / "summary.json").read_text())
        self.assertEqual(summary["safety_state"], "PERMANENTLY_HALTED")

    def test_report_collision_and_invalid_config_never_publish_complete_output(self):
        bars = [bar("BTCUSDT", index) for index in range(3)]
        out = self.root / "existing"
        out.mkdir()
        (out / "marker").write_text("leave intact")
        with self.assertRaises(PortfolioCliError):
            run_portfolio_paper_replay(bars, [decision("BTCUSDT", 1)], output_path=out)
        self.assertTrue((out / "marker").exists())
        invalid_output = self.root / "invalid-config"
        with self.assertRaises(ValueError):
            run_portfolio_paper_replay(
                bars, [decision("BTCUSDT", 1)], output_path=invalid_output,
                config=config(leverage=4, max_leverage=3),
            )
        self.assertFalse(invalid_output.exists())

    def test_interrupted_publication_stays_hidden_and_is_not_auto_recovered(self):
        bars = [bar("BTCUSDT", index) for index in range(3)]
        output = self.root / "interrupted"
        with patch("crypto_bot.portfolio_cli.os.rename", side_effect=OSError("synthetic crash")):
            with self.assertRaises(OSError):
                run_portfolio_paper_replay(
                    bars, [decision("BTCUSDT", 1)], output_path=output,
                )
        self.assertFalse(output.exists())
        staging = list(self.root.glob(".interrupted.staging-*"))
        self.assertEqual(len(staging), 1)
        self.assertTrue((staging[0] / "manifest.json").exists())
        with self.assertRaisesRegex(PortfolioCliError, "inspect before retry"):
            run_portfolio_paper_replay(
                bars, [decision("BTCUSDT", 1)], output_path=output,
            )
        self.assertFalse(output.exists())

    def test_cli_help_is_available_without_loading_market_data(self):
        import subprocess
        import sys
        completed = subprocess.run(
            [sys.executable, "-m", "crypto_bot.portfolio_paper_replay", "--help"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("--input-manifest", completed.stdout)

    def test_signed_synthetic_replay_executes_and_publishes_completed_trade(self):
        """End-to-end synthetic readiness, authorization, fill, exit, and report."""
        signal_path = self.root / "trade-signals.csv"
        metadata_path = self.root / "trade-metadata.json"
        candle_path = self.root / "trade-candles.csv"
        manifest_path = self.root / "trade-input-manifest.json"
        signal_path.write_text(
            "signal_id,timestamp,available_at,strategy,direction,confidence,ensemble_selected,reference_price,stop_price,take_profit,forward_outcomes\n"
            '1,2025-01-01T00:00:00Z,2025-01-01T00:15:00Z,synthetic,long,0.8,true,100,90,130,"{}"\n',
            encoding="utf-8",
        )
        candles = [
            ("2025-01-01T00:00:00Z", 100, 101, 99, 100, 1000),
            ("2025-01-01T00:15:00Z", 100, 101, 99, 100, 1000),
            ("2025-01-01T00:30:00Z", 100, 132, 99, 130, 1000),
            ("2025-01-01T00:45:00Z", 130, 131, 129, 130, 1000),
        ]
        candle_path.write_text(
            "timestamp,open,high,low,close,volume\n" + "".join(
                f"{stamp},{open_},{high},{low},{close},{volume}\n"
                for stamp, open_, high, low, close, volume in candles
            ),
            encoding="utf-8",
        )
        metadata_path.write_text(json.dumps({"signals": 1, "candles": len(candles)}), encoding="utf-8")
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps({
            "schema_version": "athena.frozen-signal-input-manifest.v1",
            "signal_schema_version": "athena.frozen_signal_csv.v1",
            "metadata_schema_version": "athena.frozen-signal-capture-metadata.v1",
            "candle_schema_version": "athena.ohlcv.csv.v1",
            "candle_interval_minutes": 15,
            "signals_sha256": sha(signal_path), "metadata_sha256": sha(metadata_path),
            "candles_sha256": sha(candle_path),
        }), encoding="utf-8")

        from evaluation_readiness_fixtures import write_signed_gate
        from crypto_bot import evaluation_readiness
        output_path = self.root / "signed-completed-trade"
        gate = write_signed_gate(
            self.root, signal_path=signal_path, metadata_path=metadata_path,
            candles_path=candle_path, input_manifest_path=manifest_path,
            output_path=output_path,
        )
        source_before = {path: path.read_bytes() for path in
                         (signal_path, metadata_path, candle_path, manifest_path)}
        with (ScopedEnvironment({
                 evaluation_readiness.TRUST_HASH_ENV: gate["trust_hash"],
                 evaluation_readiness.AUTHORIZATION_LEDGER_ENV: str(gate["authorization_ledger"]),
                 "ATHENA_RESTRICTED_VM_VERIFIED": "1",
                 "ATHENA_RESTRICTED_VM_IMAGE_DIGEST": "sha256:" + "1" * 64,
                 "ATHENA_RESTRICTED_VM_INSTANCE_ID": "synthetic-vm-01",
             }),
             patch.object(evaluation_readiness, "_source_state",
                          return_value=(gate["request"]["source_commit"], False)),
             patch.object(evaluation_readiness.sys, "platform", "linux"),
             patch.object(evaluation_readiness, "FROZEN_INPUT_HASHES", {
                 "signals": sha(signal_path), "metadata": sha(metadata_path),
                 "candles": sha(candle_path),
             })):
            outcome = replay_frozen_signal_files(
                signal_csv_path=signal_path, metadata_path=metadata_path,
                candle_csv_path=candle_path, input_manifest_path=manifest_path,
                output_path=output_path,
                readiness_request_path=gate["request_path"],
                gate_evidence_path=gate["evidence_path"], trust_bundle_path=gate["trust_path"],
            )

        self.assertEqual(len(outcome.simulation.trades), 1)
        self.assertGreater(abs(outcome.simulation.trades[0].net_pnl), 0)
        self.assertEqual(source_before, {path: path.read_bytes() for path in source_before})
        self.assertTrue((outcome.report_path / "manifest.json").is_file())
        self.assertEqual(len(list(gate["authorization_ledger"].glob("*.consumed.json"))), 1)
        report = json.loads((outcome.report_path / "manifest.json").read_text())
        self.assertEqual(report["replay"]["context"]["evaluation_readiness"]["status"], "READY")
        self.assertEqual(report["replay"]["context"]["selected_signal_count"], 1)
        for name, digest in report["files_sha256"].items():
            self.assertEqual(hashlib.sha256((outcome.report_path / name).read_bytes()).hexdigest(), digest)
        artifact_dir = os.environ.get("ATHENA_SYNTHETIC_ACCEPTANCE_ARTIFACT_DIR")
        if artifact_dir:
            artifact_root = Path(artifact_dir)
            artifact_root.mkdir(parents=True, exist_ok=True)
            input_dir = artifact_root / "synthetic_inputs"
            input_dir.mkdir()
            for source in (signal_path, metadata_path, candle_path, manifest_path):
                shutil.copyfile(source, input_dir / source.name)
            shutil.copytree(outcome.report_path, artifact_root / "completed_trade_report")
            (artifact_root / "SYNTHETIC_ONLY.txt").write_text(
                "Synthetic acceptance artifacts only. Ephemeral signing keys, trust bundles, "
                "attestations, and authorization ledgers are intentionally excluded. "
                "No real infrastructure or governance approval is represented.\n",
                encoding="utf-8",
            )

    def test_frozen_input_integration_verifies_hashes_and_preserves_source_bytes(self):
        signal_path = self.root / "signals.csv"
        metadata_path = self.root / "metadata.json"
        candle_path = self.root / "candles.csv"
        manifest_path = self.root / "input_manifest.json"
        signal_path.write_text(
            "signal_id,timestamp,available_at,strategy,direction,confidence,ensemble_selected,reference_price,stop_price,take_profit,forward_outcomes\n"
            '1,2025-01-01T00:00:00Z,2025-01-01T00:15:00Z,synthetic,long,0.8,true,100,90,130,"{}"\n',
            encoding="utf-8",
        )
        candle_rows = [
            {"timestamp": f"2025-01-01T00:{minute:02d}:00Z", "open": "100",
             "high": "101", "low": "99", "close": "100", "volume": "1000"}
            for minute in (0, 15, 30)
        ]
        candle_path.write_text(
            "timestamp,open,high,low,close,volume\n" + "".join(
                ",".join(row[key] for key in ("timestamp", "open", "high", "low", "close", "volume")) + "\n"
                for row in candle_rows
            ), encoding="utf-8",
        )
        metadata_path.write_text(json.dumps({"signals": 1, "candles": 3}), encoding="utf-8")
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps({
            "schema_version": "athena.frozen-signal-input-manifest.v1",
            "signal_schema_version": "athena.frozen_signal_csv.v1",
            "metadata_schema_version": "athena.frozen-signal-capture-metadata.v1",
            "candle_schema_version": "athena.ohlcv.csv.v1",
            "candle_interval_minutes": 15,
            "signals_sha256": sha(signal_path), "metadata_sha256": sha(metadata_path),
            "candles_sha256": sha(candle_path),
        }), encoding="utf-8")
        from evaluation_readiness_fixtures import write_signed_gate
        from crypto_bot import evaluation_readiness
        output_path = self.root / "frozen-replay"
        gate = write_signed_gate(
            self.root, signal_path=signal_path, metadata_path=metadata_path,
            candles_path=candle_path, input_manifest_path=manifest_path,
            output_path=output_path,
        )
        originals = {path: path.read_bytes() for path in
                     (signal_path, metadata_path, candle_path, manifest_path)}
        with (ScopedEnvironment({
                 evaluation_readiness.TRUST_HASH_ENV: gate["trust_hash"],
                 evaluation_readiness.AUTHORIZATION_LEDGER_ENV: str(gate["authorization_ledger"]),
                 "ATHENA_RESTRICTED_VM_VERIFIED": "1",
                 "ATHENA_RESTRICTED_VM_IMAGE_DIGEST": "sha256:" + "1" * 64,
                 "ATHENA_RESTRICTED_VM_INSTANCE_ID": "synthetic-vm-01",
             }),
             patch.object(evaluation_readiness, "_source_state",
                          return_value=(gate["request"]["source_commit"], False)),
             patch.object(evaluation_readiness.sys, "platform", "linux"),
             patch.object(evaluation_readiness, "FROZEN_INPUT_HASHES", {
                 "signals": sha(signal_path), "metadata": sha(metadata_path),
                 "candles": sha(candle_path),
             })):
            outcome = replay_frozen_signal_files(
                signal_csv_path=signal_path, metadata_path=metadata_path,
                candle_csv_path=candle_path, input_manifest_path=manifest_path,
                output_path=output_path,
                readiness_request_path=gate["request_path"],
                gate_evidence_path=gate["evidence_path"], trust_bundle_path=gate["trust_path"],
            )
        self.assertEqual(len(outcome.simulation.trades), 0)
        self.assertEqual(originals, {path: path.read_bytes() for path in originals})
        manifest = json.loads((outcome.report_path / "manifest.json").read_text())
        self.assertEqual(manifest["replay"]["context"]["selected_signal_count"], 1)
        self.assertEqual(manifest["replay"]["context"]["evaluation_readiness"]["status"], "READY")
        self.assertEqual(manifest["replay"]["context"]["ingestion_manifest"]["inputs"]["signals"]["sha256"], sha(signal_path))
        self.assertEqual(len(list(gate["authorization_ledger"].glob("*.consumed.json"))), 1)

        # A manifest replacement after the gate read must be caught before any
        # portfolio evaluation, even when its semantic JSON values are equal.
        race_output = self.root / "manifest-race"
        race_gate = write_signed_gate(
            self.root, signal_path=signal_path, metadata_path=metadata_path,
            candles_path=candle_path, input_manifest_path=manifest_path,
            output_path=race_output,
        )
        from crypto_bot import evaluation_readiness
        original_check = evaluation_readiness.check_readiness
        original_manifest = manifest_path.read_bytes()

        def verify_then_replace(**kwargs):
            result = original_check(**kwargs)
            manifest_path.write_text(json.dumps(json.loads(original_manifest), indent=2), encoding="utf-8")
            return result

        with (ScopedEnvironment({
                 evaluation_readiness.TRUST_HASH_ENV: race_gate["trust_hash"],
                 evaluation_readiness.AUTHORIZATION_LEDGER_ENV: str(race_gate["authorization_ledger"]),
                 "ATHENA_RESTRICTED_VM_VERIFIED": "1",
                 "ATHENA_RESTRICTED_VM_IMAGE_DIGEST": "sha256:" + "1" * 64,
                 "ATHENA_RESTRICTED_VM_INSTANCE_ID": "synthetic-vm-01",
             }),
             patch.object(evaluation_readiness, "check_readiness", side_effect=verify_then_replace),
             patch.object(evaluation_readiness, "_source_state",
                          return_value=(race_gate["request"]["source_commit"], False)),
             patch.object(evaluation_readiness.sys, "platform", "linux"),
             patch.object(evaluation_readiness, "FROZEN_INPUT_HASHES", {
                 "signals": sha(signal_path), "metadata": sha(metadata_path),
                 "candles": sha(candle_path),
             }),
             self.assertRaises(PaperReplayError)):
            replay_frozen_signal_files(
                signal_csv_path=signal_path, metadata_path=metadata_path,
                candle_csv_path=candle_path, input_manifest_path=manifest_path,
                output_path=race_output,
                readiness_request_path=race_gate["request_path"],
                gate_evidence_path=race_gate["evidence_path"], trust_bundle_path=race_gate["trust_path"],
            )
        manifest_path.write_bytes(original_manifest)
        self.assertFalse(race_output.exists())
        failed_output = self.root / "hash-mismatch"
        failed_gate = write_signed_gate(
            self.root, signal_path=signal_path, metadata_path=metadata_path,
            candles_path=candle_path, input_manifest_path=manifest_path,
            output_path=failed_output,
        )
        signal_path.write_text("damaged after commitment", encoding="utf-8")
        with ScopedEnvironment({evaluation_readiness.TRUST_HASH_ENV: failed_gate["trust_hash"]}), \
             self.assertRaises(PaperReplayError):
            replay_frozen_signal_files(
                signal_csv_path=signal_path, metadata_path=metadata_path,
                candle_csv_path=candle_path, input_manifest_path=manifest_path,
                output_path=failed_output,
                readiness_request_path=failed_gate["request_path"],
                gate_evidence_path=failed_gate["evidence_path"],
                trust_bundle_path=failed_gate["trust_path"],
            )
        self.assertFalse(failed_output.exists())


if __name__ == "__main__":
    unittest.main()
