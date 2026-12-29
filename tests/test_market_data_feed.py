from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
from pathlib import Path
import socketserver
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from crypto_bot.market_data_feed import (
    AppendOnlyCapture, BinanceUsdM15mFeed, CaptureIntegrityError, ClockReference,
    FeedConfig, FeedHealthState,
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
        self.feed.set_test_clock_reference(0.0, 10.0, OPEN, 20.0)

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
        self.assertEqual("accepted", self.feed.process_message(message(OPEN + timedelta(hours=1),
            event_offset_ms=900_001), OPEN + timedelta(hours=1, minutes=15, seconds=2)))
        self.assertGreaterEqual(self.feed.invalid, 1)
        self.assertGreaterEqual(self.feed.out_of_order, 1)

    def test_clock_offset_uncertainty_and_network_delay_are_separate(self):
        # A small positive offset can make the raw event timestamp exceed local
        # wall time; clock-corrected event time remains valid.
        self.feed.set_test_clock_reference(15.0, 25.0, OPEN, 50.0)
        self.assertEqual("accepted", self.feed.process_message(message(OPEN + timedelta(minutes=15), event_offset_ms=900_001),
            OPEN + timedelta(minutes=30, milliseconds=2)))
        self.assertAlmostEqual(16.0, self.feed.event_delay_ms, delta=1.0)
        # A long event-to-receipt delay does not affect a synchronized clock offset.
        self.assertEqual("accepted", self.feed.process_message(message(OPEN + timedelta(minutes=30), event_offset_ms=900_001),
            OPEN + timedelta(minutes=45, seconds=20)))
        self.assertGreater(self.feed.event_delay_ms, 10_000)
        self.assertEqual(15.0, self.feed.clock_reference.offset_ms)
        self.feed.set_test_clock_reference(2_500.0, 20.0, OPEN, 40.0)
        self.assertEqual("clock_offset", self.feed.process_message(message(OPEN + timedelta(minutes=15),
            event_offset_ms=900_001), OPEN + timedelta(minutes=30, seconds=2)))
        self.feed.set_test_clock_reference(-1_500.0, 20.0, OPEN, 40.0)
        self.assertEqual("accepted", self.feed.process_message(message(OPEN + timedelta(minutes=45),
            event_offset_ms=900_001), OPEN + timedelta(hours=1, seconds=2)))
        self.feed.set_test_clock_reference(0.0, 1_500.0, OPEN, 3_000.0)
        self.assertIsNone(self.feed.clock_reference)
        self.assertEqual("clock_sync_unavailable", self.feed.process_message(message(OPEN + timedelta(minutes=30),
            event_offset_ms=900_001), OPEN + timedelta(minutes=45, seconds=2)))

    def test_clock_reference_uses_monotonic_rtt_not_wall_clock_elapsed(self):
        sent = OPEN
        received = OPEN - timedelta(seconds=5)  # Simulated wall-clock step backward.
        reference = BinanceUsdM15mFeed.estimate_clock_reference(
            int((OPEN + timedelta(milliseconds=100)).timestamp() * 1000), sent, received, 20.0)
        self.assertAlmostEqual(2_600.0, reference.offset_ms, delta=1.0)
        self.assertGreaterEqual(reference.uncertainty_ms, 2_500.0)

    def test_clock_reference_freshness_uses_monotonic_age_and_rejects_expired_candles(self):
        measured = time.monotonic_ns() - 5_000_000_000
        self.feed.set_test_clock_reference(0.0, 10.0, OPEN, 20.0, measured)
        with patch("crypto_bot.market_data_feed.time.monotonic_ns", return_value=measured + 5_000_000_000):
            self.assertEqual(5.0, self.feed.clock_reference_age_seconds())
            self.assertEqual("accepted", self.feed.process_message(message(), OPEN + timedelta(minutes=15, seconds=2)))
        with patch("crypto_bot.market_data_feed.time.monotonic_ns", return_value=measured + 121_000_000_000):
            self.assertEqual(121.0, self.feed.clock_reference_age_seconds())
            self.assertEqual("clock_sync_stale", self.feed.process_message(
                message(OPEN + timedelta(minutes=15)), OPEN + timedelta(minutes=30, seconds=2)))
            health = self.feed.health(OPEN + timedelta(minutes=30, seconds=2)).to_dict()
        self.assertEqual("stale", health["clock_sync_status"])
        self.assertEqual(121.0, health["clock_reference_age_seconds"])
        candles = [row for row in (self.root / "capture.jsonl").read_text().splitlines()
                   if json.loads(row)["kind"] == "candle"]
        self.assertEqual(1, len(candles))

    def test_completed_candle_close_uses_measured_exchange_clock_offset(self):
        self.feed.set_test_clock_reference(300.0, 10.0, OPEN, 20.0)
        # Exchange close is 00:15:00Z. With the measured exchange clock 300 ms
        # ahead, its local equivalent is 00:14:59.700Z. The actual final event
        # arrives at 00:14:59.800Z, before the raw exchange timestamp but after
        # the correctly converted close boundary.
        receipt = OPEN + timedelta(minutes=15, milliseconds=-200)
        result = self.feed.process_message(message(event_offset_ms=900_100), receipt)
        self.assertEqual("accepted", result)
        candles = [json.loads(line) for line in (self.root / "capture.jsonl").read_text().splitlines()
                   if json.loads(line)["kind"] == "candle"]
        self.assertEqual(1, len(candles))
        self.assertEqual("2026-12-01T00:00:00Z", candles[0]["payload"]["canonical_candle"]["timestamp"])

    def test_completed_candle_close_still_rejects_a_genuinely_future_close(self):
        self.feed.set_test_clock_reference(300.0, 10.0, OPEN, 20.0)
        receipt = OPEN + timedelta(minutes=15, milliseconds=-400)
        self.assertEqual("future_timestamp", self.feed.process_message(
            message(event_offset_ms=899_900), receipt))

    def test_wall_clock_adjustment_does_not_change_monotonic_reference_age(self):
        measured = time.monotonic_ns() - 7_000_000_000
        self.feed.set_test_clock_reference(0.0, 10.0, OPEN, 20.0, measured)
        with patch("crypto_bot.market_data_feed.time.monotonic_ns", return_value=measured + 7_000_000_000):
            age_before_wall_adjustment = self.feed.clock_reference_age_seconds()
            self.feed.health(OPEN - timedelta(days=30))
            age_after_wall_adjustment = self.feed.clock_reference_age_seconds()
            self.feed.health(OPEN + timedelta(days=30))
            age_after_forward_wall_adjustment = self.feed.clock_reference_age_seconds()
        self.assertEqual(7.0, age_before_wall_adjustment)
        self.assertEqual(age_before_wall_adjustment, age_after_wall_adjustment)
        self.assertEqual(age_before_wall_adjustment, age_after_forward_wall_adjustment)

    def test_periodic_clock_refresh_and_recovery_after_failed_refresh(self):
        config = FeedConfig(OPEN - timedelta(minutes=15), self.root / "periodic",
                            clock_reference_max_age_seconds=5.0,
                            clock_refresh_interval_seconds=0.000001)
        feed = BinanceUsdM15mFeed(config)
        sync_calls = {"count": 0}
        def sync():
            sync_calls["count"] += 1
            if sync_calls["count"] == 2:
                raise OSError("synthetic time endpoint failure")
            return ClockReference(0.0, 10.0, OPEN, 20.0, time.monotonic_ns())
        class FakeSocket:
            def recv_data(self):
                return 1, json.dumps(message(completed=False)).encode()
            def close(self):
                return None
        stops = {"count": 0}
        def stop():
            stops["count"] += 1
            return sync_calls["count"] >= 2 and not feed.connected
        feed.run_public(stop, socket_factory=lambda *args, **kwargs: FakeSocket(), clock_sync=sync)
        health = feed.health(OPEN).to_dict()
        self.assertEqual(2, sync_calls["count"])
        self.assertEqual(1, health["clock_sync_failure_count"])
        self.assertEqual("unavailable", health["clock_sync_status"])
        self.assertEqual("clock_sync_failure", health["last_connection_close_classification"])
        self.assertEqual(1, health["connection_interruption_count"])
        self.assertIsNone(feed.clock_reference)

        recovered = feed._refresh_clock_reference(lambda: ClockReference(
            0.0, 10.0, OPEN, 20.0, time.monotonic_ns()))
        self.assertIsNotNone(recovered)
        self.assertEqual("synchronized", feed.clock_sync_status)
        self.assertEqual("accepted", feed.process_message(message(), OPEN + timedelta(minutes=15, seconds=2)))

    def test_successful_periodic_clock_refresh_keeps_connection_synchronized(self):
        config = FeedConfig(OPEN - timedelta(minutes=15), self.root / "periodic-success",
                            clock_reference_max_age_seconds=5.0,
                            clock_refresh_interval_seconds=0.01)
        feed = BinanceUsdM15mFeed(config)
        sync_calls = {"count": 0}

        def sync():
            sync_calls["count"] += 1
            return ClockReference(0.0, 10.0, OPEN, 20.0, time.monotonic_ns())

        class FakeSocket:
            def recv_data(self):
                return 1, json.dumps(message(completed=False)).encode()
            def close(self):
                return None

        def stop():
            return sync_calls["count"] >= 2 and feed.connected

        feed.run_public(stop, socket_factory=lambda *args, **kwargs: FakeSocket(), clock_sync=sync)
        health = feed.health(OPEN).to_dict()
        self.assertEqual(2, sync_calls["count"])
        self.assertEqual(0, health["clock_sync_failure_count"])
        self.assertEqual("synchronized", health["clock_sync_status"])
        self.assertEqual(1, health["intentional_shutdown_count"])
        self.assertEqual(0, health["connection_interruption_count"])

    def test_restart_recovers_chain_checkpoint_and_idempotency(self):
        self.feed.connection_changed(True, OPEN + timedelta(minutes=15, seconds=2))
        self.feed.process_message(message(), OPEN + timedelta(minutes=15, seconds=2))
        before = self.feed.capture.previous_hash
        restored = BinanceUsdM15mFeed(self.feed.config)
        restored.set_test_clock_reference(0.0, 10.0, OPEN, 20.0)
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
        connections = {"count": 0}
        lock = threading.Lock()
        def frame(payload):
            data = payload.encode() if isinstance(payload, str) else payload
            size = len(data)
            if size < 126:
                return bytes([0x81, size]) + data
            return bytes([0x81, 126]) + size.to_bytes(2, "big") + data
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                request = b""
                while b"\r\n\r\n" not in request:
                    request += self.request.recv(4096)
                key = next(line.split(b":", 1)[1].strip() for line in request.split(b"\r\n")
                            if line.lower().startswith(b"sec-websocket-key:"))
                with lock:
                    connections["count"] += 1
                    number = connections["count"]
                if number == 2:
                    # Reject the handshake to exercise a failed reconnect attempt.
                    self.request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
                    return
                accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
                self.request.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                                     b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
                if number == 1:
                    self.request.sendall(frame(json.dumps(message(completed=False))))
                    self.request.sendall(frame(json.dumps(message())))
                    self.request.sendall(frame("not-json"))
                    # Orderly TCP EOF without a WebSocket close frame.
                    self.request.shutdown(socket.SHUT_WR)
                else:
                    if number == 3:
                        # Re-delivery after reconnect must be idempotent.
                        self.request.sendall(frame(json.dumps(message())))
                    self.request.sendall(b"\x88\x02\x03\xe8")
        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True
        server = Server(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        polls = {"n": 0}
        def stop():
            polls["n"] += 1
            return connections["count"] >= 4
        import websocket
        def local_socket_factory(url, timeout):
            return websocket.create_connection(url, timeout=2)
        with patch("time.sleep", return_value=None):
            self.feed.run_public(stop, stream_url=f"ws://127.0.0.1:{server.server_address[1]}/feed",
                                 clock_sync=lambda: self.feed.clock_reference,
                                 socket_factory=local_socket_factory)
        health = self.feed.health(OPEN)
        self.assertGreaterEqual(health.connection_attempt_count, 4)
        self.assertEqual(1, health.successful_reconnection_count)
        self.assertEqual(1, health.failed_connection_attempt_count)
        self.assertEqual(1, health.connection_interruption_count)
        self.assertFalse(health.connected)
        self.assertEqual(4, connections["count"])
        self.assertEqual(1, health.duplicate_count)
        self.assertEqual(1, health.invalid_event_count)
        self.assertEqual(1, health.failed_handshake_count)
        self.assertEqual(1, health.normal_peer_close_count)
        self.assertEqual(1, health.intentional_shutdown_count)
        self.assertEqual(1, health.unexpected_transport_eof_count)
        self.assertEqual("intentional_shutdown", health.last_connection_close_classification)
        self.assertIsNotNone(self.feed.last_completed)

    def test_shutdown_while_retrying_does_not_count_an_interruption(self):
        calls = {"stop": 0, "connect": 0}
        def stop():
            calls["stop"] += 1
            return calls["stop"] >= 2
        def fail_connect(url, timeout):
            calls["connect"] += 1
            raise OSError("synthetic connection refusal")
        with patch("time.sleep", return_value=None):
            self.feed.run_public(stop, socket_factory=fail_connect,
                                 clock_sync=lambda: self.feed.clock_reference)
        health = self.feed.health(OPEN)
        self.assertEqual(1, calls["connect"])
        self.assertEqual(1, health.failed_connection_attempt_count)
        self.assertEqual(0, health.failed_handshake_count)
        self.assertEqual(0, health.connection_interruption_count)
        self.assertEqual(0, health.reconnection_failure_count)
        self.assertFalse(health.connected)

    def test_abnormal_close_code_and_receive_exception_are_classified(self):
        import websocket

        def run_case(frame_bytes):
            class Handler(socketserver.BaseRequestHandler):
                def handle(self):
                    request = b""
                    while b"\r\n\r\n" not in request:
                        request += self.request.recv(4096)
                    key = next(line.split(b":", 1)[1].strip() for line in request.split(b"\r\n")
                               if line.lower().startswith(b"sec-websocket-key:"))
                    accept = base64.b64encode(hashlib.sha1(
                        key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
                    self.request.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                                         b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
                    self.request.sendall(frame_bytes)

            class Server(socketserver.ThreadingTCPServer):
                allow_reuse_address = True
                daemon_threads = True

            server = Server(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            feed = BinanceUsdM15mFeed(FeedConfig(OPEN - timedelta(minutes=15), self.root / "close-case"))
            feed.set_test_clock_reference(0.0, 10.0, OPEN, 20.0)
            with self.subTest(frame=frame_bytes), patch("time.sleep", return_value=None):
                feed.run_public(lambda: False if not feed.connection_attempts else not feed.connected,
                                stream_url=f"ws://127.0.0.1:{server.server_address[1]}/feed",
                                clock_sync=lambda: feed.clock_reference,
                                socket_factory=lambda url, timeout: websocket.create_connection(url, timeout=2))
            server.shutdown()
            server.server_close()
            thread.join(2)
            return feed.health(OPEN)

        empty_close = run_case(b"\x88\x00")  # Valid close frame with no status code.
        self.assertEqual(1, empty_close.normal_peer_close_count)
        self.assertIsNone(empty_close.last_connection_close_code)
        self.assertEqual("normal_peer_close", empty_close.last_connection_close_classification)
        self.assertEqual(0, empty_close.connection_interruption_count)

        abnormal = run_case(b"\x88\x02\x03\xf3")  # Close code 1011.
        self.assertEqual(1, abnormal.abnormal_close_count)
        self.assertEqual(1011, abnormal.last_connection_close_code)
        self.assertEqual("abnormal_close", abnormal.last_connection_close_classification)
        self.assertEqual(1, abnormal.connection_interruption_count)

        receive_error = run_case(b"\xc1\x00")  # Invalid RSV bit, rejected by websocket-client.
        self.assertEqual(1, receive_error.receive_exception_count)
        self.assertEqual("receive_exception", receive_error.last_connection_close_classification)
        self.assertEqual(1, receive_error.connection_interruption_count)

    def test_failed_handshake_is_not_an_established_connection_interruption(self):
        import websocket

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                request = b""
                while b"\r\n\r\n" not in request:
                    request += self.request.recv(4096)
                self.request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        server = Server(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def stop():
            return self.feed.failed_handshakes == 1

        with patch("time.sleep", return_value=None):
            self.feed.run_public(stop, stream_url=f"ws://127.0.0.1:{server.server_address[1]}/feed",
                                 clock_sync=lambda: self.feed.clock_reference,
                                 socket_factory=lambda url, timeout: websocket.create_connection(url, timeout=2))
        health = self.feed.health(OPEN)
        self.assertEqual(1, health.failed_handshake_count)
        self.assertEqual("failed_handshake", health.last_connection_close_classification)
        self.assertEqual(1, health.failed_connection_attempt_count)
        self.assertEqual(0, health.connection_interruption_count)
        self.assertEqual(0, health.successful_reconnection_count)

    def test_peer_going_away_is_orderly_and_feed_reconnects_without_interruption(self):
        import websocket

        connections = {"count": 0}

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                request = b""
                while b"\r\n\r\n" not in request:
                    request += self.request.recv(4096)
                key = next(line.split(b":", 1)[1].strip() for line in request.split(b"\r\n")
                           if line.lower().startswith(b"sec-websocket-key:"))
                accept = base64.b64encode(hashlib.sha1(
                    key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
                self.request.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                                     b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
                connections["count"] += 1
                close_frame = b"\x88\x02\x03\xe9" if connections["count"] == 1 else b"\x88\x02\x03\xe8"
                self.request.sendall(close_frame)

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        server = Server(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        feed = BinanceUsdM15mFeed(FeedConfig(OPEN - timedelta(minutes=15), self.root / "peer-going-away"))
        feed.set_test_clock_reference(0.0, 10.0, OPEN, 20.0)
        classifications_before_reconnect = []

        def socket_factory(url, timeout):
            if connections["count"] == 1:
                classifications_before_reconnect.append(feed.last_close_classification)
            return websocket.create_connection(url, timeout=2)

        with patch("time.sleep", return_value=None):
            feed.run_public(lambda: feed.normal_peer_closes == 1,
                            stream_url=f"ws://127.0.0.1:{server.server_address[1]}/feed",
                            clock_sync=lambda: feed.clock_reference,
                            socket_factory=socket_factory)
        health = feed.health(OPEN)
        self.assertEqual(["peer_going_away"], classifications_before_reconnect)
        self.assertEqual(2, connections["count"])
        self.assertEqual(2, health.connection_attempt_count)
        self.assertEqual(1, health.peer_going_away_count)
        self.assertEqual(1, health.normal_peer_close_count)
        self.assertEqual(0, health.abnormal_close_count)
        self.assertEqual(0, health.connection_interruption_count)
        self.assertEqual(0, health.successful_reconnection_count)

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
        health_payload = self.feed.health(OPEN + timedelta(minutes=15, seconds=5)).to_dict()
        self.assertIn("event_to_receipt_delay_ms", health_payload)
        self.assertIn("exchange_clock_offset_ms", health_payload)
        self.assertIn("clock_offset_uncertainty_ms", health_payload)
        self.assertIn("clock_reference_round_trip_ms", health_payload)
        health_payload["recorded_at_utc"] = "2026-12-27T12:00:00+01:00"
        with self.assertRaises(ValidationError):
            Draft202012Validator(schema, format_checker=FormatChecker()).validate(health_payload)


if __name__ == "__main__":
    unittest.main()
