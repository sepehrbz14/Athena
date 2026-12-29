"""Public completed-candle capture with append-only integrity and health state.

Protocol pin: Binance USDⓈ-M Futures Market Streams, Kline/Candlestick Streams:
https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Kline-Candlestick-Streams
Public stream endpoint: wss://fstream.binance.com/market/ws/btcusdt@kline_15m
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import json
import math
import os
from pathlib import Path
import argparse
import time
from typing import Any, Callable
import urllib.request

from .models import Candle

UTC = timezone.utc
PROTOCOL_URL = "https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Kline-Candlestick-Streams"
STREAM_URL = "wss://fstream.binance.com/market/ws/btcusdt@kline_15m"
SERVER_TIME_URL = "https://fapi.binance.com/fapi/v1/time"
SCHEMA_VERSION = "athena.market_feed_health.v1"
INTERVAL = timedelta(minutes=15)


def _ts(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("timestamps must be timezone-aware UTC")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_ms(value: Any, label: str) -> datetime:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer epoch millisecond")
    return datetime.fromtimestamp(value / 1000, UTC)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


class FeedHealthState(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class FeedConfig:
    prospective_start_utc: datetime
    output_root: Path
    max_clock_offset_ms: int = 2_000
    max_clock_offset_uncertainty_ms: int = 1_000
    clock_reference_max_age_seconds: float = 120.0
    clock_refresh_interval_seconds: float = 60.0
    stale_after_seconds: int = 1_800
    instrument: str = "BTCUSDT"
    venue: str = "BINANCE_USDM"
    interval: str = "15m"

    def __post_init__(self) -> None:
        _ts(self.prospective_start_utc)
        if self.instrument != "BTCUSDT" or self.venue != "BINANCE_USDM" or self.interval != "15m":
            raise ValueError("v1 is pinned to Binance USD-M BTCUSDT perpetual 15m")
        if self.max_clock_offset_ms < 0 or self.max_clock_offset_uncertainty_ms < 0 or self.stale_after_seconds <= 0 \
                or not math.isfinite(self.clock_reference_max_age_seconds) \
                or not math.isfinite(self.clock_refresh_interval_seconds) \
                or self.clock_reference_max_age_seconds <= 0 or self.clock_refresh_interval_seconds <= 0 \
                or self.clock_refresh_interval_seconds >= self.clock_reference_max_age_seconds:
            raise ValueError("invalid feed health thresholds")
        root = Path(self.output_root).expanduser().resolve()
        repository_root = Path(__file__).resolve().parents[1]
        if root == repository_root or repository_root in root.parents:
            raise ValueError("prospective feed output must be outside the repository")
        object.__setattr__(self, "output_root", root)


@dataclass(frozen=True, slots=True)
class FeedEvent:
    event_time_utc: datetime
    candle_open_utc: datetime
    candle_close_utc: datetime
    local_receipt_utc: datetime
    instrument: str
    interval: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    completed: bool

    @property
    def idempotency_key(self) -> str:
        return f"BINANCE_USDM|{self.instrument}|{self.interval}|{_ts(self.candle_open_utc)}"

    def candle(self) -> Candle:
        return Candle(self.candle_open_utc, self.open, self.high, self.low, self.close, self.volume)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        for key in ("event_time_utc", "candle_open_utc", "candle_close_utc", "local_receipt_utc"):
            result[key] = _ts(getattr(self, key))
        result["idempotency_key"] = self.idempotency_key
        return result


@dataclass(frozen=True, slots=True)
class ClockReference:
    offset_ms: float
    uncertainty_ms: float
    measured_at_utc: datetime
    round_trip_ms: float
    measured_monotonic_ns: int

    def __post_init__(self):
        _ts(self.measured_at_utc)
        if not math.isfinite(self.offset_ms) or not math.isfinite(self.uncertainty_ms) \
                or not math.isfinite(self.round_trip_ms) or self.uncertainty_ms < 0 or self.round_trip_ms < 0 \
                or isinstance(self.measured_monotonic_ns, bool) or not isinstance(self.measured_monotonic_ns, int) \
                or self.measured_monotonic_ns < 0:
            raise ValueError("clock reference must be finite with nonnegative uncertainty and RTT")


class CaptureIntegrityError(RuntimeError):
    pass


class AppendOnlyCapture:
    """One fsynced hash-chain log; checkpoint is atomically rebuilt from that log."""
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.log_path = self.root / "capture.jsonl"
        self.checkpoint_path = self.root / "checkpoint.json"
        self.previous_hash = "0" * 64
        self.keys: set[str] = set()
        self.record_count = 0
        self.last_candle_open_utc: str | None = None
        self.verify_and_recover()

    def verify_and_recover(self) -> None:
        previous = "0" * 64
        keys: set[str] = set()
        last_candle: str | None = None
        count = 0
        if self.log_path.exists():
            with self.log_path.open("rb") as stream:
                for line_number, raw in enumerate(stream, 1):
                    if not raw.endswith(b"\n"):
                        raise CaptureIntegrityError(f"truncated capture record at line {line_number}")
                    try:
                        row = json.loads(raw)
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise CaptureIntegrityError(f"invalid capture record at line {line_number}") from exc
                    supplied = row.pop("record_hash", None)
                    if row.get("previous_hash") != previous or supplied != _sha(_canonical(row)):
                        raise CaptureIntegrityError(f"capture hash chain mismatch at line {line_number}")
                    previous = supplied
                    count += 1
                    if row.get("kind") == "candle":
                        keys.add(row["payload"]["idempotency_key"])
                        last_candle = row["payload"]["event"]["candle_open_utc"]
        self.previous_hash, self.keys, self.record_count = previous, keys, count
        self.last_candle_open_utc = last_candle
        checkpoint = {"record_count": count, "last_record_hash": previous, "schema_version": 1}
        temporary = self.checkpoint_path.with_suffix(".tmp")
        with temporary.open("wb") as stream:
            stream.write(_canonical(checkpoint) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.checkpoint_path)

    def append(self, kind: str, payload: dict[str, Any]) -> str:
        row = {"kind": kind, "payload": payload, "previous_hash": self.previous_hash,
               "sequence": self.record_count + 1}
        digest = _sha(_canonical(row))
        line = _canonical({**row, "record_hash": digest}) + b"\n"
        with self.log_path.open("ab") as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
        self.previous_hash = digest
        self.record_count += 1
        if kind == "candle":
            self.keys.add(payload["idempotency_key"])
            self.last_candle_open_utc = payload["event"]["candle_open_utc"]
        self.verify_and_recover()
        return digest

    def verify(self) -> bool:
        self.verify_and_recover()
        return True


@dataclass(frozen=True, slots=True)
class FeedHealthAssessment:
    schema_version: str
    state: FeedHealthState
    connected: bool
    last_received_event_utc: str | None
    last_completed_candle_open_utc: str | None
    event_to_receipt_delay_ms: float | None
    exchange_clock_offset_ms: float | None
    clock_offset_uncertainty_ms: float | None
    clock_reference_round_trip_ms: float | None
    clock_reference_age_seconds: float | None
    clock_sync_status: str
    clock_sync_failure_count: int
    missing_interval_count: int
    duplicate_count: int
    invalid_event_count: int
    out_of_order_count: int
    connection_attempt_count: int
    successful_reconnection_count: int
    failed_connection_attempt_count: int
    failed_handshake_count: int
    connection_interruption_count: int
    reconnection_failure_count: int
    normal_peer_close_count: int
    peer_going_away_count: int
    intentional_shutdown_count: int
    unexpected_transport_eof_count: int
    abnormal_close_count: int
    receive_exception_count: int
    last_connection_close_classification: str | None
    last_connection_close_code: int | None
    persistence_status: str
    recorded_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        return {key: (value.value if isinstance(value, Enum) else value)
                for key, value in asdict(self).items()}


class BinanceUsdM15mFeed:
    def __init__(self, config: FeedConfig, capture: AppendOnlyCapture | None = None):
        self.config = config
        self.capture = capture or AppendOnlyCapture(config.output_root)
        metadata = {"venue": config.venue, "instrument": config.instrument, "interval": config.interval,
                    "prospective_start_utc": _ts(config.prospective_start_utc),
                    "protocol_url": PROTOCOL_URL, "stream_url": STREAM_URL}
        if self.capture.record_count == 0:
            self.capture.append("capture_metadata", metadata)
        else:
            first = json.loads(self.capture.log_path.read_text(encoding="utf-8").splitlines()[0])
            if first.get("kind") != "capture_metadata" or first.get("payload") != metadata:
                raise CaptureIntegrityError("capture metadata does not match configured prospective feed")
        self.connected = False
        self.last_received: datetime | None = None
        self.last_completed: datetime | None = (datetime.fromisoformat(self.capture.last_candle_open_utc.replace("Z", "+00:00"))
                                               if self.capture.last_candle_open_utc else None)
        self.event_delay_ms: float | None = None
        self.clock_reference: ClockReference | None = None
        self.clock_sync_status = "unavailable"
        self.clock_sync_failures = 0
        self.missing = self.duplicates = self.invalid = self.out_of_order = 0
        self.connection_attempts = self.successful_reconnections = self.failed_connection_attempts = 0
        self.failed_handshakes = 0
        self.interruptions = self.reconnect_failures = 0
        self.normal_peer_closes = self.peer_going_aways = 0
        self.intentional_shutdowns = self.unexpected_transport_eofs = 0
        self.abnormal_closes = self.receive_exceptions = 0
        self.last_close_classification: str | None = None
        self.last_close_code: int | None = None
        self.interrupted_since_successful_connection = False
        self.persistence_status = "healthy"

    def process_message(self, message: dict[str, Any], receipt_time_utc: datetime) -> str:
        _ts(receipt_time_utc)
        self.last_received = receipt_time_utc
        try:
            event = self.normalize(message, receipt_time_utc)
            self.capture.append("raw_event", {"message": message, "local_receipt_utc": _ts(receipt_time_utc)})
            reference_age = self.clock_reference_age_seconds()
            if self.clock_reference is None or reference_age is None \
                    or self.clock_sync_status == "unavailable":
                self.capture.append("integrity_event", {"reason": "clock_sync_unavailable"})
                return "clock_sync_unavailable"
            if reference_age > self.config.clock_reference_max_age_seconds:
                self.clock_sync_status = "stale"
                self.capture.append("integrity_event", {"reason": "clock_reference_stale",
                                                          "reference_age_seconds": reference_age})
                return "clock_sync_stale"
            if self.clock_sync_status == "stale":
                self.clock_sync_status = "synchronized"
            self.event_delay_ms = ((event.local_receipt_utc - event.event_time_utc).total_seconds() * 1000
                                  + self.clock_reference.offset_ms)
            if self.clock_reference.uncertainty_ms > self.config.max_clock_offset_uncertainty_ms:
                self.clock_sync_status = "uncertain"
                self.invalid += 1
                self.capture.append("integrity_event", {"reason": "clock_offset_uncertainty",
                                                          "uncertainty_ms": self.clock_reference.uncertainty_ms})
                return "clock_sync_uncertain"
            if abs(self.clock_reference.offset_ms) > self.config.max_clock_offset_ms:
                self.clock_sync_status = "offset_rejected"
                self.invalid += 1
                self.capture.append("integrity_event", {"reason": "clock_offset", "offset_ms": self.clock_reference.offset_ms})
                return "clock_offset"
            corrected_event_time = event.event_time_utc - timedelta(milliseconds=self.clock_reference.offset_ms)
            if corrected_event_time > receipt_time_utc:
                self.invalid += 1
                self.capture.append("integrity_event", {"reason": "future_exchange_event_after_clock_correction"})
                return "future_timestamp"
            if not event.completed:
                return "incomplete_candle_ignored"
            corrected_candle_close = event.candle_close_utc - timedelta(
                milliseconds=self.clock_reference.offset_ms)
            if corrected_candle_close > receipt_time_utc:
                self.invalid += 1
                self.capture.append("integrity_event", {"reason": "future_candle_close"})
                return "future_timestamp"
            if event.candle_close_utc <= self.config.prospective_start_utc:
                return "before_prospective_start"
            if event.idempotency_key in self.capture.keys:
                self.duplicates += 1
                self.capture.append("integrity_event", {"reason": "duplicate", "idempotency_key": event.idempotency_key})
                return "duplicate"
            if self.last_completed is not None:
                if event.candle_open_utc <= self.last_completed:
                    self.out_of_order += 1
                    self.capture.append("integrity_event", {"reason": "out_of_order", "idempotency_key": event.idempotency_key})
                    return "out_of_order"
                gap = int((event.candle_open_utc - self.last_completed) / INTERVAL) - 1
                if gap > 0:
                    self.missing += gap
                    self.capture.append("integrity_event", {"reason": "missing_intervals", "count": gap,
                                                               "after": _ts(self.last_completed),
                                                               "before": _ts(event.candle_open_utc)})
            candle = event.candle()
            self.capture.append("candle", {"event": event.to_dict(), "idempotency_key": event.idempotency_key,
                                            "canonical_candle": {"timestamp": _ts(candle.timestamp),
                                            "open": candle.open, "high": candle.high, "low": candle.low,
                                            "close": candle.close, "volume": candle.volume}})
            self.last_completed = event.candle_open_utc
            return "accepted"
        except Exception as exc:
            self.invalid += 1
            try:
                self.capture.append("raw_event", {"message": message, "local_receipt_utc": _ts(receipt_time_utc),
                                                   "validation_error": type(exc).__name__})
            except Exception:
                self.persistence_status = "failed"
            return "invalid"

    def normalize(self, message: dict[str, Any], receipt: datetime) -> FeedEvent:
        if message.get("e") != "kline" or message.get("s") != self.config.instrument or not isinstance(message.get("k"), dict):
            raise ValueError("unexpected Binance kline event or instrument")
        k = message["k"]
        if k.get("s") != self.config.instrument or k.get("i") != self.config.interval:
            raise ValueError("kline instrument or interval mismatch")
        event_time = _parse_ms(message.get("E"), "event time")
        opened = _parse_ms(k.get("t"), "candle open")
        close_inclusive = _parse_ms(k.get("T"), "candle close")
        if opened.minute % 15 or opened.second or opened.microsecond or close_inclusive != opened + INTERVAL - timedelta(milliseconds=1):
            raise ValueError("candle timestamps are not aligned to a UTC 15m interval")
        values = [float(k[name]) for name in ("o", "h", "l", "c", "v")]
        if not all(math.isfinite(value) for value in values):
            raise ValueError("non-finite OHLCV value")
        event = FeedEvent(event_time, opened, close_inclusive + timedelta(milliseconds=1), receipt,
                          self.config.instrument, self.config.interval, *values, k.get("x") is True)
        event.candle()
        return event

    @staticmethod
    def estimate_clock_reference(server_time_ms: int, wall_send_utc: datetime,
                                 wall_receive_utc: datetime, monotonic_round_trip_ms: float,
                                 measured_monotonic_ns: int | None = None) -> ClockReference:
        _ts(wall_send_utc); _ts(wall_receive_utc)
        if not math.isfinite(monotonic_round_trip_ms) or monotonic_round_trip_ms < 0:
            raise ValueError("monotonic RTT must be finite and nonnegative")
        server = _parse_ms(server_time_ms, "server time")
        midpoint = wall_send_utc + (wall_receive_utc - wall_send_utc) / 2
        offset = (server - midpoint).total_seconds() * 1000
        # Conservative symmetric-path estimate: half the monotonic RTT. The
        # assumption and uncertainty are surfaced rather than hidden.
        wall_elapsed_ms = abs((wall_receive_utc - wall_send_utc).total_seconds() * 1000)
        uncertainty = monotonic_round_trip_ms / 2 + abs(wall_elapsed_ms - monotonic_round_trip_ms) / 2
        measured_tick = time.monotonic_ns() if measured_monotonic_ns is None else measured_monotonic_ns
        return ClockReference(offset, uncertainty, wall_receive_utc, monotonic_round_trip_ms, measured_tick)

    def synchronize_clock(self) -> ClockReference:
        sent = datetime.now(UTC)
        tick = time.monotonic_ns()
        with urllib.request.urlopen(SERVER_TIME_URL, timeout=5) as response:
            body = json.loads(response.read())
        measured_tick = time.monotonic_ns()
        elapsed_ms = (measured_tick - tick) / 1_000_000
        received = datetime.now(UTC)
        reference = self.estimate_clock_reference(body["serverTime"], sent, received, elapsed_ms, measured_tick)
        if reference.uncertainty_ms > self.config.max_clock_offset_uncertainty_ms:
            raise ValueError("server-time measurement uncertainty exceeds configured limit")
        return reference

    def set_test_clock_reference(self, offset_ms: float, uncertainty_ms: float, measured_at_utc: datetime,
                                 round_trip_ms: float = 0.0,
                                 measured_monotonic_ns: int | None = None) -> None:
        reference = ClockReference(offset_ms, uncertainty_ms, measured_at_utc, round_trip_ms,
                                   time.monotonic_ns() if measured_monotonic_ns is None else measured_monotonic_ns)
        self._install_clock_reference(reference)

    def clock_reference_age_seconds(self, now_monotonic_ns: int | None = None) -> float | None:
        reference = self.clock_reference
        if reference is None:
            return None
        now = time.monotonic_ns() if now_monotonic_ns is None else now_monotonic_ns
        if now < reference.measured_monotonic_ns:
            return None
        return (now - reference.measured_monotonic_ns) / 1_000_000_000

    def _install_clock_reference(self, reference: ClockReference) -> None:
        self.clock_reference = reference
        if reference.uncertainty_ms > self.config.max_clock_offset_uncertainty_ms:
            self.clock_sync_status = "uncertain"
            # An uncertainty-rejected reference is not usable even for event
            # correction. Do not retain it as if it were synchronized.
            self.clock_reference = None
        elif abs(reference.offset_ms) > self.config.max_clock_offset_ms:
            self.clock_sync_status = "offset_rejected"
        else:
            age = self.clock_reference_age_seconds()
            self.clock_sync_status = ("synchronized" if age is not None
                                      and age <= self.config.clock_reference_max_age_seconds else "stale")

    def _refresh_clock_reference(self, synchronize: Callable[[], ClockReference]) -> ClockReference:
        try:
            reference = synchronize()
            if not isinstance(reference, ClockReference):
                raise ValueError("clock synchronization returned no reference")
            self._install_clock_reference(reference)
            if self.clock_sync_status != "synchronized":
                raise ValueError(f"clock reference rejected: {self.clock_sync_status}")
            return reference
        except Exception as exc:
            self.clock_sync_failures += 1
            self.clock_sync_status = "unavailable"
            self.clock_reference = None
            self.capture.append("integrity_event", {"reason": "clock_sync_failed",
                                                       "error_type": type(exc).__name__})
            raise

    def connection_changed(self, connected: bool, now_utc: datetime, *, unexpected: bool = False) -> None:
        _ts(now_utc)
        if self.connected and not connected and unexpected:
            self.interruptions += 1
            self.interrupted_since_successful_connection = True
        self.connected = connected
        try:
            self.capture.append("connection", {"connected": connected, "at_utc": _ts(now_utc),
                                                "unexpected": unexpected})
        except Exception:
            self.persistence_status = "failed"

    def health(self, now_utc: datetime) -> FeedHealthAssessment:
        _ts(now_utc)
        age = None if self.last_received is None else (now_utc - self.last_received).total_seconds()
        completed_age = (None if self.last_completed is None else
                         (now_utc - (self.last_completed + INTERVAL)).total_seconds())
        reference_age = self.clock_reference_age_seconds()
        if self.clock_reference is not None and (reference_age is None
                or reference_age > self.config.clock_reference_max_age_seconds):
            self.clock_sync_status = "stale"
        if self.persistence_status != "healthy" or not self.connected or self.last_received is None \
                or self.last_completed is None or self.clock_reference is None \
                or self.clock_sync_status in {"unavailable", "uncertain", "offset_rejected"}:
            state = FeedHealthState.UNAVAILABLE
        elif self.clock_sync_status == "stale" or (reference_age is not None
              and reference_age > self.config.clock_reference_max_age_seconds) \
                or ((age is not None and age > self.config.stale_after_seconds)
              or (completed_age is not None and completed_age > self.config.stale_after_seconds)):
            state = FeedHealthState.STALE
        elif self.invalid or self.duplicates or self.out_of_order or self.missing or self.clock_reference is None \
                or abs(self.clock_reference.offset_ms) > self.config.max_clock_offset_ms \
                or self.clock_reference.uncertainty_ms > self.config.max_clock_offset_uncertainty_ms:
            state = FeedHealthState.DEGRADED
        else:
            state = FeedHealthState.HEALTHY
        return FeedHealthAssessment(SCHEMA_VERSION, state, self.connected,
            _ts(self.last_received) if self.last_received else None,
            _ts(self.last_completed) if self.last_completed else None, self.event_delay_ms,
            self.clock_reference.offset_ms if self.clock_reference else None,
            self.clock_reference.uncertainty_ms if self.clock_reference else None,
            self.clock_reference.round_trip_ms if self.clock_reference else None,
            reference_age, self.clock_sync_status, self.clock_sync_failures,
            self.missing, self.duplicates, self.invalid, self.out_of_order, self.connection_attempts,
            self.successful_reconnections, self.failed_connection_attempts, self.failed_handshakes,
            self.interruptions, self.reconnect_failures, self.normal_peer_closes, self.peer_going_aways,
            self.intentional_shutdowns,
            self.unexpected_transport_eofs, self.abnormal_closes, self.receive_exceptions,
            self.last_close_classification, self.last_close_code, self.persistence_status, _ts(now_utc))

    def run_public(self, stop: Callable[[], bool] = lambda: False, *,
                   socket_factory: Callable[..., Any] | None = None,
                   stream_url: str = STREAM_URL,
                   clock_sync: Callable[[], ClockReference] | None = None) -> None:
        """Connect to the public stream. Reconnects are observable; no private endpoint is used."""
        import websocket
        factory = socket_factory or websocket.create_connection
        synchronize = clock_sync or self.synchronize_clock
        delay = 1.0
        ever_connected = False
        while not stop():
            socket = None
            established = False
            handshake_started = False
            established_failure = False
            self.connection_attempts += 1
            try:
                self._refresh_clock_reference(synchronize)
                handshake_started = True
                socket = factory(stream_url, timeout=30)
                established = True
                if ever_connected and self.interrupted_since_successful_connection:
                    self.successful_reconnections += 1
                    self.interrupted_since_successful_connection = False
                ever_connected = True
                self.connection_changed(True, datetime.now(UTC))
                delay = 1.0
                while True:
                    if stop():
                        self.intentional_shutdowns += 1
                        self.last_close_classification = "intentional_shutdown"
                        self.last_close_code = None
                        break
                    reference_age = self.clock_reference_age_seconds()
                    if reference_age is None or reference_age > self.config.clock_reference_max_age_seconds:
                        self.clock_sync_status = "stale"
                        self.clock_reference = None
                        self.last_close_classification = "clock_sync_failure"
                        self.last_close_code = None
                        established_failure = True
                        self.capture.append("integrity_event", {"reason": "clock_reference_expired_on_connection"})
                        break
                    if reference_age >= self.config.clock_refresh_interval_seconds:
                        try:
                            self._refresh_clock_reference(synchronize)
                        except Exception:
                            self.last_close_classification = "clock_sync_failure"
                            self.last_close_code = None
                            established_failure = True
                            break
                    try:
                        opcode, raw = socket.recv_data()
                    except websocket.WebSocketConnectionClosedException:
                        self.unexpected_transport_eofs += 1
                        self.last_close_classification = "unexpected_transport_eof"
                        self.last_close_code = None
                        established_failure = True
                        break
                    except Exception:
                        self.receive_exceptions += 1
                        self.last_close_classification = "receive_exception"
                        self.last_close_code = None
                        established_failure = True
                        break
                    if opcode == websocket.ABNF.OPCODE_CLOSE:
                        close_code = int.from_bytes(raw[:2], "big") if len(raw) >= 2 else None
                        self.last_close_code = close_code
                        if close_code in (None, 1000):
                            self.normal_peer_closes += 1
                            self.last_close_classification = "normal_peer_close"
                        elif close_code == 1001:
                            self.peer_going_aways += 1
                            self.last_close_classification = "peer_going_away"
                        else:
                            self.abnormal_closes += 1
                            self.last_close_classification = "abnormal_close"
                            established_failure = True
                        break
                    received = datetime.now(UTC)
                    try:
                        decoded = json.loads(raw)
                        self.process_message(decoded, received)
                    except Exception:
                        self.invalid += 1
                        self.capture.append("integrity_event", {"reason": "malformed_websocket_frame",
                                                                  "local_receipt_utc": _ts(received)})
                try:
                    socket.close()
                except Exception:
                    pass
                self.connection_changed(False, datetime.now(UTC), unexpected=established_failure)
                if self.last_close_classification == "intentional_shutdown":
                    return
                if established_failure:
                    self.reconnect_failures += 1
            except Exception as exc:
                if not established:
                    self.failed_connection_attempts += 1
                    # A socket refusal is a failed connection attempt, not a
                    # failed WebSocket handshake. The client exposes an HTTP
                    # status exception only after receiving a handshake reply.
                    handshake_failure = isinstance(exc, websocket.WebSocketBadStatusException)
                    if handshake_started and handshake_failure:
                        self.failed_handshakes += 1
                        self.last_close_classification = "failed_handshake"
                        self.last_close_code = None
                    elif not handshake_started and self.clock_sync_status == "unavailable":
                        self.last_close_classification = "clock_sync_failure"
                        self.last_close_code = None
                if socket is not None:
                    try:
                        socket.close()
                    except Exception:
                        pass
                if established:
                    self.reconnect_failures += 1
                    self.receive_exceptions += 1
                    self.last_close_classification = "receive_exception"
                    self.last_close_code = None
                self.connection_changed(False, datetime.now(UTC), unexpected=established)
                time.sleep(delay)
                delay = min(delay * 2, 60.0)
                continue
            if established_failure:
                time.sleep(delay)
                delay = min(delay * 2, 60.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture public completed Binance USD-M BTCUSDT 15m candles")
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--prospective-start-utc", required=True,
                        help="ISO-8601 UTC instant; candles closing at or before it are excluded")
    args = parser.parse_args()
    start = datetime.fromisoformat(args.prospective_start_utc.replace("Z", "+00:00"))
    feed = BinanceUsdM15mFeed(FeedConfig(start, args.output_root))
    try:
        feed.run_public()
    except KeyboardInterrupt:
        feed.connection_changed(False, datetime.now(UTC))
    print(json.dumps(feed.health(datetime.now(UTC)).to_dict(), sort_keys=True))
