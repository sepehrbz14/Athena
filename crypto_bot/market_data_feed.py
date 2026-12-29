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

from .models import Candle

UTC = timezone.utc
PROTOCOL_URL = "https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Kline-Candlestick-Streams"
STREAM_URL = "wss://fstream.binance.com/market/ws/btcusdt@kline_15m"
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
    clock_skew_tolerance_ms: int = 2_000
    stale_after_seconds: int = 1_800
    instrument: str = "BTCUSDT"
    venue: str = "BINANCE_USDM"
    interval: str = "15m"

    def __post_init__(self) -> None:
        _ts(self.prospective_start_utc)
        if self.instrument != "BTCUSDT" or self.venue != "BINANCE_USDM" or self.interval != "15m":
            raise ValueError("v1 is pinned to Binance USD-M BTCUSDT perpetual 15m")
        if self.clock_skew_tolerance_ms < 0 or self.stale_after_seconds <= 0:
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
    feed_latency_ms: float | None
    clock_skew_ms: float | None
    missing_interval_count: int
    duplicate_count: int
    invalid_event_count: int
    out_of_order_count: int
    reconnection_count: int
    connection_interruption_count: int
    reconnection_failure_count: int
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
        self.latency_ms: float | None = None
        self.skew_ms: float | None = None
        self.missing = self.duplicates = self.invalid = self.out_of_order = self.reconnections = 0
        self.interruptions = self.reconnect_failures = 0
        self.persistence_status = "healthy"

    def process_message(self, message: dict[str, Any], receipt_time_utc: datetime) -> str:
        _ts(receipt_time_utc)
        self.last_received = receipt_time_utc
        try:
            event = self.normalize(message, receipt_time_utc)
            self.latency_ms = (event.local_receipt_utc - event.event_time_utc).total_seconds() * 1000
            self.skew_ms = -self.latency_ms
            self.capture.append("raw_event", {"message": message, "local_receipt_utc": _ts(receipt_time_utc)})
            if abs(self.skew_ms) > self.config.clock_skew_tolerance_ms:
                self.invalid += 1
                self.capture.append("integrity_event", {"reason": "clock_skew", "skew_ms": self.skew_ms})
                return "clock_skew"
            if not event.completed:
                return "incomplete_candle_ignored"
            if event.candle_close_utc > receipt_time_utc:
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
        if event.event_time_utc > receipt:
            raise ValueError("future exchange event time")
        return event

    def connection_changed(self, connected: bool, now_utc: datetime, reconnect: bool = False) -> None:
        _ts(now_utc)
        if self.connected and not connected:
            self.interruptions += 1
        if reconnect:
            self.reconnections += 1
        self.connected = connected
        try:
            self.capture.append("connection", {"connected": connected, "at_utc": _ts(now_utc),
                                                "reconnect": reconnect})
        except Exception:
            self.persistence_status = "failed"

    def health(self, now_utc: datetime) -> FeedHealthAssessment:
        _ts(now_utc)
        age = None if self.last_received is None else (now_utc - self.last_received).total_seconds()
        completed_age = (None if self.last_completed is None else
                         (now_utc - (self.last_completed + INTERVAL)).total_seconds())
        if self.persistence_status != "healthy" or not self.connected or self.last_received is None \
                or self.last_completed is None:
            state = FeedHealthState.UNAVAILABLE
        elif ((age is not None and age > self.config.stale_after_seconds)
              or (completed_age is not None and completed_age > self.config.stale_after_seconds)):
            state = FeedHealthState.STALE
        elif self.invalid or self.duplicates or self.out_of_order or self.missing or \
                (self.skew_ms is not None and abs(self.skew_ms) > self.config.clock_skew_tolerance_ms):
            state = FeedHealthState.DEGRADED
        else:
            state = FeedHealthState.HEALTHY
        return FeedHealthAssessment(SCHEMA_VERSION, state, self.connected,
            _ts(self.last_received) if self.last_received else None,
            _ts(self.last_completed) if self.last_completed else None, self.latency_ms, self.skew_ms,
            self.missing, self.duplicates, self.invalid, self.out_of_order, self.reconnections,
            self.interruptions, self.reconnect_failures, self.persistence_status, _ts(now_utc))

    def run_public(self, stop: Callable[[], bool] = lambda: False) -> None:
        """Connect to the public stream. Reconnects are observable; no private endpoint is used."""
        import websocket
        delay = 1.0
        while not stop():
            socket = None
            try:
                socket = websocket.create_connection(STREAM_URL, timeout=30)
                self.connection_changed(True, datetime.now(UTC), reconnect=self.reconnections > 0)
                delay = 1.0
                while not stop():
                    raw = socket.recv()
                    received = datetime.now(UTC)
                    if raw:
                        self.process_message(json.loads(raw), received)
                socket.close()
                self.connection_changed(False, datetime.now(UTC))
            except Exception:
                if socket is not None:
                    try:
                        socket.close()
                    except Exception:
                        pass
                self.reconnect_failures += 1
                self.connection_changed(False, datetime.now(UTC), reconnect=True)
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
