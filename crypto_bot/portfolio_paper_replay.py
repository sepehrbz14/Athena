"""Chronological offline paper replay through Athena's shared portfolio engine.

This module adapts immutable, already-produced signals and completed candles to
the canonical portfolio simulator. It has no exchange client, strategy
generation path, future-outcome input, or alternate execution/accounting code.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
from enum import Enum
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
    MarketDataGap,
    MarketBar,
    PortfolioDecision,
    PortfolioRiskConfig,
    decision_from_frozen_signal,
)


UTC = timezone.utc
REPLAY_SCHEMA = "athena.shared_account_paper_replay.v1"


class MarketGapPolicy(str, Enum):
    """Versioned replay continuity choices; strict remains the default."""

    STRICT_CONTINUITY_V1 = "strict-continuity.v1"
    FLAT_ACCOUNT_CONTINUATION_V1 = "flat-account-continuation.v1"


GAP_AWARE_POLICY_STATUS = "PROPOSED_NOT_AUTHORIZED_FOR_HISTORICAL_USE"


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
    gap_policy: MarketGapPolicy = MarketGapPolicy.STRICT_CONTINUITY_V1,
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
    try:
        gap_policy = MarketGapPolicy(gap_policy)
    except (TypeError, ValueError) as exc:
        raise PaperReplayError("unknown market-gap policy") from exc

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
                if gap_policy is MarketGapPolicy.STRICT_CONTINUITY_V1:
                    raise PaperReplayError(
                        f"market-data gap for {instrument}: "
                        f"{prior.candle.timestamp.isoformat()} -> {current.candle.timestamp.isoformat()}"
                    )
        for item in instrument_bars:
            bars_at[(instrument, item.candle.timestamp)] = item.candle

    seen_decisions: set[tuple[str, tuple[str, int | str]]] = set()
    ordered_decisions = []
    gap_windows = [
        (instrument, prior.candle.timestamp, current.candle.timestamp)
        for instrument, instrument_bars in by_instrument.items()
        for prior, current in zip(
            sorted(instrument_bars, key=lambda item: item.candle.timestamp),
            sorted(instrument_bars, key=lambda item: item.candle.timestamp)[1:],
        )
        if current.candle.timestamp - prior.candle.timestamp != delta
    ]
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
            is_gap_unavailable = (
                gap_policy is MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1
                and any(
                    gap_instrument == instrument
                    and previous < available < following
                    for gap_instrument, previous, following in gap_windows
                )
            )
            if not is_gap_unavailable:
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


def _market_gaps(bars: Sequence[MarketBar], interval_minutes: int) -> tuple[MarketDataGap, ...]:
    """Describe only observed timestamp discontinuities, never filling them."""
    delta = timedelta(minutes=interval_minutes)
    by_instrument: dict[str, list[MarketBar]] = {}
    for item in bars:
        by_instrument.setdefault(item.instrument_id, []).append(item)
    gaps: list[MarketDataGap] = []
    for instrument in sorted(by_instrument):
        rows = sorted(by_instrument[instrument], key=lambda item: item.candle.timestamp)
        for previous, following in zip(rows, rows[1:]):
            elapsed = following.candle.timestamp - previous.candle.timestamp
            if elapsed > delta:
                intervals = elapsed.total_seconds() / delta.total_seconds()
                if not intervals.is_integer():
                    raise PaperReplayError("market-data gap is not an integer number of intervals")
                gaps.append(MarketDataGap(
                    instrument, previous.candle.timestamp, following.candle.timestamp,
                    int(intervals) - 1,
                ))
    return tuple(sorted(gaps, key=lambda gap: (gap.next_timestamp, gap.instrument_id)))


def _gap_signal_evidence(signal_path: str | Path, expected_sha256: str) -> dict[str, Any]:
    """Summarize gap tags from the exact admitted signal bytes, without outcomes."""
    try:
        raw = Path(signal_path).read_bytes()
    except OSError as exc:
        raise PaperReplayError("cannot reread hash-pinned signal bytes for gap audit") from exc
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise PaperReplayError("signal bytes changed after frozen input admission")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="strict")))
        fields = set(reader.fieldnames or ())
        required = {
            "signal_id", "timestamp", "available_at", "gap_id", "ensemble_selected",
            "feature_readiness", "regime_allowed",
        }
        if not required.issubset(fields):
            raise PaperReplayError("gap-aware replay requires the captured gap/readiness evidence columns")
        tagged = selected = selected_feature_ready = selected_regime_allowed = 0
        gap_ids: set[str] = set()
        selected_records: list[dict[str, Any]] = []
        for row in reader:
            raw_gap = (row.get("gap_id") or "").strip()
            if not raw_gap:
                continue
            try:
                if int(raw_gap) <= 0:
                    raise ValueError
            except ValueError as exc:
                raise PaperReplayError("captured gap_id must be a positive integer") from exc
            tagged += 1
            gap_ids.add(raw_gap)
            if row.get("ensemble_selected") not in {"true", "True"}:
                continue
            selected += 1
            readiness = json.loads(row["feature_readiness"])
            if not isinstance(readiness, dict):
                raise PaperReplayError("captured feature_readiness is not an object")
            if all(value is True for key, value in readiness.items() if key != "regime_known"):
                selected_feature_ready += 1
            if row.get("regime_allowed") in {"true", "True"}:
                selected_regime_allowed += 1
            selected_records.append({
                "signal_id": int(row["signal_id"]),
                "gap_id": int(raw_gap),
                "timestamp": row["timestamp"],
                "available_at": row["available_at"],
                "feature_readiness": readiness,
                "regime_allowed": row["regime_allowed"] in {"true", "True"},
            })
    except (UnicodeError, csv.Error, json.JSONDecodeError, TypeError, KeyError) as exc:
        raise PaperReplayError("captured gap/readiness evidence is malformed") from exc
    return {
        "source_signal_sha256": expected_sha256,
        "gap_tagged_rows": tagged,
        "ensemble_selected_gap_rows": selected,
        "selected_gap_rows_feature_ready": selected_feature_ready,
        "selected_gap_rows_regime_allowed": selected_regime_allowed,
        "gap_ids": sorted(gap_ids),
        "selected_gap_signal_records": sorted(
            selected_records, key=lambda record: (record["available_at"], record["signal_id"]),
        ),
        "stale_volume_after_gap_field_present": "stale_volume_after_gap" in fields,
        "eligibility_policy": "existing_ensemble_selected_capture;canonical_execution_checks_prior_volume",
        "forward_outcomes_accessed": False,
    }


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
    gap_policy: MarketGapPolicy = MarketGapPolicy.STRICT_CONTINUITY_V1,
    _configuration_sha_override: str | None = None,
) -> PaperReplayOutcome:
    """Run an explicit canonical event stream and publish one immutable report."""
    bars, decisions = validate_replay_inputs(
        bars, decisions, interval_minutes=interval_minutes,
        reference_tolerance_abs=reference_tolerance_abs,
        gap_policy=gap_policy,
    )
    gap_policy = MarketGapPolicy(gap_policy)
    gaps = (_market_gaps(bars, interval_minutes)
            if gap_policy is MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1 else ())
    bar_keys = {
        (bar.instrument_id, bar.candle.timestamp.astimezone(UTC)) for bar in bars
    }
    unavailable_decision_ids = frozenset(
        decision.decision_id for decision in decisions
        if (decision.instrument_id, _utc(decision.available_at, "signal available_at")) not in bar_keys
        and any(
            gap.instrument_id == decision.instrument_id
            and gap.previous_timestamp < _utc(decision.available_at, "signal available_at")
            < gap.next_timestamp
            for gap in gaps
        )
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
    if _configuration_sha_override is not None:
        config_sha = _configuration_sha_override
    elif gap_policy is MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1:
        config_sha = hashlib.sha256(_canonical_json({
            "portfolio": config_object,
            "market_gap_policy": gap_policy.value,
        })).hexdigest()
    else:
        # Preserve the historical strict-policy config digest exactly.
        config_sha = hashlib.sha256(_canonical_json(config_object)).hexdigest()
    source_commit, source_dirty, source_hashes = _source_revision(
        Path(__file__).resolve().parent.parent,
    )
    simulation = ConcurrentPortfolioSimulator(config).run(
        bars, decisions, market_gaps=gaps,
        unavailable_decision_ids=unavailable_decision_ids,
    )
    replay_sha = hashlib.sha256(_canonical_json({
        "schema_version": REPLAY_SCHEMA,
        "input_digest": input_digest,
        "input_hashes": source_input_hashes,
        "configuration_sha256": config_sha,
        "market_gap_policy": gap_policy.value,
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
            "market_gap_policy": gap_policy.value,
            "market_gap_policy_status": (
                GAP_AWARE_POLICY_STATUS
                if gap_policy is MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1
                else "FROZEN_STRICT_DEFAULT"
            ),
            "market_gap_count": len(gaps),
            "market_gaps": [
                {
                    "instrument_id": gap.instrument_id,
                    "previous_observed_timestamp": gap.previous_timestamp.isoformat(),
                    "next_observed_timestamp": gap.next_timestamp.isoformat(),
                    "missing_intervals": gap.missing_intervals,
                } for gap in gaps
            ],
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
    output_path: str | Path, readiness_request_path: str | Path,
    gate_evidence_path: str | Path, trust_bundle_path: str | Path,
    config: PortfolioRiskConfig | None = None,
    risk_budget_usdt: float | None = None,
    ingestion_config: FrozenSignalIngestionConfig | None = None,
    configuration_file_sha256: str | None = None,
    gap_policy: MarketGapPolicy = MarketGapPolicy.STRICT_CONTINUITY_V1,
) -> PaperReplayOutcome:
    """Verify fail-closed governance gates, then replay exact committed inputs.

    The readiness request and six signed authority records are checked before
    frozen signal admission or portfolio execution. A readiness check alone
    never starts a replay.
    """
    from .evaluation_readiness import (
        TRUST_HASH_ENV, _json_no_duplicates, consume_one_run_authorization,
        check_readiness, load_external_trust_bundle,
    )
    request_path = Path(readiness_request_path).expanduser().absolute()
    evidence_path = Path(gate_evidence_path).expanduser().absolute()
    if request_path.is_symlink() or not request_path.is_file():
        raise PaperReplayError("signed readiness request is missing or unsafe")
    if evidence_path.is_symlink() or not evidence_path.is_file():
        raise PaperReplayError("signed readiness evidence is missing or unsafe")
    try:
        request_bytes = request_path.read_bytes()
        request = _json_no_duplicates(request_bytes, "readiness request")
        trust_bytes = load_external_trust_bundle(
            trust_bundle_path, Path(__file__).resolve().parents[1],
        )
    except (OSError, ValueError) as exc:
        raise PaperReplayError(f"cannot load trusted evaluation gate evidence: {exc}") from exc
    # Determine the frozen interval from the original manifest solely to create
    # the exact effective configuration digest used in the signed request.
    try:
        manifest_path = Path(input_manifest_path).expanduser().absolute()
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise OSError("original input manifest is missing, non-regular, or a symlink")
        manifest_bytes = manifest_path.read_bytes()
        input_manifest = _json_no_duplicates(manifest_bytes, "original input manifest")
        interval = int(input_manifest["candle_interval_minutes"])
    except Exception as exc:
        raise PaperReplayError("original frozen input manifest is unavailable or malformed") from exc
    config = config or PortfolioRiskConfig(candle_minutes=interval)
    if config.candle_minutes != interval:
        raise PaperReplayError("portfolio candle_minutes must match frozen input manifest")
    budget = config.max_entry_risk_usdt if risk_budget_usdt is None else risk_budget_usdt
    if (isinstance(budget, bool) or not isinstance(budget, (int, float))
            or not math.isfinite(budget) or budget <= 0):
        raise PaperReplayError("risk_budget_usdt must be finite and positive")
    config_record = {
        "portfolio": asdict(config), "risk_budget_usdt": float(budget),
        "configuration_file_sha256": configuration_file_sha256,
        "market_gap_policy": MarketGapPolicy(gap_policy).value,
    }
    config_sha = hashlib.sha256(_canonical_json(config_record)).hexdigest()
    path_binding = {
        "signals_path": signal_csv_path, "metadata_path": metadata_path,
        "candles_path": candle_csv_path, "input_manifest_path": input_manifest_path,
        "output_path": output_path,
    }
    for field, actual in path_binding.items():
        if Path(request.get(field, "")).expanduser().absolute() != Path(actual).expanduser().absolute():
            raise PaperReplayError(f"readiness request {field} does not match replay invocation")
    normalized_config_record = _json_no_duplicates(
        _canonical_json(config_record), "effective replay configuration",
    )
    if (request.get("configuration_record") != normalized_config_record
            or request.get("configuration_sha256") != config_sha
            or request.get("gap_policy") != MarketGapPolicy(gap_policy).value):
        raise PaperReplayError("readiness request configuration/policy does not match replay invocation")
    try:
        result = check_readiness(
            request_bytes=request_bytes, evidence_bytes=evidence_path.read_bytes(),
            trust_bundle_bytes=trust_bytes,
            expected_trust_bundle_sha256=os.environ.get(TRUST_HASH_ENV),
            repo_root=Path(__file__).resolve().parents[1],
        )
    except Exception as exc:
        raise PaperReplayError(f"evaluation readiness verification failed closed: {exc}") from exc
    if result.status != "READY":
        raise PaperReplayError("evaluation readiness is NO_GO: " + ",".join(result.blockers))
    try:
        authorization_consumption_sha256 = consume_one_run_authorization(
            request_sha256=result.binding["request_sha256"],
            evaluation_id=str(request["evaluation_id"]),
            source_commit=str(request["source_commit"]),
            repo_root=Path(__file__).resolve().parents[1],
            expected_ledger_locator=str(result.binding["authorization_ledger_locator"]),
        )
    except Exception as exc:
        raise PaperReplayError(f"one-run authorization could not be consumed: {exc}") from exc
    ingestion = ingest_frozen_signals(
        signal_csv_path=signal_csv_path, metadata_path=metadata_path,
        candle_csv_path=candle_csv_path, input_manifest_path=input_manifest_path,
        config=ingestion_config,
    )
    verified_input_hashes = result.binding.get("input_hashes", {})
    verified_manifest_hash = result.binding.get("input_manifest_sha256")
    ingested_input_hashes = {
        name: record["sha256"] for name, record in ingestion.manifest["inputs"].items()
    }
    if (ingestion.manifest.get("input_manifest_sha256") != verified_manifest_hash
            or any(ingested_input_hashes.get(name) != verified_input_hashes.get(name)
                   for name in ("signals", "metadata", "candles"))):
        raise PaperReplayError("frozen input bytes changed between readiness verification and ingestion")
    decisions = tuple(decision_from_frozen_signal(
        signal, risk_budget_usdt=float(budget),
    ) for signal in ingestion.signals)
    bars = tuple(MarketBar(ingestion.manifest["configuration"].get("instrument_id", "BTCUSDT"), candle)
                 for candle in ingestion.candles)
    input_hashes = {
        name: record["sha256"] for name, record in ingestion.manifest["inputs"].items()
    }
    input_hashes["input_manifest_sha256"] = ingestion.manifest["input_manifest_sha256"]
    input_hashes["readiness_request_sha256"] = hashlib.sha256(request_bytes).hexdigest()
    input_hashes["readiness_evidence_sha256"] = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
    input_hashes["trust_bundle_sha256"] = hashlib.sha256(trust_bytes).hexdigest()
    input_hashes["authorization_consumption_sha256"] = authorization_consumption_sha256
    if configuration_file_sha256 is not None:
        input_hashes["configuration_file_sha256"] = configuration_file_sha256
    config_record = {
        "portfolio": asdict(config), "risk_budget_usdt": float(budget),
        "configuration_file_sha256": configuration_file_sha256,
        "market_gap_policy": MarketGapPolicy(gap_policy).value,
    }
    config_sha = hashlib.sha256(_canonical_json(config_record)).hexdigest()
    context = {
        "ingestion_manifest": dict(ingestion.manifest),
        "risk_budget_usdt_per_signal": float(budget),
        "input_date_range_utc": ingestion.manifest["date_range_utc"],
        "selected_signal_count": len(ingestion.signals),
        "raw_signal_row_count": ingestion.manifest["total_raw_rows"],
        "excluded_nonselected_count": ingestion.manifest["excluded_nonselected_rows"],
        "evaluation_readiness": result.as_dict(),
    }
    if MarketGapPolicy(gap_policy) is MarketGapPolicy.FLAT_ACCOUNT_CONTINUATION_V1:
        context["gap_signal_evidence"] = _gap_signal_evidence(
            signal_csv_path, ingestion.manifest["inputs"]["signals"]["sha256"],
        )
    # Keep the effective per-decision risk budget in the configuration digest.
    outcome = run_portfolio_paper_replay(
        bars, decisions, output_path=output_path, config=config,
        interval_minutes=interval, input_hashes=input_hashes,
        replay_context=context, input_name="verified_frozen_signal_capture",
        reference_tolerance_abs=(ingestion_config or FrozenSignalIngestionConfig()).reference_price_tolerance_abs,
        _configuration_sha_override=config_sha,
        gap_policy=gap_policy,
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
    parser.add_argument("--readiness-request", required=True, type=Path)
    parser.add_argument("--gate-evidence", required=True, type=Path)
    parser.add_argument("--trust-bundle", required=True, type=Path,
                        help="external trust bundle pinned by ATHENA_EVALUATION_GATE_TRUST_BUNDLE_SHA256")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--config", type=Path,
                        help="optional strict JSON PortfolioRiskConfig object")
    parser.add_argument("--risk-budget-usdt", type=float,
                        help="per-signal requested risk budget (defaults to config max_entry_risk_usdt)")
    parser.add_argument(
        "--market-gap-policy",
        choices=[policy.value for policy in MarketGapPolicy],
        default=MarketGapPolicy.STRICT_CONTINUITY_V1.value,
        help=("continuity policy; flat-account-continuation.v1 is proposed and "
              "not authorized for historical use"),
    )
    args = parser.parse_args(argv)
    try:
        config, config_file_sha = _config_from_file(args.config)
        outcome = replay_frozen_signal_files(
            signal_csv_path=args.signals, metadata_path=args.metadata,
            candle_csv_path=args.candles, input_manifest_path=args.input_manifest,
            output_path=args.output, config=config,
            readiness_request_path=args.readiness_request,
            gate_evidence_path=args.gate_evidence,
            trust_bundle_path=args.trust_bundle,
            risk_budget_usdt=args.risk_budget_usdt,
            configuration_file_sha256=config_file_sha,
            gap_policy=MarketGapPolicy(args.market_gap_policy),
        )
    except (PaperReplayError, FrozenSignalInputError, PortfolioCliError,
            ValueError, OSError, AssertionError) as exc:
        print(f"paper replay rejected: {exc}", file=sys.stderr)
        return 2
    print(outcome.report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
