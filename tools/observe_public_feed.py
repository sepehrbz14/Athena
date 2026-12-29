"""Run a bounded live observation of the public Binance BTCUSDT 15m stream.

The capture output path must be outside the repository. No credentials are
used. This utility records operational evidence and does not call intelligence,
portfolio, paper, or execution code.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from crypto_bot.market_data_feed import AppendOnlyCapture, BinanceUsdM15mFeed, FeedConfig

UTC = timezone.utc


def percentile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * probability
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (rank - lower)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--duration-seconds", type=int, default=3600)
    parser.add_argument("--clock-refresh-seconds", type=float, default=60.0)
    parser.add_argument("--clock-max-age-seconds", type=float, default=120.0)
    parser.add_argument("--retry-grace-seconds", type=int, default=300)
    args = parser.parse_args()
    if args.duration_seconds < 3600:
        parser.error("acceptance duration must be at least 3600 seconds")
    if args.retry_grace_seconds <= 0:
        parser.error("retry grace must be positive")

    started_utc = datetime.now(UTC)
    started_monotonic = time.monotonic()
    source_commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPOSITORY_ROOT, text=True).strip()
    output_root = args.output_root.expanduser().resolve()
    feed = BinanceUsdM15mFeed(FeedConfig(
        prospective_start_utc=started_utc,
        output_root=output_root,
        clock_reference_max_age_seconds=args.clock_max_age_seconds,
        clock_refresh_interval_seconds=args.clock_refresh_seconds,
    ))
    original_process_message = feed.process_message
    event_delays: list[float] = []
    clock_samples: list[dict[str, object]] = []
    connection_state: dict[str, object] = {
        "current_started_monotonic": None,
        "first_connection_monotonic": None,
        "last_disconnected_monotonic": None,
        "intervals": [],
    }

    original_connection_changed = feed.connection_changed

    def instrumented_connection_changed(connected: bool, at_utc: datetime, *, unexpected: bool = False) -> None:
        now_monotonic = time.monotonic()
        intervals = connection_state["intervals"]
        if connected:
            connection_state["current_started_monotonic"] = now_monotonic
            if connection_state["first_connection_monotonic"] is None:
                connection_state["first_connection_monotonic"] = now_monotonic
            connection_state["last_disconnected_monotonic"] = None
            intervals.append({"connected_at_utc": at_utc.isoformat().replace("+00:00", "Z"),
                              "disconnected_at_utc": None,
                              "continuous_connected_seconds": None})
        else:
            started = connection_state["current_started_monotonic"]
            if started is not None:
                duration = max(0.0, now_monotonic - started)
                connection_state["current_started_monotonic"] = None
                connection_state["last_disconnected_monotonic"] = now_monotonic
                intervals[-1]["disconnected_at_utc"] = at_utc.isoformat().replace("+00:00", "Z")
                intervals[-1]["continuous_connected_seconds"] = duration
            elif connection_state["last_disconnected_monotonic"] is None:
                connection_state["last_disconnected_monotonic"] = now_monotonic
        original_connection_changed(connected, at_utc, unexpected=unexpected)

    feed.connection_changed = instrumented_connection_changed

    def instrumented_process_message(message: dict, receipt_time_utc: datetime) -> str:
        result = original_process_message(message, receipt_time_utc)
        reference = feed.clock_reference
        event_time_ms = message.get("E") if isinstance(message, dict) else None
        if reference is not None and isinstance(event_time_ms, int) and not isinstance(event_time_ms, bool):
            event_time = datetime.fromtimestamp(event_time_ms / 1000, UTC)
            event_delays.append((receipt_time_utc - event_time).total_seconds() * 1000 + reference.offset_ms)
        return result

    feed.process_message = instrumented_process_message

    def measured_clock_sync():
        reference = feed.synchronize_clock()
        clock_samples.append({
            "measured_at_utc": reference.measured_at_utc.isoformat().replace("+00:00", "Z"),
            "offset_ms": reference.offset_ms,
            "uncertainty_ms": reference.uncertainty_ms,
            "round_trip_ms": reference.round_trip_ms,
        })
        return reference

    def stop() -> bool:
        now_monotonic = time.monotonic()
        first_connected = connection_state["first_connection_monotonic"]
        if first_connected is not None:
            # The requested window measures continuous feed observation from
            # first connection, including explicitly recorded reconnect gaps.
            # Connection uptime remains a separate reported quantity.
            return now_monotonic - first_connected >= args.duration_seconds
        last_disconnected = connection_state["last_disconnected_monotonic"]
        retry_started = started_monotonic if last_disconnected is None else last_disconnected
        return now_monotonic - retry_started >= args.retry_grace_seconds

    try:
        feed.run_public(stop, clock_sync=measured_clock_sync)
    except KeyboardInterrupt:
        feed.connection_changed(False, datetime.now(UTC))
    ended_utc = datetime.now(UTC)
    elapsed_seconds = time.monotonic() - started_monotonic
    intervals = connection_state["intervals"]
    last_connection_segment_seconds = (intervals[-1]["continuous_connected_seconds"]
                                       if intervals else 0.0)
    if connection_state["current_started_monotonic"] is not None:
        last_connection_segment_seconds = (time.monotonic()
                                           - connection_state["current_started_monotonic"])
    total_connected_seconds = sum(
        interval["continuous_connected_seconds"] or 0.0 for interval in intervals)
    first_connected = connection_state["first_connection_monotonic"]
    observation_window_seconds = (0.0 if first_connected is None
                                  else time.monotonic() - first_connected)
    longest_connection_segment_seconds = max(
        (interval["continuous_connected_seconds"] or 0.0 for interval in intervals),
        default=last_connection_segment_seconds)

    capture = AppendOnlyCapture(output_root)
    capture.verify()
    records = [json.loads(line) for line in capture.log_path.read_text(encoding="utf-8").splitlines()]
    raw_rows = [row for row in records if row.get("kind") == "raw_event"]
    candle_rows = [row for row in records if row.get("kind") == "candle"]
    connection_rows = [row for row in records if row.get("kind") == "connection"]
    canonical_times = [row["payload"]["event"]["candle_open_utc"] for row in candle_rows]
    summary = {
        "schema_version": "athena.live_feed_observation.v1",
        "source_commit": source_commit,
        "venue": "BINANCE_USDM",
        "instrument": "BTCUSDT",
        "interval": "15m",
        "public_stream_url": "wss://fstream.binance.com/market/ws/btcusdt@kline_15m",
        "credentials_used": False,
        "started_at_utc": started_utc.isoformat().replace("+00:00", "Z"),
        "ended_at_utc": ended_utc.isoformat().replace("+00:00", "Z"),
        "elapsed_seconds_monotonic": elapsed_seconds,
        "requested_duration_seconds": args.duration_seconds,
        "duration_basis": "monotonic_observation_window_since_first_successful_connection_including_reconnect_gaps",
        "connection_intervals": intervals,
        "observation_window_seconds_monotonic": observation_window_seconds,
        "total_connected_seconds_monotonic": total_connected_seconds,
        "last_connection_segment_seconds_monotonic": last_connection_segment_seconds,
        "longest_connection_segment_seconds_monotonic": longest_connection_segment_seconds,
        "complete_duration_observed": observation_window_seconds >= args.duration_seconds,
        "received_event_records": len(raw_rows),
        "finalized_candles": len(candle_rows),
        "duplicate_integrity_events": sum(
            row.get("kind") == "integrity_event" and row.get("payload", {}).get("reason") == "duplicate"
            for row in records),
        "missing_interval_events": [
            row.get("payload") for row in records
            if row.get("kind") == "integrity_event"
            and row.get("payload", {}).get("reason") == "missing_intervals"],
        "out_of_order_events": sum(
            row.get("kind") == "integrity_event" and row.get("payload", {}).get("reason") == "out_of_order"
            for row in records),
        "invalid_integrity_events": [
            row.get("payload") for row in records
            if row.get("kind") == "integrity_event"
            and row.get("payload", {}).get("reason") not in {"duplicate", "missing_intervals", "out_of_order"}],
        "first_finalized_candle_open_utc": canonical_times[0] if canonical_times else None,
        "last_finalized_candle_open_utc": canonical_times[-1] if canonical_times else None,
        "canonical_candle_timestamps_in_order": canonical_times == sorted(canonical_times),
        "capture_record_count": capture.record_count,
        "capture_terminal_hash": capture.previous_hash,
        "capture_chain_verified": capture.verify(),
        "capture_sha256": __import__("hashlib").sha256(capture.log_path.read_bytes()).hexdigest(),
        "checkpoint_sha256": __import__("hashlib").sha256(capture.checkpoint_path.read_bytes()).hexdigest(),
        "clock_sync_samples": clock_samples,
        "clock_sync_failure_count": feed.clock_sync_failures,
        "clock_reference_uncertainty_ms_max": max((sample["uncertainty_ms"] for sample in clock_samples),
                                                    default=None),
        "event_to_receipt_latency_ms": {
            "count": len(event_delays),
            "min": min(event_delays) if event_delays else None,
            "median": statistics.median(event_delays) if event_delays else None,
            "p95": percentile(event_delays, 0.95),
            "max": max(event_delays) if event_delays else None,
        },
        "connection_records": connection_rows,
        "health": feed.health(ended_utc).to_dict(),
    }
    summary_path = output_root / "observation_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n",
                            encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
    if not summary["complete_duration_observed"]:
        raise SystemExit("no uninterrupted connected interval met the requested duration")


if __name__ == "__main__":
    main()
