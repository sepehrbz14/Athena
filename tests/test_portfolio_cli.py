"""Synthetic end-to-end coverage for the separate portfolio reporting CLI."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import jsonschema

from crypto_bot.portfolio_cli import (
    INPUT_SCHEMA, PortfolioCliError, run_portfolio_cli,
)


def fixture_input() -> dict:
    start = "2025-01-01T00:00:00+00:00"
    return {
        "schema_version": INPUT_SCHEMA,
        "configuration": {
            "initial_equity_usdt": 10000,
            "max_participation_rate": 1,
            "max_instrument_notional_usdt": 20000,
            "max_gross_exposure_usdt": 30000,
        },
        "bars": [
            {"instrument_id": "BTCUSDT", "timestamp": start,
             "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1000},
            {"instrument_id": "BTCUSDT", "timestamp": "2025-01-01T00:15:00+00:00",
             "open": 100, "high": 121, "low": 99, "close": 120, "volume": 1000},
            {"instrument_id": "BTCUSDT", "timestamp": "2025-01-01T00:30:00+00:00",
             "open": 120, "high": 121, "low": 119, "close": 120, "volume": 1000},
        ],
        "decisions": [{
            "strategy_id": "synthetic", "instrument_id": "BTCUSDT",
            "direction": "long", "confidence": 0.9, "risk_budget_usdt": 100,
            "signal_id": "fixture-1", "available_at": "2025-01-01T00:15:00+00:00",
            "reference_price": 100, "stop_price": 90, "take_profit": 110,
            "provenance": {"origin": "synthetic_test", "artifact_sha256": "a" * 64,
                            "schema_version": "test.v1"},
        }],
    }


class PortfolioCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input_path = self.root / "input.json"
        self.input_path.write_text(json.dumps(fixture_input()), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_publishes_reconciled_report_and_expected_artifacts(self):
        output = run_portfolio_cli(self.input_path, self.root / "report")
        expected = {
            "summary.json", "trade_history.csv", "cash_ledger.csv",
            "account_history.csv", "event_history.jsonl", "rejections.csv",
            "orders.csv", "fills.csv", "position_history.csv",
            "instrument_metrics.json", "manifest.json",
        }
        self.assertEqual({path.name for path in output.iterdir()}, expected)
        summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["trade_count"], 1)
        self.assertEqual(summary["ledger_reconciliation"]["cash_delta"], 0)
        self.assertEqual(summary["ledger_reconciliation"]["equity_delta"], 0)
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        for name, digest in manifest["files_sha256"].items():
            self.assertEqual(hashlib.sha256((output / name).read_bytes()).hexdigest(), digest)

    def test_repeated_runs_have_identical_report_bytes(self):
        first = run_portfolio_cli(self.input_path, self.root / "first")
        second = run_portfolio_cli(self.input_path, self.root / "second")
        self.assertEqual(
            {p.name: p.read_bytes() for p in first.iterdir()},
            {p.name: p.read_bytes() for p in second.iterdir()},
        )

    def test_fill_slippage_is_per_fill_and_reconciles_to_trade_total(self):
        output = run_portfolio_cli(self.input_path, self.root / "slippage-report")
        import csv
        with (output / "fills.csv").open(newline="", encoding="utf-8") as stream:
            fills = list(csv.DictReader(stream))
        with (output / "trade_history.csv").open(newline="", encoding="utf-8") as stream:
            trades = list(csv.DictReader(stream))
        entry = next(row for row in fills if row["event_type"] == "ENTRY_FILL")
        exit_fill = next(row for row in fills if row["event_type"] == "POSITION_CLOSED")
        per_fill = [
            abs(float(row["fill_price"]) - float(row["raw_price"])) * float(row["quantity"])
            for row in (entry, exit_fill)
        ]
        self.assertAlmostEqual(float(entry["slippage_usdt"]), per_fill[0], places=10)
        self.assertAlmostEqual(float(exit_fill["slippage_usdt"]), per_fill[1], places=10)
        self.assertAlmostEqual(sum(per_fill), float(trades[0]["slippage_cost"]), places=10)
        self.assertAlmostEqual(
            float(exit_fill["slippage_usdt"]), per_fill[1], places=10,
        )  # exit row contains no entry cost to double-count

    def test_existing_output_is_never_overwritten(self):
        output = self.root / "prior"
        output.mkdir()
        marker = output / "preserve.txt"
        marker.write_text("frozen", encoding="utf-8")
        with self.assertRaises(PortfolioCliError):
            run_portfolio_cli(self.input_path, output)
        self.assertEqual(marker.read_text(encoding="utf-8"), "frozen")

    def test_future_outcome_fields_are_rejected(self):
        value = fixture_input()
        value["forward_outcomes"] = []
        self.input_path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(PortfolioCliError):
            run_portfolio_cli(self.input_path, self.root / "report")

    def test_unknown_nested_decision_fields_are_rejected(self):
        value = fixture_input()
        value["decisions"][0]["override_margin"] = True
        self.input_path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(PortfolioCliError):
            run_portfolio_cli(self.input_path, self.root / "report")

    def test_duplicate_json_keys_are_rejected(self):
        self.input_path.write_text('{"schema_version":"x","schema_version":"y"}', encoding="utf-8")
        with self.assertRaises(PortfolioCliError):
            run_portfolio_cli(self.input_path, self.root / "report")

    def test_module_cli_publishes_to_explicit_destination(self):
        completed = subprocess.run(
            [sys.executable, "-m", "crypto_bot.portfolio_cli",
             "--input", str(self.input_path), "--output", str(self.root / "cli-report")],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((self.root / "cli-report" / "manifest.json").is_file())

    def test_published_input_schema_matches_runtime_contract(self):
        schema_path = Path(__file__).parents[1] / "schemas" / "portfolio_run_input.v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(
            schema, format_checker=jsonschema.FormatChecker(),
        )
        self.assertEqual(list(validator.iter_errors(fixture_input())), [])
        invalid = fixture_input()
        invalid["forward_outcomes"] = []
        self.assertTrue(list(validator.iter_errors(invalid)))


if __name__ == "__main__":
    unittest.main()
