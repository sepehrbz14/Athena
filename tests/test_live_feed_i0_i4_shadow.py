from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from crypto_bot.intelligence import (
    AssessmentState, ComponentRegistration, EvidenceQualification, FeedQuality,
    FeedToI0I4ShadowBridge, PortfolioContextInput, ShadowOutcomeJournal,
    build_research_i0_orchestrator, build_session_manifest, replay_accepted_capture,
    run_live_shadow, validate_capture_chain,
)
from crypto_bot.intelligence.live_feed_shadow import _canonical
from crypto_bot.market_data_feed import AppendOnlyCapture, FeedEvent
from crypto_bot.models import Candle
from crypto_bot.portfolio_simulator import (
    PortfolioRiskConfig, PortfolioSafetyState, PortfolioSnapshot,
)

UTC = timezone.utc
OPEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
NOW = OPEN + timedelta(minutes=15, milliseconds=120)
HASH = "a" * 64
INSTRUMENT = "BINANCE_USDM:BTCUSDT:PERPETUAL"


def feed_event(opened: datetime = OPEN, *, offset_ms: float = 100.0,
               receipt_delay_ms: float = 100.0, completed: bool = True,
               instrument: str = "BTCUSDT", interval: str = "15m") -> FeedEvent:
    close = opened + timedelta(minutes=15)
    receipt = close + timedelta(milliseconds=receipt_delay_ms)
    event_time = receipt - timedelta(milliseconds=offset_ms)
    base = 50_000.0 + (opened - OPEN).total_seconds() / 900.0
    return FeedEvent(event_time, opened, close, receipt, instrument, interval,
                     base, base + 10, base - 10, base + 1, 4.0, completed)


def candle_history(event: FeedEvent, count: int = 4) -> tuple[Candle, ...]:
    first = event.candle_open_utc - timedelta(minutes=15 * (count - 1))
    result = []
    for index in range(count):
        price = 50_000.0 + index
        result.append(Candle(first + timedelta(minutes=15 * index), price, price + 8,
                             price - 8, price + 1, 3.0))
    final = result[-1]
    result[-1] = Candle(event.candle_open_utc, event.open, event.high, event.low,
                        event.close, event.volume)
    return tuple(result)


def quality(state: str = "healthy", *, offset: float = 100.0,
            uncertainty: float = 100.0, age: float = 2.0) -> FeedQuality:
    return FeedQuality(state, "synchronized", offset, uncertainty, 20.0, age)


def manifest() -> dict:
    return build_session_manifest(started_at_utc=OPEN, source_kind="prospective_live",
                                  integration_commit="synthetic-test-commit")


class StaticPortfolioProvider:
    def __init__(self, config: PortfolioRiskConfig):
        self.config = config

    def snapshot_at(self, timestamp: datetime) -> PortfolioContextInput:
        snapshot = PortfolioSnapshot(
            timestamp=timestamp, cash_usdt=10_000, equity_usdt=10_000,
            available_collateral_usdt=10_000, used_margin_usdt=0,
            reserved_margin_usdt=0, reserved_collateral_usdt=0,
            gross_exposure_usdt=0, aggregate_stop_risk_usdt=0,
            maintenance_margin_usdt=0, margin_utilization=0,
            initial_margin_utilization=0, safety_state=PortfolioSafetyState.NORMAL,
            liquidation_required=False, leverage=0, drawdown_fraction=0,
            return_fraction=0, positions=(), pending_orders=(),
            recent_rejections=(), risk_config_sha256=self.config.canonical_sha256,
        )
        return PortfolioContextInput(snapshot, self.config)


def registry_for_schema_dir(schema_dir: Path) -> Registry:
    resources = []
    for path in schema_dir.glob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((f"https://athena.local/schemas/{path.name}",
                          Resource.from_contents(schema)))
        if schema.get("$id"):
            resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


class LiveFeedI0I4ShadowTests(unittest.TestCase):
    def _bridge(self, root: Path, *, provider=None, manifest_value=None):
        current = manifest_value or manifest()
        journal = ShadowOutcomeJournal(root, current)
        return (FeedToI0I4ShadowBridge(build_research_i0_orchestrator(), current,
                                       journal, provider), journal, current)

    def test_verified_capture_replay_is_deterministic_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            capture = AppendOnlyCapture(source)
            start = OPEN - timedelta(days=1)
            capture.append("capture_metadata", {
                "venue": "BINANCE_USDM", "instrument": "BTCUSDT", "interval": "15m",
                "prospective_start_utc": start.isoformat().replace("+00:00", "Z"),
                "protocol_url": "https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Kline-Candlestick-Streams",
                "stream_url": "wss://fstream.binance.com/market/ws/btcusdt@kline_15m",
            })
            for index in range(4):
                event = feed_event(OPEN - timedelta(minutes=45) + timedelta(minutes=15 * index))
                candle = event.candle()
                capture.append("candle", {
                    "event": event.to_dict(), "idempotency_key": event.idempotency_key,
                    "canonical_candle": {"timestamp": event.candle_open_utc.isoformat().replace("+00:00", "Z"),
                                         "open": candle.open, "high": candle.high, "low": candle.low,
                                         "close": candle.close, "volume": candle.volume},
                })
            capture.verify()
            samples = []
            for index in range(4):
                sample_at = OPEN - timedelta(minutes=45) + timedelta(minutes=15 * index) \
                    + timedelta(minutes=14)
                samples.append({"measured_at_utc": sample_at.isoformat().replace("+00:00", "Z"),
                                "offset_ms": 100.0, "uncertainty_ms": 100.0, "round_trip_ms": 20.0})
            summary = {
                "schema_version": "athena.live_feed_observation.v1",
                "capture_chain_verified": True,
                "capture_sha256": hashlib.sha256(capture.log_path.read_bytes()).hexdigest(),
                "capture_record_count": capture.record_count,
                "capture_terminal_hash": capture.previous_hash,
                "clock_sync_samples": samples,
            }
            summary_path = root / "source_summary.json"
            summary_path.write_text(json.dumps(summary, sort_keys=True), encoding="utf-8")
            first = replay_accepted_capture(source, summary_path, root / "out1", "synthetic-integration")
            second = replay_accepted_capture(source, summary_path, root / "out2", "synthetic-integration")
            self.assertEqual(4, first["input_candles"])
            self.assertEqual(first["outcome_ids"], second["outcome_ids"])
            self.assertEqual(4, first["unique_outcome_ids"])
            self.assertEqual(4, first["i0_i1_recorded"])
            self.assertEqual(0, first["full_i0_i4_count"])
            self.assertTrue(first["journal_chain_verified"])
            self.assertTrue(first["selected_strategy_id_always_null"])
            self.assertTrue(first["actionable_always_false"])

    def test_accepted_live_capture_replays_through_the_integration_without_reserved_data(self):
        repository = Path(__file__).resolve().parents[1]
        evidence = repository / "reports" / "athena_feed_live_connectivity_acceptance" / "evidence" \
            / "accepted_monitoring_a9b6b08"
        source_root = evidence
        summary_path = evidence / "observation_summary.json"
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "replay"
            result = replay_accepted_capture(source_root, summary_path, output,
                                             "accepted-feed-capture-replay-test")
            self.assertEqual(4, result["input_candles"])
            self.assertEqual(4, result["outcome_count"])
            self.assertEqual(4, result["unique_outcome_ids"])
            self.assertEqual(0, result["full_i0_i4_count"])
            self.assertTrue(result["journal_chain_verified"])
            journal_rows = [json.loads(line) for line in
                            (output / "outcomes" / "capture.jsonl").read_text(encoding="utf-8").splitlines()]
            outcomes = [row["payload"]["outcome"] for row in journal_rows
                        if row["kind"] == "pipeline_outcome"]
            self.assertEqual(4, len(outcomes))
            self.assertTrue(all(item["stage_statuses"]["I2"] == "unavailable" for item in outcomes))
            self.assertTrue(all(item["selected_strategy_id"] is None for item in outcomes))
            self.assertTrue(all(item["actionable"] is False for item in outcomes))

    def test_no_portfolio_snapshot_is_explicitly_unavailable_not_synthesized(self):
        with tempfile.TemporaryDirectory() as temp:
            bridge, journal, current = self._bridge(Path(temp) / "journal")
            event = feed_event()
            outcome = bridge.process(event, candle_history(event), "c" * 64, quality())
            self.assertEqual("unavailable", outcome.status)
            self.assertEqual("portfolio_snapshot_unavailable", outcome.reason_codes[0])
            self.assertEqual(("I0", "completed"), outcome.stage_statuses[0])
            self.assertEqual(("I1", "completed"), outcome.stage_statuses[1])
            self.assertEqual(("I2", "unavailable"), outcome.stage_statuses[2])
            self.assertIsNone(outcome.pipeline_assessment)
            self.assertEqual("abstain", outcome.i1_assessment.status)
            self.assertIsNone(outcome.i1_assessment.selected_strategy_id)
            self.assertFalse(outcome.actionable)
            self.assertTrue(outcome.shadow_only)
            added, _ = journal.record(outcome, processing_duration_ms=1.0)
            self.assertTrue(added)
            added_again, _ = journal.record(outcome, processing_duration_ms=3.0)
            self.assertFalse(added_again)
            self.assertEqual(2, journal.capture.record_count)

    def test_complete_synthetic_pipeline_stays_abstaining_and_schema_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            config = PortfolioRiskConfig()
            bridge, _, _ = self._bridge(Path(temp) / "journal", provider=StaticPortfolioProvider(config))
            event = feed_event()
            outcome = bridge.process(event, candle_history(event, 2881), "d" * 64, quality())
            self.assertEqual("completed", outcome.status)
            self.assertEqual(("I4", "completed"), outcome.stage_statuses[-1])
            self.assertEqual("abstain", outcome.pipeline_assessment.status)
            self.assertIsNone(outcome.selected_strategy_id)
            self.assertFalse(outcome.actionable)
            self.assertTrue(all(item.evidence_qualification is EvidenceQualification.RESEARCH_ONLY
                                for item in outcome.i0_snapshot.assessments))
            schema_dir = Path(__file__).resolve().parents[1] / "schemas"
            schema = json.loads((schema_dir / "athena_live_feed_i0_i4_shadow_outcome.v1.schema.json").read_text())
            validator = Draft202012Validator(schema, registry=registry_for_schema_dir(schema_dir),
                                             format_checker=FormatChecker())
            validator.validate(outcome.to_dict())
            invalid = outcome.to_dict()
            invalid["actionable"] = True
            with self.assertRaises(Exception):
                validator.validate(invalid)
            invalid = outcome.to_dict()
            invalid["i0_snapshot"] = {}
            with self.assertRaises(Exception):
                validator.validate(invalid)

    def test_feed_health_stale_or_degraded_blocks_inference(self):
        with tempfile.TemporaryDirectory() as temp:
            bridge, _, _ = self._bridge(Path(temp) / "journal")
            event = feed_event()
            for value in (quality("stale"), quality("degraded"),
                          quality("healthy", uncertainty=1_001),
                          quality("healthy", offset=2_001)):
                result = bridge.process(event, candle_history(event), "e" * 64, value)
                self.assertEqual("unavailable", result.status)
                self.assertIsNone(result.i0_snapshot)
                self.assertIn("I0", dict(result.stage_statuses))

    def test_unfinished_malformed_mismatched_and_out_of_order_inputs_reject(self):
        with tempfile.TemporaryDirectory() as temp:
            bridge, _, _ = self._bridge(Path(temp) / "journal")
            event = feed_event()
            with self.assertRaisesRegex(ValueError, "completed"):
                bridge.process(replace(event, completed=False), candle_history(event), "f" * 64, quality())
            with self.assertRaisesRegex(ValueError, "instrument"):
                bridge.process(replace(event, instrument="ETHUSDT"), candle_history(event), "f" * 64, quality())
            with self.assertRaisesRegex(ValueError, "latest candle"):
                bridge.process(event, candle_history(feed_event(OPEN - timedelta(minutes=15))), "f" * 64, quality())
            history = candle_history(event, 4)
            duplicate_history = (history[0], history[1], history[1], history[3])
            duplicate = bridge.process(event, duplicate_history, "f" * 64, quality())
            self.assertEqual("candle_history_out_of_order_or_duplicate", duplicate.reason_codes[0])
            invalid_candle = Candle(event.candle_open_utc, event.open, event.high, event.low,
                                    float("nan"), event.volume)
            invalid = bridge.process(event, (invalid_candle,), "f" * 64, quality())
            self.assertEqual("candle_history_values_invalid", invalid.reason_codes[0])
            with self.assertRaises(ValueError):
                FeedEvent(event.event_time_utc, event.candle_open_utc, event.candle_close_utc,
                          event.local_receipt_utc, event.instrument, event.interval,
                          10.0, 9.0, 11.0, 10.0, 1.0, True).candle()

    def test_missing_candle_history_is_never_filled_and_blocks_pipeline(self):
        with tempfile.TemporaryDirectory() as temp:
            bridge, _, _ = self._bridge(Path(temp) / "journal")
            event = feed_event()
            history = candle_history(event, 4)
            gapped = (history[0], history[2], history[3])
            result = bridge.process(event, gapped, "9" * 64,
                                    replace(quality("degraded"), missing_intervals=1))
            self.assertEqual(3, len(gapped))
            self.assertEqual("unavailable", result.status)
            self.assertIsNone(result.i0_snapshot)
            self.assertEqual("candle_history_gap", result.reason_codes[0])

    def test_journal_restart_recovers_one_shot_input_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "journal"
            current = manifest()
            bridge, journal, _ = self._bridge(root, manifest_value=current)
            event = feed_event()
            outcome = bridge.process(event, candle_history(event), "1" * 64, quality())
            self.assertTrue(journal.record(outcome, processing_duration_ms=1.5)[0])
            recovered = ShadowOutcomeJournal(root, current)
            same = FeedToI0I4ShadowBridge(build_research_i0_orchestrator(), current, recovered)
            outcome_again = same.process(event, candle_history(event), "1" * 64, quality())
            added, stored = recovered.record(outcome_again, processing_duration_ms=99.0)
            self.assertFalse(added)
            self.assertEqual(outcome.outcome_id, stored["outcome"]["outcome_id"])
            with self.assertRaisesRegex(ValueError, "changed source"):
                changed = same.process(event, candle_history(event), "2" * 64, quality())
                recovered.record(changed, processing_duration_ms=2.0)

    def test_pipeline_component_failure_is_recorded_and_later_run_recovers(self):
        with tempfile.TemporaryDirectory() as temp:
            config = PortfolioRiskConfig()
            provider = StaticPortfolioProvider(config)
            bridge, _, _ = self._bridge(Path(temp) / "journal", provider=provider)
            registration = bridge.orchestrator._components["btc.volatility"]

            class FailOnce:
                def assess(self, context):
                    raise RuntimeError("synthetic failure")

            bridge.orchestrator._components["btc.volatility"] = replace(registration, component=FailOnce())
            event = feed_event()
            failed_component_result = bridge.process(event, candle_history(event, 2881), "3" * 64, quality())
            self.assertEqual("completed", failed_component_result.status)
            assessment = next(item for item in failed_component_result.i0_snapshot.assessments
                              if item.component_id == "btc.volatility")
            self.assertIs(AssessmentState.UNAVAILABLE, assessment.state)
            self.assertEqual("context_incomplete", failed_component_result.pipeline_assessment.i4_assessment.readiness_state.value)
            bridge.orchestrator._components["btc.volatility"] = registration
            next_event = feed_event(OPEN + timedelta(minutes=15))
            next_history = (*candle_history(event, 2881)[1:], next_event.candle())
            recovered = bridge.process(next_event, next_history, "4" * 64, quality())
            self.assertEqual("completed", recovered.status)
            self.assertNotEqual(failed_component_result.outcome_id, recovered.outcome_id)

    def test_schema_and_manifest_reject_nonfinite_and_unknown_contract_values(self):
        with tempfile.TemporaryDirectory() as temp:
            bridge, _, _ = self._bridge(Path(temp) / "journal")
            event = feed_event()
            outcome = bridge.process(event, candle_history(event), "5" * 64, quality())
            schema_dir = Path(__file__).resolve().parents[1] / "schemas"
            schema = json.loads((schema_dir / "athena_live_feed_i0_i4_shadow_outcome.v1.schema.json").read_text())
            validator = Draft202012Validator(schema, registry=registry_for_schema_dir(schema_dir),
                                             format_checker=FormatChecker())
            validator.validate(outcome.to_dict())
            invalid = outcome.to_dict()
            invalid["feed_quality"]["state"] = "trusted"
            with self.assertRaises(Exception):
                validator.validate(invalid)
            with self.assertRaises(ValueError):
                replace(quality(), clock_uncertainty_ms=float("inf"))
            current = manifest()
            manifest_schema = json.loads((schema_dir / "athena_live_feed_i0_i4_shadow_manifest.v1.schema.json").read_text())
            Draft202012Validator(manifest_schema, format_checker=FormatChecker()).validate(current)
            bad_manifest = dict(current, evidence_qualification="independently_validated")
            with self.assertRaises(Exception):
                Draft202012Validator(manifest_schema, format_checker=FormatChecker()).validate(bad_manifest)

    def test_capture_verification_is_read_only_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "capture"
            capture = AppendOnlyCapture(root)
            capture.append("capture_metadata", {"scope": "synthetic"})
            before = (root / "checkpoint.json").read_bytes()
            rows, _ = validate_capture_chain(root)
            self.assertEqual(1, len(rows))
            self.assertEqual(before, (root / "checkpoint.json").read_bytes())
            with (root / "capture.jsonl").open("ab") as stream:
                stream.write(b"{}\n")
            with self.assertRaises(ValueError):
                validate_capture_chain(root)

    def test_live_runner_refuses_short_acceptance_window(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, "86400"):
                run_live_shadow(Path(temp) / "output", duration_seconds=60,
                                integration_commit="test")


if __name__ == "__main__":
    unittest.main()
