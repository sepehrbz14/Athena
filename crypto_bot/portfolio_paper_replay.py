"""Chronological offline paper replay through Athena's shared portfolio engine.

This module adapts immutable, already-produced signals and completed candles to
the canonical portfolio simulator. It has no exchange client, strategy
generation path, future-outcome input, or alternate execution/accounting code.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

from .frozen_signal_ingestion import (
    FrozenSignalIngestionConfig,
    FrozenSignalInputError,
    ingest_frozen_signals,
)
from .models import Candle, Side
from .portfolio_cli import (
    PortfolioCliError,
    _build_artifacts,
    _canonical_json,
    _load_configuration,
    _source_revision,
    publish_report_artifacts,
)
from .portfolio_simulator import (
    ConcurrentPortfolioSimulator,
    DecisionProvenance,
    MarketBar,
    PortfolioDecision,
    PortfolioRiskConfig,
    decision_from_frozen_signal,
)


UTC = timezone.utc
REPLAY_SCHEMA = "athena.shared_account_paper_replay.v1"


class PaperReplayError(ValueError):
    """Replay input is incomplete, ambiguous, or unsafe to simulate."""


@dataclass(frozen=True, slots=True)
class PaperReplayOutcome:
    """Simulator result and the immutable report directory it produced."""
    simulation: Any
    report_path: Path
    replay_sha256: str


def _utc(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise PaperReplayError(f"{label} must be timezone-aware")
    return value.astimezone(UTC)


def _typed_id(value: int | str) -> tuple[str, int | str]:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise PaperReplayError("signal ID must be an integer or string")
    if isinstance(value, str) and (not value or value.strip() != value):
        raise PaperReplayError("string signal IDs must be nonempty and canonical")
    return ("int" if isinstance(value, int) else "str", value)


def validate_replay_inputs(
    bars: Sequence[MarketBar], decisions: Sequence[PortfolioDecision], *,
    interval_minutes: int = 15, reference_tolerance_abs: float = 1e-8,
) -> tuple[tuple[MarketBar, ...], tuple[PortfolioDecision, ...]]:
    """Fail closed on gaps, duplicate events, and unavailable signal timing."""
    if (isinstance(interval_minutes, bool) or not isinstance(interval_minutes, int)
            or interval_minutes <= 0):
        raise PaperReplayError("interval_minutes must be a positive integer")
    if (isinstance(reference_tolerance_abs, bool)
            or not isinstance(reference_tolerance_abs, (int, float))
            or not math.isfinite(reference_tolerance_abs)
            or reference_tolerance_abs < 0):
        raise PaperReplayError("reference tolerance must be finite and nonnegative")
    if not bars:
        raise PaperReplayError("market event stream is empty")

    ordered = []
    identities: set[tuple[str, datetime]] = set()
    by_instrument: dict[str, list[MarketBar]] = {}
    delta = timedelta(minutes=interval_minutes)
    for item in bars:
        if not isinstance(item, MarketBar):
            raise PaperReplayError("bars must be canonical MarketBar records")
        instrument = item.instrument_id
        if not isinstance(instrument, str) or not instrument or instrument.strip() != instrument:
            raise PaperReplayError("instrument IDs must be nonempty and canonical")
        stamp = _utc(item.candle.timestamp, "market timestamp")
        candle = item.candle
        values = (candle.open, candle.high, candle.low, candle.close)
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) or value <= 0 for value in values):
            raise PaperReplayError("OHLC prices must be finite and positive")
        if candle.low > min(candle.open, candle.close) or candle.high < max(candle.open, candle.close):
            raise PaperReplayError("candle high and low do not contain open and close")
        if (candle.volume is None or isinstance(candle.volume, bool)
                or not isinstance(candle.volume, (int, float))
                or not math.isfinite(candle.volume) or candle.volume < 0):
            raise PaperReplayError("replay requires finite, nonnegative candle volume")
        if stamp.microsecond or int(stamp.timestamp()) % int(delta.total_seconds()):
            raise PaperReplayError("market timestamps are not aligned to the declared interval")
        identity = (instrument, stamp)
        if identity in identities:
            raise PaperReplayError("duplicate market event for instrument and timestamp")
        identities.add(identity)
        ordered_item = MarketBar(instrument, Candle(
            stamp, float(candle.open), float(candle.high), float(candle.low),
            float(candle.close), float(candle.volume),
        ))
        ordered.append(ordered_item)
        by_instrument.setdefault(instrument, []).append(ordered_item)

    ordered.sort(key=lambda item: (item.candle.timestamp, item.instrument_id))
    bars_at: dict[tuple[str, datetime], Candle] = {}
    for instrument, instrument_bars in by_instrument.items():
        instrument_bars.sort(key=lambda item: item.candle.timestamp)
        for prior, current in zip(instrument_bars, instrument_bars[1:]):
            if current.candle.timestamp - prior.candle.timestamp != delta:
                raise PaperReplayError(
                    f"market-data gap for {instrument}: "
                    f"{prior.candle.timestamp.isoformat()} -> {current.candle.timestamp.isoformat()}"
                )
        for item in instrument_bars:
            bars_at[(instrument, item.candle.timestamp)] = item.candle

    seen_decisions: set[tuple[str, tuple[str, int | str]]] = set()
    ordered_decisions = []
    for decision in decisions:
        if not isinstance(decision, PortfolioDecision):
            raise PaperReplayError("decisions must be canonical PortfolioDecision records")
        instrument = decision.instrument_id
        if (not isinstance(instrument, str) or not instrument
                or instrument.strip() != instrument):
            raise PaperReplayError("signal instrument ID must be nonempty and canonical")
        if (not isinstance(decision.strategy_id, str) or not decision.strategy_id
                or decision.strategy_id.strip() != decision.strategy_id):
            raise PaperReplayError("signal strategy ID must be nonempty and canonical")
        if instrument not in by_instrument:
            raise PaperReplayError(f"signal instrument has no market stream: {instrument}")
        signal_key = (instrument, _typed_id(decision.signal_id))
        if signal_key in seen_decisions:
            raise PaperReplayError("duplicate signal identity")
        seen_decisions.add(signal_key)
        available = _utc(decision.available_at, "signal available_at")
        source_time = available - delta
        source = bars_at.get((instrument, source_time))
        execution = bars_at.get((instrument, available))
        if source is None:
            raise PaperReplayError("signal has no exact completed source candle")
        if execution is None:
            raise PaperReplayError("signal has no exact next-candle execution opportunity")
        for label, value in (("confidence", decision.confidence),
                             ("risk budget", decision.risk_budget_usdt),
                             ("reference price", decision.reference_price),
                             ("stop price", decision.stop_price)):
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value)):
                raise PaperReplayError(f"signal {label} must be finite numeric data")
        if not 0 <= decision.confidence <= 1 or decision.risk_budget_usdt <= 0:
            raise PaperReplayError("signal confidence or risk budget is outside its valid range")
        if abs(float(decision.reference_price) - source.close) > reference_tolerance_abs:
            raise PaperReplayError("signal reference price differs from the source candle close")
        direction = getattr(decision.direction, "value", decision.direction)
        if direction not in {"long", "short"}:
            raise PaperReplayError("signal direction must be long or short")
        if (decision.reference_price <= 0 or decision.stop_price <= 0
                or (decision.take_profit is not None and (
                    isinstance(decision.take_profit, bool)
                    or not isinstance(decision.take_profit, (int, float))
                    or not math.isfinite(decision.take_profit)
                    or decision.take_profit <= 0
                ))):
            raise PaperReplayError("signal price fields must be finite and positive")
        side = Side(direction)
        if ((side is Side.LONG and decision.stop_price >= decision.reference_price)
                or (side is Side.SHORT and decision.stop_price <= decision.reference_price)):
            raise PaperReplayError("signal stop is on the wrong side of its reference price")
        if decision.take_profit is not None and (
            (side is Side.LONG and decision.take_profit <= decision.reference_price)
            or (side is Side.SHORT and decision.take_profit >= decision.reference_price)
        ):
            raise PaperReplayError("signal target is on the wrong side of its reference price")
        provenance = decision.provenance
        if (not isinstance(provenance, DecisionProvenance)
                or not isinstance(provenance.origin, str) or not provenance.origin.strip()
                or not isinstance(provenance.schema_version, str) or not provenance.schema_version.strip()
                or not isinstance(provenance.artifact_sha256, str)
                or len(provenance.artifact_sha256) != 64):
            raise PaperReplayError("signal provenance is missing or malformed")
        try:
            int(provenance.artifact_sha256, 16)
        except ValueError as exc:
            raise PaperReplayError("signal provenance hash is malformed") from exc
        ordered_decisions.append(decision)
    ordered_decisions.sort(key=lambda item: (
        _utc(item.available_at, "signal available_at"), item.instrument_id,
        item.strategy_id,
        *_typed_id(item.signal_id),
    ))
    return tuple(ordered), tuple(ordered_decisions)


def _decision_record(decision: PortfolioDecision) -> dict[str, Any]:
    return {
        "strategy_id": decision.strategy_id,
        "instrument_id": decision.instrument_id,
        "direction": str(getattr(decision.direction, "value", decision.direction)),
        "confidence": decision.confidence,
        "risk_budget_usdt": decision.risk_budget_usdt,
        "signal_id": decision.signal_id,
        "available_at": _utc(decision.available_at, "signal available_at").isoformat(),
        "reference_price": decision.reference_price,
        "stop_price": decision.stop_price,
        "take_profit": decision.take_profit,
        "provenance": asdict(decision.provenance) if decision.provenance else None,
    }


def _input_digest(bars, decisions) -> str:
    body = {
        "bars": [{
            "instrument_id": bar.instrument_id,
            "timestamp": _utc(bar.candle.timestamp, "market timestamp").isoformat(),
            "open": bar.candle.open, "high": bar.candle.high,
            "low": bar.candle.low, "close": bar.candle.close,
            "volume": bar.candle.volume,
        } for bar in bars],
        "decisions": [_decision_record(item) for item in decisions],
    }
    return hashlib.sha256(_canonical_json(body)).hexdigest()


def _timeline_bytes(bars, decisions, simulation, interval_minutes: int) -> bytes:
    """Merge source and simulator events with close/availability/open phases."""
    timeline: list[tuple[datetime, int, int, dict[str, Any]]] = []
    sequence = 0
    step = timedelta(minutes=interval_minutes)
    by_market_time = {
        (bar.instrument_id, _utc(bar.candle.timestamp, "market timestamp")): bar.candle
        for bar in bars
    }
    for bar in bars:
        candle = bar.candle
        stamp = _utc(candle.timestamp, "market timestamp")
        prior = by_market_time.get((bar.instrument_id, stamp - step))
        timeline.append((stamp, 2, sequence, {
            "event_type": "MARKET_CANDLE_OPEN", "timestamp": stamp.isoformat(),
            "instrument_id": bar.instrument_id, "open_price": candle.open,
            "prior_completed_volume": prior.volume if prior is not None else None,
        }))
        sequence += 1
        timeline.append((stamp + step, 0, sequence, {
            "event_type": "MARKET_CANDLE_CLOSE", "timestamp": (stamp + step).isoformat(),
            "candle_open_timestamp": stamp.isoformat(),
            "instrument_id": bar.instrument_id,
            "ohlcv": {"open": candle.open, "high": candle.high, "low": candle.low,
                      "close": candle.close, "volume": candle.volume},
        }))
        sequence += 1
    for decision in decisions:
        available = _utc(decision.available_at, "signal available_at")
        timeline.append((available, 1, sequence, {
            "event_type": "SIGNAL_AVAILABLE", "timestamp": available.isoformat(),
            "source_signal_timestamp": (available - step).isoformat(),
            "instrument_id": decision.instrument_id,
            "strategy_id": decision.strategy_id,
            "signal_id": decision.signal_id,
            "direction": str(getattr(decision.direction, "value", decision.direction)),
            "confidence": decision.confidence,
        }))
        sequence += 1
    for index, event in enumerate(simulation.events):
        stamp = _utc(event.timestamp, "simulator event timestamp")
        timeline.append((stamp, 3, index, {
            "event_type": event.event_type, "timestamp": stamp.isoformat(),
            "instrument_id": event.instrument_id,
            "signal_id": event.signal_id, "order_id": event.order_id,
            "detail": event.detail,
        }))
    timeline.sort(key=lambda item: (item[0], item[1], item[2]))
    lines = []
    for ordinal, (stamp, phase, seq, record) in enumerate(timeline):
        record["timeline_sequence"] = ordinal
        record["phase_order"] = phase
        lines.append(_canonical_json(record) + b"\n")
    return b"".join(lines)


def run_portfolio_paper_replay(
    bars: Sequence[MarketBar], decisions: Sequence[PortfolioDecision], *,
    output_path: str | Path, config: PortfolioRiskConfig | None = None,
    interval_minutes: int = 15, input_hashes: Mapping[str, str] | None = None,
    replay_context: Mapping[str, Any] | None = None,
    input_name: str = "canonical_replay_events",
    reference_tolerance_abs: float = 1e-8,
    _configuration_sha_override: str | None = None,
) -> PaperReplayOutcome:
    """Run an explicit canonical event stream and publish one immutable report."""
    bars, decisions = validate_replay_inputs(
        bars, decisions, interval_minutes=interval_minutes,
        reference_tolerance_abs=reference_tolerance_abs,
    )
    config = config or PortfolioRiskConfig(candle_minutes=interval_minutes)
    if config.candle_minutes != interval_minutes:
        raise PaperReplayError("portfolio candle_minutes must equal replay interval")
    input_digest = _input_digest(bars, decisions)
    source_input_hashes = dict(input_hashes or {"canonical_event_stream_sha256": input_digest})
    for name, value in source_input_hashes.items():
        if not isinstance(name, str) or not isinstance(value, str) or len(value) != 64:
            raise PaperReplayError("every replay input identity must have a SHA-256 digest")
        try:
            int(value, 16)
        except ValueError as exc:
            raise PaperReplayError("every replay input identity must have a SHA-256 digest") from exc
    config_object = asdict(config)
    config_sha = _configuration_sha_override or hashlib.sha256(
        _canonical_json(config_object),
    ).hexdigest()
    source_commit, source_dirty, source_hashes = _source_revision(
        Path(__file__).resolve().parent.parent,
    )
    simulation = ConcurrentPortfolioSimulator(config).run(bars, decisions)
    replay_sha = hashlib.sha256(_canonical_json({
        "schema_version": REPLAY_SCHEMA,
        "input_digest": input_digest,
        "input_hashes": source_input_hashes,
        "configuration_sha256": config_sha,
        "simulation_sha256": simulation.deterministic_sha256,
    })).hexdigest()
    timeline = _timeline_bytes(bars, decisions, simulation, interval_minutes)
    extra_files = {"replay_event_history.jsonl": timeline}
    manifest_extra = {
        "replay": {
            "schema_version": REPLAY_SCHEMA,
            "replay_sha256": replay_sha,
            "portfolio_configuration": config_object,
            "portfolio_configuration_sha256": config_sha,
            "input_hashes": dict(sorted(source_input_hashes.items())),
            "canonical_event_input_sha256": input_digest,
            "interval_minutes": interval_minutes,
            "event_ordering": [
                "completed_candle_close", "signal_available_at_close",
                "next_candle_open", "canonical_simulator_event_sequence",
            ],
            "simulator_execution_sequence": [
                "gap_exits_and_safety", "existing_pending_orders",
                "simultaneous_decision_batch_and_deterministic_allocation",
                "intrabar_exits", "funding", "close_mark_and_safety",
            ],
            "simulator_timestamp_convention": "simulator lifecycle timestamps retain candle-open labels; exact intrabar timestamps are not inferred from OHLC",
            "signal_execution_rule": "available_at must equal source candle close and an exact next-candle open; no fallback or delayed execution",
            "market_gap_policy": "reject any missing interval within each instrument stream",
            "failure_policy": "no complete report is published; inspect and remove only the run-specific hidden staging directory before retry",
            "account_lifecycle": "one standalone full-span run with a fresh ledger; no resume, append, or implicit recovery of prior halted accounts",
            "paper_only": True,
            "exchange_connectivity": False,
            "forward_outcomes_accessed": False,
            "context": dict(replay_context or {}),
        },
    }
    artifacts = _build_artifacts(
        simulation, config, input_digest, config_sha, source_commit,
        source_dirty, source_hashes, input_name, bars, decisions,
        extra_files=extra_files, manifest_extra=manifest_extra,
    )
    report_path = publish_report_artifacts(
        output_path, artifacts, input_digest + config_sha + source_commit + replay_sha,
    )
    return PaperReplayOutcome(simulation, report_path, replay_sha)


def replay_frozen_signal_files(
    *, signal_csv_path: str | Path, metadata_path: str | Path,
    candle_csv_path: str | Path, input_manifest_path: str | Path,
    output_path: str | Path, config: PortfolioRiskConfig | None = None,
    risk_budget_usdt: float | None = None,
    ingestion_config: FrozenSignalIngestionConfig | None = None,
    configuration_file_sha256: str | None = None,
) -> PaperReplayOutcome:
    """Verify and replay the committed signal/candle byte streams read-only."""
    ingestion = ingest_frozen_signals(
        signal_csv_path=signal_csv_path, metadata_path=metadata_path,
        candle_csv_path=candle_csv_path, input_manifest_path=input_manifest_path,
        config=ingestion_config,
    )
    interval = int(ingestion.manifest["candle_interval_minutes"])
    config = config or PortfolioRiskConfig(candle_minutes=interval)
    if config.candle_minutes != interval:
        raise PaperReplayError("portfolio candle_minutes must match frozen input manifest")
    budget = config.max_entry_risk_usdt if risk_budget_usdt is None else risk_budget_usdt
    if (isinstance(budget, bool) or not isinstance(budget, (int, float))
            or not math.isfinite(budget) or budget <= 0):
        raise PaperReplayError("risk_budget_usdt must be finite and positive")
    decisions = tuple(decision_from_frozen_signal(
        signal, risk_budget_usdt=float(budget),
    ) for signal in ingestion.signals)
    bars = tuple(MarketBar(ingestion.manifest["configuration"].get("instrument_id", "BTCUSDT"), candle)
                 for candle in ingestion.candles)
    input_hashes = {
        name: record["sha256"] for name, record in ingestion.manifest["inputs"].items()
    }
    input_hashes["input_manifest_sha256"] = ingestion.manifest["input_manifest_sha256"]
    if configuration_file_sha256 is not None:
        input_hashes["configuration_file_sha256"] = configuration_file_sha256
    config_record = {
        "portfolio": asdict(config), "risk_budget_usdt": float(budget),
        "configuration_file_sha256": configuration_file_sha256,
    }
    config_sha = hashlib.sha256(_canonical_json(config_record)).hexdigest()
    context = {
        "ingestion_manifest": dict(ingestion.manifest),
        "risk_budget_usdt_per_signal": float(budget),
        "input_date_range_utc": ingestion.manifest["date_range_utc"],
        "selected_signal_count": len(ingestion.signals),
        "raw_signal_row_count": ingestion.manifest["total_raw_rows"],
        "excluded_nonselected_count": ingestion.manifest["excluded_nonselected_rows"],
    }
    # Keep the effective per-decision risk budget in the configuration digest.
    outcome = run_portfolio_paper_replay(
        bars, decisions, output_path=output_path, config=config,
        interval_minutes=interval, input_hashes=input_hashes,
        replay_context=context, input_name="verified_frozen_signal_capture",
        reference_tolerance_abs=(ingestion_config or FrozenSignalIngestionConfig()).reference_price_tolerance_abs,
        _configuration_sha_override=config_sha,
    )
    return outcome


def _config_from_file(path: Path | None) -> tuple[PortfolioRiskConfig | None, str | None]:
    if path is None:
        return None, None
    try:
        raw = path.read_bytes()
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=lambda pairs: _unique_pairs(pairs))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PaperReplayError(f"cannot read config JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise PaperReplayError("configuration root must be a JSON object")
    config = _load_configuration(doc)
    return config, hashlib.sha256(raw).hexdigest()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PaperReplayError(f"duplicate JSON config key: {key}")
        result[key] = value
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay verified frozen signals through Athena's shared paper portfolio simulator.",
    )
    parser.add_argument("--signals", required=True, type=Path)
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--candles", required=True, type=Path)
    parser.add_argument("--input-manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--config", type=Path,
                        help="optional strict JSON PortfolioRiskConfig object")
    parser.add_argument("--risk-budget-usdt", type=float,
                        help="per-signal requested risk budget (defaults to config max_entry_risk_usdt)")
    args = parser.parse_args(argv)
    try:
        config, config_file_sha = _config_from_file(args.config)
        outcome = replay_frozen_signal_files(
            signal_csv_path=args.signals, metadata_path=args.metadata,
            candle_csv_path=args.candles, input_manifest_path=args.input_manifest,
            output_path=args.output, config=config,
            risk_budget_usdt=args.risk_budget_usdt,
            configuration_file_sha256=config_file_sha,
        )
    except (PaperReplayError, FrozenSignalInputError, PortfolioCliError,
            ValueError, OSError, AssertionError) as exc:
        print(f"paper replay rejected: {exc}", file=sys.stderr)
        return 2
    print(outcome.report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
