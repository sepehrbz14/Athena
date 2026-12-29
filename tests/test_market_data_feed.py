from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker

from crypto_bot.market_data_feed import (
    AppendOnlyCapture, BinanceUsdM15mFeed, CaptureIntegrityError, FeedConfig, FeedHealthState,
)

UTC = timezone.utc
OPEN = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def message(opened=OPEN, *, completed=True, event_offset_ms=900_001, close_delta_ms=899_999,
            prices=(100.0, 102.0, 99.0, 101.0, 12.5)):
    ms = int(opened.timestamp() * 1000)
    o, h, l, c, v = prices
    return {"e": "kline", "E": ms + event_offset_ms, "s": "BTCUSDT", "k": {
        "t": ms, "T": ms + close_delta_ms, "s": "BTCUSDT", "i": "15m",
        "o": str(o), "h": str(h), "l": str(l), "c": str(c), "v": str(v), "x": completed,
    }}


class MarketFeedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "prospective-capture"
        self.feed = BinanceUsdM15mFeed(FeedConfig(OPEN - timedelta(minutes=15), self.root))

    def test_completed_candle_canonical_record_duplicate_and_health(self):
        msg = message()
        receipt = OPEN + timedelta(minutes=15, seconds=2)
        self.feed.connection_changed(True, receipt)
        self.assertEqual("accepted", self.feed.process_message(msg, receipt))
        self.assertEqual("duplicate", self.feed.process_message(msg, receipt))
        rows = [json.loads(line) for line in (self.root / "capture.jsonl").read_text().splitlines()]
        self.assertIn("raw_event", {row["kind"] for row in rows})
        candle = next(row for row in rows if row["kind"] == "candle")
        self.assertEqual("BTCUSDT", candle["payload"]["event"]["instrument"])
        self.assertEqual("2026-12-01T00:00:00Z", candle["payload"]["canonical_candle"]["timestamp"])
        self.assertEqual("degraded", self.feed.health(receipt).state.value)
        self.assertEqual(1, self.feed.health(receipt).duplicate_count)

    def test_incomplete_candle_is_never_normalized_as_completed(self):
        self.feed.connection_changed(True, OPEN)
        self.assertEqual("incomplete_candle_ignored", self.feed.process_message(
            message(completed=False), OPEN + timedelta(minutes=15, seconds=2)))
        self.assertIsNone(self.feed.last_completed)
        self.assertIs(FeedHealthState.UNAVAILABLE, self.feed.health(OPEN + timedelta(minutes=15, seconds=3)).state)
        self.assertFalse(any(json.loads(line)["kind"] == "candle"
                             for line in (self.root / "capture.jsonl").read_text().splitlines()))

    def test_gap_out_of_order_invalid_values_and_clock_skew_are_recorded(self):
        receipt = OPEN + timedelta(minutes=15, seconds=2)
        self.feed.connection_changed(True, receipt)
        self.assertEqual("accepted", self.feed.process_message(message(), receipt))
        self.assertEqual("accepted", self.feed.process_message(message(OPEN + timedelta(minutes=30),
            event_offset_ms=900_001),
                                                               OPEN + timedelta(minutes=45, seconds=2)))
        self.assertEqual(1, self.feed.missing)
        self.assertEqual("out_of_order", self.feed.process_message(message(OPEN + timedelta(minutes=15),
            event_offset_ms=1_800_001),
                                                                     OPEN + timedelta(minutes=45, seconds=2)))
        self.assertEqual("invalid", self.feed.process_message(message(OPEN + timedelta(minutes=45),
            event_offset_ms=900_001, prices=(100, 98, 99, 101, 1)), OPEN + timedelta(hours=1)))
        self.assertEqual("clock_skew", self.feed.process_message(message(OPEN + timedelta(hours=1),
            event_offset_ms=20_000), OPEN + timedelta(hours=1, minutes=15, seconds=2)))
        self.assertGreaterEqual(self.feed.invalid, 2)
        self.assertGreaterEqual(self.feed.out_of_order, 1)

    def test_restart_recovers_chain_checkpoint_and_idempotency(self):
        self.feed.connection_changed(True, OPEN + timedelta(minutes=15, seconds=2))
        self.feed.process_message(message(), OPEN + timedelta(minutes=15, seconds=2))
        before = self.feed.capture.previous_hash
        restored = BinanceUsdM15mFeed(self.feed.config)
        self.assertEqual(before, restored.capture.previous_hash)
        self.assertEqual(4, restored.capture.record_count)
        self.assertEqual("duplicate", restored.process_message(message(event_offset_ms=903_000), OPEN + timedelta(minutes=15, seconds=3)))
        self.assertTrue(restored.capture.verify())
        self.assertEqual(6, json.loads((self.root / "checkpoint.json").read_text())["record_count"])

    def test_restart_rejects_changed_prospective_capture_identity(self):
        changed = FeedConfig(OPEN, self.root)
        with self.assertRaises(CaptureIntegrityError):
            BinanceUsdM15mFeed(changed)

    def test_connection_loss_and_reconnect_failure_are_observable(self):
        class FakeSocket:
            def close(self):
                self.closed = True

        calls = {"stop": 0}
        def stop():
            calls["stop"] += 1
            return calls["stop"] >= 3
        with patch("websocket.create_connection", side_effect=[RuntimeError("drop"), FakeSocket()]), \
             patch("time.sleep", return_value=None):
            self.feed.run_public(stop)
        health = self.feed.health(OPEN)
        self.assertGreaterEqual(health.reconnection_failure_count, 1)
        self.assertGreaterEqual(health.reconnection_count, 1)
        self.assertGreaterEqual(health.connection_interruption_count, 1)
        self.assertFalse(health.connected)

    def test_corruption_and_partial_tail_fail_closed(self):
        self.feed.process_message(message(), OPEN + timedelta(minutes=15, seconds=2))
        path = self.root / "capture.jsonl"
        content = path.read_bytes()
        path.write_bytes(content.replace(b"BTCUSDT", b"BTCUSDx", 1))
        with self.assertRaises(CaptureIntegrityError):
            AppendOnlyCapture(self.root)
        path.write_bytes(content + b'{"partial":')
        with self.assertRaises(CaptureIntegrityError):
            AppendOnlyCapture(self.root)

    def test_health_distinguishes_unavailable_stale_and_degraded(self):
        self.assertIs(FeedHealthState.UNAVAILABLE, self.feed.health(OPEN).state)
        self.feed.connection_changed(True, OPEN)
        self.feed.process_message(message(), OPEN + timedelta(minutes=15, seconds=2))
        self.assertIs(FeedHealthState.HEALTHY, self.feed.health(OPEN + timedelta(minutes=15, seconds=3)).state)
        self.assertIs(FeedHealthState.STALE, self.feed.health(OPEN + timedelta(hours=1)).state)
        self.feed.process_message(message(event_offset_ms=903_000), OPEN + timedelta(minutes=15, seconds=4))
        self.assertIs(FeedHealthState.DEGRADED, self.feed.health(OPEN + timedelta(minutes=15, seconds=5)).state)
        schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" /
                             "athena_market_feed_health.v1.schema.json").read_text())
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(self.feed.health(
            OPEN + timedelta(minutes=15, seconds=5)).to_dict())


if __name__ == "__main__":
    unittest.main()
