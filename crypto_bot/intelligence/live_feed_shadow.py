"""Fail-closed bridge from finalized Binance candles to the I0-I4 shadow stack.

The bridge never creates portfolio state. When no canonical read-only
PortfolioSnapshot provider is configured, it records I0/I1 results and marks
I2-I4 unavailable for that candle.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Protocol, Sequence

from ..market_data_feed import AppendOnlyCapture, FeedEvent, FeedHealthAssessment
from ..models import Candle
from ..portfolio_simulator import PortfolioRiskConfig, PortfolioSnapshot
from .capability_registry import CapabilityRegistry
from .contracts import AssessmentState, EvidenceQualification, IntelligenceSnapshot
from .cross_layer_readiness import CrossLayerReadinessAssessment
from .momentum import MomentumEstimator
from .multi_signal import extract_multisignal
from .orchestration import (ComponentRegistration, ExistingEstimatorAdapter,
                            InferenceContext, IntelligenceOrchestrator)
from .portfolio_context import PortfolioContextAssessment
from .regime import RegimeDetector
from .risk_policy_context import RiskPolicyContextAssessment
from .strategy_selection import StrategySelectionAssessment, StrategySelectionEngine
from .trend import TrendDetector
from .unified_shadow_pipeline import (I0I4ShadowPipeline,
                                      UnifiedShadowPipelineAssessment)
from .volatility import VolatilityEstimator

UTC = timezone.utc
OUTCOME_SCHEMA_VERSION = "athena.live_feed_i0_i4_shadow_outcome.v1"
MANIFEST_SCHEMA_VERSION = "athena.live_feed_i0_i4_shadow_manifest.v1"
_HEX = frozenset("0123456789abcdef")
_STAGES = ("I0", "I1", "I2", "I3", "I4")


def _utc(value: datetime, field: str) -> None:
    if (not isinstance(value, datetime) or value.tzinfo is None
            or value.utcoffset() != timedelta(0)):
        raise ValueError(f"{field} must be timezone-aware UTC")


def _iso(value: datetime) -> str:
    _utc(value, "timestamp")
    return value.isoformat().replace("+00:00", "Z")


def _parse_utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("captured timestamp must use canonical UTC Z form")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    _utc(parsed, "captured timestamp")
    return parsed


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _is_sha(value: object, *, optional: bool = False) -> bool:
    if optional and value is None:
        return True
    return (isinstance(value, str) and len(value) == 64
            and all(character in _HEX for character in value))


def _config_body(value: object) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return value
    return {"type": type(value).__qualname__}


class _MultiSignalEntryPoint:
    __slots__ = ()

    def extract(self, candles: Sequence[Candle]):
        return extract_multisignal(candles)


def build_research_i0_orchestrator() -> IntelligenceOrchestrator:
    """Register the five existing inference entry points at research-only level."""
    entries = (
        ("btc.regime", RegimeDetector(), "predict", ()),
        ("btc.volatility", VolatilityEstimator(), "predict", ()),
        ("btc.trend", TrendDetector(), "predict", ()),
        ("btc.momentum", MomentumEstimator(), "measure", ()),
        ("btc.multi_signal", _MultiSignalEntryPoint(), "extract", ()),
    )
    registry = CapabilityRegistry()
    orchestrator = IntelligenceOrchestrator(registry)
    for component_id, estimator, method, call_options in entries:
        capability = registry.get(component_id)
        configuration = {"entrypoint": method, "options": call_options,
                         "configuration": _config_body(getattr(estimator, "config", {}))}
        configuration_sha256 = _sha(_canonical(configuration))
        adapter = ExistingEstimatorAdapter(
            component_id, capability.version, capability.artifact_sha256,
            configuration_sha256, EvidenceQualification.RESEARCH_ONLY,
            estimator, method, call_options,
        )
        orchestrator.register(ComponentRegistration(
            component_id, capability.version, capability.artifact_sha256,
            configuration_sha256, EvidenceQualification.RESEARCH_ONLY,
            adapter, max_input_age_seconds=0,
        ))
    return orchestrator


@dataclass(frozen=True, slots=True)
class FeedQuality:
    """Point-in-time feed diagnostics copied into each outcome."""

    state: str
    clock_sync_status: str
    clock_offset_ms: float | None
    clock_uncertainty_ms: float | None
    event_to_receipt_delay_ms: float | None
    reference_age_seconds: float | None
    missing_intervals: int = 0
    duplicate_events: int = 0
    invalid_events: int = 0
    out_of_order_events: int = 0

    def __post_init__(self) -> None:
        if self.state not in {"healthy", "degraded", "stale", "unavailable", "accepted_by_feed"}:
            raise ValueError("unknown feed health state")
        if not self.clock_sync_status:
            raise ValueError("clock synchronization status is required")
        for name in ("clock_offset_ms", "clock_uncertainty_ms", "event_to_receipt_delay_ms",
                     "reference_age_seconds"):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value)):
                raise ValueError(f"{name} must be finite or null")
        if (self.clock_uncertainty_ms is not None and self.clock_uncertainty_ms < 0
                or self.reference_age_seconds is not None and self.reference_age_seconds < 0):
            raise ValueError("clock uncertainty and reference age cannot be negative")
        for name in ("missing_intervals", "duplicate_events", "invalid_events", "out_of_order_events"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "clock_sync_status": self.clock_sync_status,
            "clock_offset_ms": self.clock_offset_ms,
            "clock_uncertainty_ms": self.clock_uncertainty_ms,
            "event_to_receipt_delay_ms": self.event_to_receipt_delay_ms,
            "reference_age_seconds": self.reference_age_seconds,
            "missing_intervals": self.missing_intervals,
            "duplicate_events": self.duplicate_events,
            "invalid_events": self.invalid_events,
            "out_of_order_events": self.out_of_order_events,
        }


@dataclass(frozen=True, slots=True)
class PortfolioContextInput:
    """A real, immutable simulator snapshot and its matching config, if available."""

    snapshot: PortfolioSnapshot
    risk_config: PortfolioRiskConfig | None = None

    def __post_init__(self) -> None:
        if type(self.snapshot) is not PortfolioSnapshot:
            raise TypeError("portfolio provider must return the exact canonical PortfolioSnapshot")
        if self.risk_config is not None:
            if type(self.risk_config) is not PortfolioRiskConfig:
                raise TypeError("risk config must use the canonical PortfolioRiskConfig type")
            if self.snapshot.risk_config_sha256 != self.risk_config.canonical_sha256:
                raise ValueError("portfolio snapshot and risk configuration provenance differ")


class PortfolioSnapshotProvider(Protocol):
    """Read-only adapter supplied only when a genuine snapshot source exists."""

    def snapshot_at(self, timestamp: datetime) -> PortfolioContextInput | None: ...


@dataclass(frozen=True, slots=True)
class LiveFeedShadowOutcome:
    input_idempotency_key: str
    input_capture_record_sha256: str
    dataset_id: str
    manifest_sha256: str
    instrument_id: str
    venue: str
    candle_open_timestamp: datetime
    candle_close_timestamp: datetime
    latest_source_observation_timestamp: datetime
    latest_input_availability_timestamp: datetime
    assessment_timestamp: datetime
    feed_quality: FeedQuality
    stage_statuses: tuple[tuple[str, str], ...]
    reason_codes: tuple[str, ...]
    i0_snapshot: IntelligenceSnapshot | None = None
    i1_assessment: StrategySelectionAssessment | None = None
    pipeline_assessment: UnifiedShadowPipelineAssessment | None = None
    selected_strategy_id: None = None
    actionable: bool = False
    shadow_only: bool = True
    status: str = "unavailable"
    schema_version: str = OUTCOME_SCHEMA_VERSION
    outcome_id: str = ""

    def __post_init__(self) -> None:
        if self.schema_version != OUTCOME_SCHEMA_VERSION:
            raise ValueError("unsupported feed shadow outcome schema")
        if self.status not in {"completed", "unavailable", "failed"}:
            raise ValueError("invalid feed shadow outcome status")
        if self.selected_strategy_id is not None or self.actionable is not False or self.shadow_only is not True:
            raise ValueError("feed integration outputs are permanently shadow-only and abstaining")
        for field in ("candle_open_timestamp", "candle_close_timestamp",
                      "latest_source_observation_timestamp", "latest_input_availability_timestamp",
                      "assessment_timestamp"):
            _utc(getattr(self, field), field)
        if not (self.candle_open_timestamp < self.candle_close_timestamp
                and self.latest_source_observation_timestamp <= self.latest_input_availability_timestamp
                <= self.assessment_timestamp):
            raise ValueError("feed input timestamps violate point-in-time ordering")
        if not all(isinstance(value, str) and value.strip()
                   for value in (self.input_idempotency_key, self.dataset_id, self.instrument_id, self.venue)):
            raise ValueError("feed outcome identities are required")
        if not _is_sha(self.input_capture_record_sha256) or not _is_sha(self.manifest_sha256):
            raise ValueError("feed outcome provenance must be canonical SHA-256")
        if type(self.stage_statuses) is not tuple or type(self.reason_codes) is not tuple:
            raise TypeError("outcome collections must be immutable tuples")
        if any(type(item) is not tuple or len(item) != 2
               or not all(isinstance(part, str) and part for part in item)
               for item in self.stage_statuses):
            raise TypeError("stage statuses must be immutable string pairs")
        if any(not isinstance(reason, str) or not reason for reason in self.reason_codes):
            raise TypeError("reason codes must be nonempty strings")
        if tuple(name for name, _ in self.stage_statuses) != _STAGES:
            raise ValueError("stage statuses must contain I0 through I4 exactly once and in order")
        if any(status not in {"completed", "unavailable", "blocked", "failed"}
               for _, status in self.stage_statuses):
            raise ValueError("invalid pipeline stage status")
        if type(self.feed_quality) is not FeedQuality:
            raise TypeError("feed quality must be the canonical immutable contract")
        if self.i0_snapshot is not None and type(self.i0_snapshot) is not IntelligenceSnapshot:
            raise TypeError("I0 output must use the canonical IntelligenceSnapshot contract")
        if self.i1_assessment is not None and type(self.i1_assessment) is not StrategySelectionAssessment:
            raise TypeError("I1 output must use the canonical StrategySelectionAssessment contract")
        if self.pipeline_assessment is not None:
            if type(self.pipeline_assessment) is not UnifiedShadowPipelineAssessment:
                raise TypeError("pipeline output must use the canonical I0-I4 contract")
            if self.i0_snapshot is not self.pipeline_assessment.i0_snapshot:
                raise ValueError("outcome I0 identity must come from the pipeline assessment")
            if self.i1_assessment is not self.pipeline_assessment.i1_assessment:
                raise ValueError("outcome I1 identity must come from the pipeline assessment")
            if any(status != "completed" for _, status in self.stage_statuses):
                raise ValueError("complete pipeline output requires every stage to have run")
        if (self.i0_snapshot is None) != (self.i1_assessment is None):
            raise ValueError("I0 and I1 outputs must be present together")
        if self.status == "completed" and self.pipeline_assessment is None:
            raise ValueError("completed status requires a complete I0-I4 pipeline result")
        if self.status == "failed" and not any("error" in reason for reason in self.reason_codes):
            raise ValueError("failed outcomes require an explicit error reason")
        body = self._body()
        expected = _sha(_canonical(body))
        if self.outcome_id and self.outcome_id != expected:
            raise ValueError("feed shadow outcome identity mismatch")
        object.__setattr__(self, "outcome_id", expected)

    def _body(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "input_idempotency_key": self.input_idempotency_key,
            "input_capture_record_sha256": self.input_capture_record_sha256,
            "dataset_id": self.dataset_id,
            "manifest_sha256": self.manifest_sha256,
            "instrument_id": self.instrument_id,
            "venue": self.venue,
            "candle_open_timestamp": _iso(self.candle_open_timestamp),
            "candle_close_timestamp": _iso(self.candle_close_timestamp),
            "latest_source_observation_timestamp": _iso(self.latest_source_observation_timestamp),
            "latest_input_availability_timestamp": _iso(self.latest_input_availability_timestamp),
            "assessment_timestamp": _iso(self.assessment_timestamp),
            "feed_quality": self.feed_quality.to_dict(),
            "stage_statuses": {name: status for name, status in self.stage_statuses},
            "reason_codes": list(self.reason_codes),
            "i0_snapshot": None if self.i0_snapshot is None else self.i0_snapshot.to_dict(),
            "i1_assessment": None if self.i1_assessment is None else self.i1_assessment.to_dict(),
            "pipeline_assessment": (None if self.pipeline_assessment is None
                                    else self.pipeline_assessment.to_dict()),
            "selected_strategy_id": None,
            "actionable": False,
            "shadow_only": True,
            "status": self.status,
            "outcome_id": "",
        }

    def to_dict(self) -> dict[str, Any]:
        body = self._body()
        body["outcome_id"] = self.outcome_id
        return body


def build_session_manifest(*, started_at_utc: datetime, source_kind: str,
                           integration_commit: str, source_capture_sha256: str | None = None,
                           source_summary_sha256: str | None = None) -> dict[str, Any]:
    _utc(started_at_utc, "session start")
    if source_kind not in {"prospective_live", "accepted_capture_replay"}:
        raise ValueError("unsupported shadow session source")
    if not integration_commit or any(character.isspace() for character in integration_commit):
        raise ValueError("integration source commit is required")
    if source_kind == "accepted_capture_replay" and (
            not _is_sha(source_capture_sha256) or not _is_sha(source_summary_sha256)):
        raise ValueError("capture replay requires verified capture and summary hashes")
    body = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "venue": "BINANCE_USDM",
        "instrument_id": "BINANCE_USDM:BTCUSDT:PERPETUAL",
        "exchange_symbol": "BTCUSDT",
        "interval": "15m",
        "source_kind": source_kind,
        "started_at_utc": _iso(started_at_utc),
        "integration_commit": integration_commit,
        "stream_url": "wss://fstream.binance.com/market/ws/btcusdt@kline_15m",
        "source_capture_sha256": source_capture_sha256,
        "source_summary_sha256": source_summary_sha256,
        "portfolio_context_policy": "no_snapshot_means_i2_i4_unavailable; never synthesize",
        "evidence_qualification": "research_only",
        "actionability": "shadow_only",
    }
    manifest_sha = _sha(_canonical(body))
    return {**body, "dataset_id": f"binance-usdm-btcusdt-15m-{manifest_sha[:16]}",
            "manifest_sha256": manifest_sha}


class ShadowOutcomeJournal:
    """Append-only idempotent outcome journal built on the accepted capture chain."""

    def __init__(self, root: Path, manifest: dict[str, Any]):
        self.capture = AppendOnlyCapture(Path(root))
        self.manifest_sha256 = manifest["manifest_sha256"]
        rows = self._rows()
        prior = [row["payload"]["manifest"] for row in rows if row.get("kind") == "shadow_manifest"]
        if not prior:
            if self.capture.record_count:
                raise ValueError("outcome journal has records but no shadow manifest")
            self.capture.append("shadow_manifest", {"manifest": manifest})
        elif len(prior) != 1 or prior[0] != manifest:
            raise ValueError("existing outcome journal manifest does not match this run")
        self._outcomes: dict[str, dict[str, Any]] = {}
        for row in self._rows():
            if row.get("kind") != "pipeline_outcome":
                continue
            record = row["payload"]
            outcome = record["outcome"]
            key = outcome["input_idempotency_key"]
            if key in self._outcomes:
                raise ValueError("duplicate input identity in shadow journal")
            self._outcomes[key] = record

    def _rows(self) -> list[dict[str, Any]]:
        if not self.capture.log_path.exists():
            return []
        return [json.loads(line) for line in self.capture.log_path.read_text(encoding="utf-8").splitlines()]

    def get(self, input_key: str) -> dict[str, Any] | None:
        return self._outcomes.get(input_key)

    def record(self, outcome: LiveFeedShadowOutcome, *, processing_duration_ms: float) -> tuple[bool, dict[str, Any]]:
        if not math.isfinite(processing_duration_ms) or processing_duration_ms < 0:
            raise ValueError("processing duration must be finite and nonnegative")
        existing = self._outcomes.get(outcome.input_idempotency_key)
        if existing is not None:
            previous = existing["outcome"]
            if (previous["input_capture_record_sha256"] != outcome.input_capture_record_sha256
                    or previous["outcome_id"] != outcome.outcome_id):
                raise ValueError("same candle identity was presented with changed source or output")
            return False, existing
        record = {"outcome": outcome.to_dict(), "processing_duration_ms": processing_duration_ms}
        self.capture.append("pipeline_outcome", record)
        self._outcomes[outcome.input_idempotency_key] = record
        return True, record


class FeedToI0I4ShadowBridge:
    """Run existing I0-I4 contracts over accepted candles without any trading authority."""

    def __init__(self, orchestrator: IntelligenceOrchestrator, manifest: dict[str, Any],
                 journal: ShadowOutcomeJournal,
                 portfolio_provider: PortfolioSnapshotProvider | None = None):
        if type(orchestrator) is not IntelligenceOrchestrator:
            raise TypeError("bridge requires canonical IntelligenceOrchestrator")
        if journal.manifest_sha256 != manifest.get("manifest_sha256"):
            raise ValueError("journal and bridge manifest identities differ")
        if portfolio_provider is not None and not callable(getattr(portfolio_provider, "snapshot_at", None)):
            raise TypeError("portfolio provider must implement read-only snapshot_at(timestamp)")
        self.orchestrator = orchestrator
        self.manifest = manifest
        self.journal = journal
        self.portfolio_provider = portfolio_provider
        self._selection = StrategySelectionEngine()

    def process(self, event: FeedEvent, candles: Sequence[Candle], input_record_sha256: str,
                feed_quality: FeedQuality) -> LiveFeedShadowOutcome:
        if type(event) is not FeedEvent or not event.completed:
            raise ValueError("bridge accepts only canonical completed feed events")
        for name in ("event_time_utc", "candle_open_utc", "candle_close_utc", "local_receipt_utc"):
            _utc(getattr(event, name), name)
        if (event.instrument != "BTCUSDT" or event.interval != "15m"
                or self.manifest["venue"] != "BINANCE_USDM"):
            raise ValueError("feed instrument/venue/interval mismatch")
        if not _is_sha(input_record_sha256):
            raise ValueError("accepted feed record identity must be SHA-256")
        if not candles or type(candles[-1]) is not Candle:
            raise ValueError("completed candle history is required")
        if candles[-1].timestamp != event.candle_open_utc:
            raise ValueError("latest candle does not match the completed feed event")
        if any(type(candle) is not Candle for candle in candles):
            raise TypeError("intelligence input must contain canonical Candle values")
        if any(not isinstance(candle.timestamp, datetime) or candle.timestamp.tzinfo is None
               or candle.timestamp.utcoffset() != timedelta(0)
               for candle in candles):
            return self._unavailable(event, input_record_sha256, feed_quality,
                                     "candle_history_timestamp_not_utc", None, None)
        for candle in candles:
            values = (candle.open, candle.high, candle.low, candle.close)
            if (not all(isinstance(value, (int, float)) and not isinstance(value, bool)
                        and math.isfinite(value) and value > 0 for value in values)
                    or (candle.volume is not None and
                        (not isinstance(candle.volume, (int, float)) or isinstance(candle.volume, bool)
                         or not math.isfinite(candle.volume) or candle.volume < 0))
                    or candle.low > min(candle.open, candle.close)
                    or candle.high < max(candle.open, candle.close)):
                return self._unavailable(event, input_record_sha256, feed_quality,
                                         "candle_history_values_invalid", None, None)
        opened = event.candle_open_utc
        if (opened.minute % 15 or opened.second or opened.microsecond
                or event.candle_close_utc != opened + timedelta(minutes=15)):
            return self._unavailable(event, input_record_sha256, feed_quality,
                                     "candle_interval_mismatch", None, None)
        interval = timedelta(minutes=15)
        for previous, current in zip(candles, candles[1:]):
            difference = current.timestamp - previous.timestamp
            if difference <= timedelta(0):
                return self._unavailable(event, input_record_sha256, feed_quality,
                                         "candle_history_out_of_order_or_duplicate", None, None)
            if difference != interval:
                return self._unavailable(event, input_record_sha256, feed_quality,
                                         "candle_history_gap", None, None)
        if feed_quality.state not in {"healthy", "accepted_by_feed"}:
            return self._unavailable(event, input_record_sha256, feed_quality,
                                     "feed_quality_not_healthy", None, None)
        if (feed_quality.clock_sync_status != "synchronized"
                or feed_quality.clock_offset_ms is None
                or feed_quality.clock_uncertainty_ms is None
                or feed_quality.clock_uncertainty_ms > 1_000
                or abs(feed_quality.clock_offset_ms) > 2_000):
            return self._unavailable(event, input_record_sha256, feed_quality,
                                     "clock_reference_unavailable_or_out_of_bounds", None, None)
        source_timestamp = event.event_time_utc - timedelta(milliseconds=feed_quality.clock_offset_ms)
        available_at = event.local_receipt_utc
        if source_timestamp > available_at:
            return self._unavailable(event, input_record_sha256, feed_quality,
                                     "source_timestamp_after_local_availability", None, None)
        context = InferenceContext(
            self.manifest["dataset_id"], self.manifest["manifest_sha256"],
            self.manifest["instrument_id"], self.manifest["venue"], available_at,
            source_timestamp, available_at, tuple(candles), None,
        )
        try:
            portfolio_input = (None if self.portfolio_provider is None
                               else self.portfolio_provider.snapshot_at(available_at))
            if portfolio_input is not None:
                if type(portfolio_input) is not PortfolioContextInput:
                    raise TypeError("portfolio provider must return canonical PortfolioContextInput")
                if portfolio_input.snapshot.timestamp != available_at:
                    raise ValueError("portfolio snapshot timestamp must equal feed assessment time")
                context = InferenceContext(
                    context.dataset_id, context.manifest_sha256, context.instrument_id,
                    context.venue, context.as_of, context.latest_source_observation_timestamp,
                    context.latest_input_availability_timestamp, context.input_data,
                    portfolio_input.snapshot,
                )
                pipeline = I0I4ShadowPipeline(self.orchestrator)
                assessment = pipeline.run(context, self.manifest["instrument_id"],
                                          portfolio_input.risk_config)
                return LiveFeedShadowOutcome(
                    event.idempotency_key, input_record_sha256, context.dataset_id,
                    context.manifest_sha256, context.instrument_id, context.venue,
                    event.candle_open_utc, event.candle_close_utc, source_timestamp,
                    available_at, available_at, feed_quality,
                    tuple((name, "completed") for name in _STAGES), (),
                    assessment.i0_snapshot, assessment.i1_assessment, assessment,
                    status="completed",
                )
            i0 = self.orchestrator.run(context)
            i1 = self._selection.assess(i0)
            reasons = ("portfolio_snapshot_unavailable",)
            return LiveFeedShadowOutcome(
                event.idempotency_key, input_record_sha256, context.dataset_id,
                context.manifest_sha256, context.instrument_id, context.venue,
                event.candle_open_utc, event.candle_close_utc, source_timestamp,
                available_at, available_at, feed_quality,
                (("I0", "completed"), ("I1", "completed"),
                 ("I2", "unavailable"), ("I3", "unavailable"), ("I4", "unavailable")),
                reasons, i0, i1, status="unavailable",
            )
        except Exception as exc:
            return self._unavailable(event, input_record_sha256, feed_quality,
                                     f"pipeline_error:{type(exc).__name__}", None, None,
                                     failed=True)

    def _unavailable(self, event: FeedEvent, record_sha: str, quality: FeedQuality,
                     reason: str, i0: IntelligenceSnapshot | None,
                     i1: StrategySelectionAssessment | None, *, failed: bool = False) -> LiveFeedShadowOutcome:
        source = event.event_time_utc
        if quality.clock_offset_ms is not None:
            source -= timedelta(milliseconds=quality.clock_offset_ms)
        if source > event.local_receipt_utc:
            source = event.local_receipt_utc
        return LiveFeedShadowOutcome(
            event.idempotency_key, record_sha, self.manifest["dataset_id"],
            self.manifest["manifest_sha256"], self.manifest["instrument_id"],
            self.manifest["venue"], event.candle_open_utc, event.candle_close_utc,
            source, event.local_receipt_utc, event.local_receipt_utc, quality,
            tuple((name, "failed" if failed and name != "I0" else "unavailable")
                  for name in _STAGES), (reason,), i0, i1,
            status="failed" if failed else "unavailable",
        )


def feed_quality_from_health(health: FeedHealthAssessment, *, reference_age_seconds: float | None = None) -> FeedQuality:
    return FeedQuality(
        health.state.value, health.clock_sync_status, health.exchange_clock_offset_ms,
        health.clock_offset_uncertainty_ms, health.event_to_receipt_delay_ms,
        health.clock_reference_age_seconds if reference_age_seconds is None else reference_age_seconds,
        health.missing_interval_count, health.duplicate_count,
        health.invalid_event_count, health.out_of_order_count,
    )


def validate_capture_chain(root: Path) -> tuple[list[dict[str, Any]], str]:
    """Read-only verification; unlike recovery, this never rewrites a checkpoint."""
    root = Path(root)
    capture_path, checkpoint_path = root / "capture.jsonl", root / "checkpoint.json"
    if not capture_path.is_file() or not checkpoint_path.is_file():
        raise ValueError("capture and checkpoint are both required")
    records: list[dict[str, Any]] = []
    previous = "0" * 64
    with capture_path.open("rb") as stream:
        for line_number, raw in enumerate(stream, 1):
            if not raw.endswith(b"\n"):
                raise ValueError(f"truncated capture record at line {line_number}")
            row = json.loads(raw)
            supplied = row.pop("record_hash", None)
            if row.get("previous_hash") != previous or supplied != _sha(_canonical(row)):
                raise ValueError(f"capture chain mismatch at line {line_number}")
            previous = supplied
            records.append({**row, "record_hash": supplied})
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    if checkpoint != {"record_count": len(records), "last_record_hash": previous, "schema_version": 1}:
        raise ValueError("capture checkpoint mismatch")
    return records, previous


def _event_from_record(value: dict[str, Any]) -> FeedEvent:
    return FeedEvent(
        _parse_utc(value["event_time_utc"]), _parse_utc(value["candle_open_utc"]),
        _parse_utc(value["candle_close_utc"]), _parse_utc(value["local_receipt_utc"]),
        value["instrument"], value["interval"], float(value["open"]), float(value["high"]),
        float(value["low"]), float(value["close"]), float(value["volume"]), value["completed"],
    )


def replay_accepted_capture(source_root: Path, source_summary_path: Path,
                            output_root: Path, integration_commit: str,
                            portfolio_provider: PortfolioSnapshotProvider | None = None) -> dict[str, Any]:
    """Replay only verified canonical completed candles from a prior live capture."""
    source_root, source_summary_path, output_root = map(Path, (source_root, source_summary_path, output_root))
    output_root = output_root.expanduser().resolve()
    repository_root = Path(__file__).resolve().parents[2]
    if output_root == repository_root or repository_root in output_root.parents:
        raise ValueError("replay output must be outside the repository")
    records, terminal = validate_capture_chain(source_root)
    source_capture_sha = _sha((source_root / "capture.jsonl").read_bytes())
    summary_bytes = source_summary_path.read_bytes()
    summary = json.loads(summary_bytes)
    if (summary.get("schema_version") != "athena.live_feed_observation.v1"
            or summary.get("capture_chain_verified") is not True
            or summary.get("capture_sha256") != source_capture_sha
            or summary.get("capture_record_count") != len(records)
            or summary.get("capture_terminal_hash") != terminal):
        raise ValueError("source summary does not bind to the verified capture")
    if output_root.exists() and any(output_root.iterdir()):
        raise ValueError("replay output directory must be empty; refusing to overwrite evidence")
    output_root.mkdir(parents=True, exist_ok=True)
    capture_metadata = next((row["payload"] for row in records if row["kind"] == "capture_metadata"), None)
    if capture_metadata is None or (capture_metadata.get("venue"), capture_metadata.get("instrument"),
                                    capture_metadata.get("interval")) != ("BINANCE_USDM", "BTCUSDT", "15m"):
        raise ValueError("capture is not the accepted Binance USD-M BTCUSDT 15m feed")
    session_start = _parse_utc(capture_metadata["prospective_start_utc"])
    manifest = build_session_manifest(
        started_at_utc=session_start, source_kind="accepted_capture_replay",
        integration_commit=integration_commit, source_capture_sha256=source_capture_sha,
        source_summary_sha256=_sha(summary_bytes),
    )
    _atomic_write(output_root / "session_manifest.json", _canonical(manifest) + b"\n")
    journal = ShadowOutcomeJournal(output_root / "outcomes", manifest)
    orchestrator = build_research_i0_orchestrator()
    bridge = FeedToI0I4ShadowBridge(orchestrator, manifest, journal, portfolio_provider)
    clock_samples = summary.get("clock_sync_samples", [])
    candles: list[Candle] = []
    outcomes: list[dict[str, Any]] = []
    bad_integrity_seen = False
    integrity_counts = {"missing_intervals": 0, "duplicate": 0,
                        "invalid": 0, "out_of_order": 0}
    seen_candle_keys: set[str] = set()
    previous_candle_open: datetime | None = None
    for row in records:
        if row["kind"] == "integrity_event":
            reason = row["payload"].get("reason")
            if reason != "clock_sync_failed":
                bad_integrity_seen = True
            if reason == "missing_intervals":
                integrity_counts["missing_intervals"] += int(row["payload"].get("count", 1))
            elif reason == "duplicate":
                integrity_counts["duplicate"] += 1
            elif reason == "out_of_order":
                integrity_counts["out_of_order"] += 1
            elif reason != "clock_sync_failed":
                integrity_counts["invalid"] += 1
        if row["kind"] != "candle":
            continue
        payload = row["payload"]
        event = _event_from_record(payload["event"])
        if event.idempotency_key != payload["idempotency_key"] or not event.completed:
            raise ValueError("canonical feed candle identity/completion mismatch")
        if event.idempotency_key in seen_candle_keys:
            raise ValueError("duplicate completed candle identity in accepted capture")
        if previous_candle_open is not None and event.candle_open_utc <= previous_candle_open:
            raise ValueError("out-of-order completed candle in accepted capture")
        seen_candle_keys.add(event.idempotency_key)
        previous_candle_open = event.candle_open_utc
        candle = event.candle()
        canonical = payload["canonical_candle"]
        if (canonical.get("timestamp") != _iso(candle.timestamp)
                or any(canonical.get(key) != getattr(candle, key)
                       for key in ("open", "high", "low", "close", "volume"))):
            raise ValueError("canonical candle does not match source event")
        candles.append(candle)
        sample = None
        for candidate in clock_samples:
            measured = _parse_utc(candidate["measured_at_utc"])
            if measured <= event.local_receipt_utc:
                sample = candidate
            else:
                break
        if sample is None:
            quality = FeedQuality("unavailable", "unavailable", None, None, None, None)
        else:
            offset = float(sample["offset_ms"])
            uncertainty = float(sample["uncertainty_ms"])
            sample_at = _parse_utc(sample["measured_at_utc"])
            age = max(0.0, (event.local_receipt_utc - sample_at).total_seconds())
            delay = (event.local_receipt_utc - event.event_time_utc).total_seconds() * 1000 + offset
            quality = FeedQuality(
                "degraded" if bad_integrity_seen else (
                    "accepted_by_feed" if uncertainty <= 1_000 and abs(offset) <= 2_000 and age <= 120
                    else "stale"),
                "synchronized" if age <= 120 and uncertainty <= 1_000 else "stale",
                offset, uncertainty, delay, age,
                integrity_counts["missing_intervals"], integrity_counts["duplicate"],
                integrity_counts["invalid"], integrity_counts["out_of_order"],
            )
        existing = journal.get(event.idempotency_key)
        if existing is not None:
            outcomes.append(existing["outcome"])
            continue
        started = __import__("time").perf_counter_ns()
        outcome = bridge.process(event, tuple(candles), row["record_hash"], quality)
        elapsed = (__import__("time").perf_counter_ns() - started) / 1_000_000
        _, record = journal.record(outcome, processing_duration_ms=elapsed)
        outcomes.append(record["outcome"])
    journal.capture.verify()
    payloads = [row["outcome"] for row in journal._outcomes.values()]
    report = {
        "schema_version": "athena.live_feed_i0_i4_replay_report.v1",
        "source_capture_sha256": source_capture_sha,
        "source_capture_terminal_hash": terminal,
        "source_capture_record_count": len(records),
        "manifest_sha256": manifest["manifest_sha256"],
        "dataset_id": manifest["dataset_id"],
        "input_candles": len(candles),
        "outcome_count": len(outcomes),
        "unique_outcome_ids": len({outcome["outcome_id"] for outcome in outcomes}),
        "i0_i1_recorded": sum(outcome["i0_snapshot"] is not None for outcome in outcomes),
        "full_i0_i4_count": sum(outcome["pipeline_assessment"] is not None for outcome in outcomes),
        "unavailable_outcome_count": sum(outcome["status"] == "unavailable" for outcome in outcomes),
        "failed_outcome_count": sum(outcome["status"] == "failed" for outcome in outcomes),
        "selected_strategy_id_always_null": all(outcome["selected_strategy_id"] is None for outcome in outcomes),
        "actionable_always_false": all(outcome["actionable"] is False for outcome in outcomes),
        "outcome_ids": [outcome["outcome_id"] for outcome in outcomes],
        "journal_capture_sha256": _sha(journal.capture.log_path.read_bytes()),
        "journal_terminal_hash": journal.capture.previous_hash,
        "journal_record_count": journal.capture.record_count,
        "journal_chain_verified": journal.capture.verify(),
        "processing_duration_ms": [row["processing_duration_ms"] for row in journal._outcomes.values()],
        "source_scope_note": "Previously captured operational feed data; not independent evidence or a performance evaluation.",
    }
    _atomic_write(output_root / "replay_report.json",
                  (json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    return report


def run_live_shadow(output_root: Path, *, duration_seconds: int = 86_400,
                    integration_commit: str, retry_grace_seconds: int = 300,
                    portfolio_provider: PortfolioSnapshotProvider | None = None) -> dict[str, Any]:
    """Observe Binance and journal an outcome for each accepted completed candle.

    The acceptance CLI requires 24 hours. The shorter lower-level duration is
    intentionally unavailable here so an operational run cannot be mistaken
    for the requested observation.
    """
    import statistics
    import time
    from ..market_data_feed import BinanceUsdM15mFeed, FeedConfig

    if duration_seconds < 86_400:
        raise ValueError("live shadow acceptance requires at least 86400 seconds")
    if retry_grace_seconds <= 0:
        raise ValueError("retry grace must be positive")
    output_root = Path(output_root).expanduser().resolve()
    repository_root = Path(__file__).resolve().parents[2]
    if output_root == repository_root or repository_root in output_root.parents:
        raise ValueError("prospective shadow output must be outside the repository")
    if output_root.exists() and any(output_root.iterdir()):
        raise ValueError("live shadow output directory must be empty")
    output_root.mkdir(parents=True, exist_ok=True)
    started_at = datetime.now(UTC)
    manifest = build_session_manifest(
        started_at_utc=started_at, source_kind="prospective_live",
        integration_commit=integration_commit,
    )
    _atomic_write(output_root / "session_manifest.json", _canonical(manifest) + b"\n")
    feed = BinanceUsdM15mFeed(FeedConfig(started_at, output_root / "feed"))
    journal = ShadowOutcomeJournal(output_root / "outcomes", manifest)
    bridge = FeedToI0I4ShadowBridge(build_research_i0_orchestrator(), manifest,
                                    journal, portfolio_provider)
    history: list[Candle] = []
    for row in validate_capture_chain(feed.config.output_root)[0]:
        if row["kind"] == "candle":
            history.append(_event_from_record(row["payload"]["event"]).candle())
    clock_samples: list[dict[str, Any]] = []
    clock_sync_errors: list[dict[str, str]] = []
    connection_intervals: list[dict[str, Any]] = []
    connection_state: dict[str, Any] = {
        "current_started_monotonic": None,
        "first_connection_monotonic": None,
        "last_disconnected_monotonic": None,
    }
    latency_ms: list[float] = []
    integration_errors: list[dict[str, str]] = []
    integration_failure = False
    original_connection_changed = feed.connection_changed

    def connection_changed(connected: bool, at_utc: datetime, *, unexpected: bool = False) -> None:
        now = time.monotonic()
        if connected:
            connection_state["current_started_monotonic"] = now
            if connection_state["first_connection_monotonic"] is None:
                connection_state["first_connection_monotonic"] = now
            connection_state["last_disconnected_monotonic"] = None
            connection_intervals.append({"connected_at_utc": _iso(at_utc), "disconnected_at_utc": None,
                                         "unexpected": False, "connected_seconds": None})
        else:
            current = connection_state["current_started_monotonic"]
            if current is not None:
                connection_intervals[-1]["disconnected_at_utc"] = _iso(at_utc)
                connection_intervals[-1]["unexpected"] = bool(unexpected)
                connection_intervals[-1]["connected_seconds"] = max(0.0, now - current)
                connection_state["current_started_monotonic"] = None
                connection_state["last_disconnected_monotonic"] = now
        original_connection_changed(connected, at_utc, unexpected=unexpected)

    feed.connection_changed = connection_changed
    original_process_message = feed.process_message

    def process_message(message: dict[str, Any], receipt_time_utc: datetime) -> str:
        nonlocal integration_failure
        result = original_process_message(message, receipt_time_utc)
        if result != "accepted":
            return result
        try:
            event = feed.normalize(message, receipt_time_utc)
            history.append(event.candle())
            capture_record_hash = feed.capture.previous_hash
            quality = feed_quality_from_health(
                feed.health(receipt_time_utc),
                reference_age_seconds=feed.clock_reference_age_seconds(),
            )
            started = time.perf_counter_ns()
            outcome = bridge.process(event, tuple(history), capture_record_hash, quality)
            elapsed = (time.perf_counter_ns() - started) / 1_000_000
            journal.record(outcome, processing_duration_ms=elapsed)
            latency_ms.append(elapsed)
        except Exception as exc:
            integration_errors.append({"at_utc": _iso(receipt_time_utc),
                                       "error_type": type(exc).__name__})
            try:
                feed.capture.append("shadow_integration_error", {
                    "at_utc": _iso(receipt_time_utc), "error_type": type(exc).__name__,
                    "input_candle_open_utc": (message.get("k", {}).get("t")
                                                if isinstance(message, dict) else None),
                })
            except Exception:
                pass
            integration_failure = True
            feed.persistence_status = "failed"
        return result

    feed.process_message = process_message

    def clock_sync():
        try:
            reference = feed.synchronize_clock()
            clock_samples.append({
                "measured_at_utc": _iso(reference.measured_at_utc),
                "offset_ms": reference.offset_ms,
                "uncertainty_ms": reference.uncertainty_ms,
                "round_trip_ms": reference.round_trip_ms,
            })
            return reference
        except Exception as exc:
            clock_sync_errors.append({"at_utc": _iso(datetime.now(UTC)),
                                      "error_type": type(exc).__name__})
            raise

    process_started_monotonic = time.monotonic()

    def should_stop() -> bool:
        if integration_failure:
            return True
        first = connection_state["first_connection_monotonic"]
        if first is not None:
            return time.monotonic() - first >= duration_seconds
        last_disconnect = connection_state["last_disconnected_monotonic"]
        anchor = process_started_monotonic if last_disconnect is None else last_disconnect
        return time.monotonic() - anchor >= retry_grace_seconds

    interrupted = False
    try:
        feed.run_public(should_stop, clock_sync=clock_sync)
    except KeyboardInterrupt:
        interrupted = True
        if feed.connected:
            feed.connection_changed(False, datetime.now(UTC))
    ended_at = datetime.now(UTC)
    end_monotonic = time.monotonic()
    first_connection = connection_state["first_connection_monotonic"]
    observation_seconds = 0.0 if first_connection is None else max(0.0, end_monotonic - first_connection)
    for interval in connection_intervals:
        if interval["connected_seconds"] is None:
            started = connection_state["current_started_monotonic"]
            interval["connected_seconds"] = (0.0 if started is None else max(0.0, end_monotonic - started))
    outcome_records = list(journal._outcomes.values())
    outcomes = [row["outcome"] for row in outcome_records]
    feed_capture_verified = feed.capture.verify()
    journal_verified = journal.capture.verify()
    durations = [row["processing_duration_ms"] for row in outcome_records]
    durations_sorted = sorted(durations)
    percentile = lambda p: (None if not durations_sorted else durations_sorted[
        min(len(durations_sorted) - 1, int(math.ceil(p * len(durations_sorted)) - 1))])
    capture_kind_counts, captured_candle_keys = _capture_summary(feed.capture.log_path)
    outcome_keys = set(journal._outcomes)
    missing_outcome_keys = sorted(set(captured_candle_keys) - outcome_keys)
    stage_status_counts = {
        stage: {status: sum(dict(outcome["stage_statuses"]).get(stage) == status for outcome in outcomes)
                for status in ("completed", "unavailable", "blocked", "failed")}
        for stage in _STAGES
    }
    i1_status_counts: dict[str, int] = {}
    for outcome in outcomes:
        if outcome["i1_assessment"] is not None:
            status = outcome["i1_assessment"]["status"]
            i1_status_counts[status] = i1_status_counts.get(status, 0) + 1
    i4_readiness_counts: dict[str, int] = {}
    for outcome in outcomes:
        if outcome["pipeline_assessment"] is not None:
            state = outcome["pipeline_assessment"]["i4_assessment"]["readiness_state"]
            i4_readiness_counts[state] = i4_readiness_counts.get(state, 0) + 1
    summary = {
        "schema_version": "athena.live_feed_i0_i4_shadow_observation.v1",
        "manifest": manifest,
        "started_at_utc": _iso(started_at),
        "ended_at_utc": _iso(ended_at),
        "requested_observation_seconds": duration_seconds,
        "observation_seconds_from_first_connection": observation_seconds,
        "observation_target_reached": observation_seconds >= duration_seconds,
        "interrupted_by_operator": interrupted,
        "integration_failure_stop_requested": integration_failure,
        "feed_capture": {
            "records": feed.capture.record_count,
            "terminal_hash": feed.capture.previous_hash,
            "capture_sha256": _sha(feed.capture.log_path.read_bytes()),
            "checkpoint_sha256": _sha(feed.capture.checkpoint_path.read_bytes()),
            "chain_verified": feed_capture_verified,
            "raw_events": capture_kind_counts.get("raw_event", 0),
            "finalized_candles": len(captured_candle_keys),
            "all_finalized_candles_have_outcomes": not missing_outcome_keys,
            "unmatched_finalized_candle_keys": missing_outcome_keys,
        },
        "outcome_journal": {
            "records": journal.capture.record_count,
            "terminal_hash": journal.capture.previous_hash,
            "journal_sha256": _sha(journal.capture.log_path.read_bytes()),
            "checkpoint_sha256": _sha(journal.capture.checkpoint_path.read_bytes()),
            "chain_verified": journal_verified,
        },
        "pipeline": {
            "outcomes": len(outcomes),
            "completed_i0_i4": sum(outcome["pipeline_assessment"] is not None for outcome in outcomes),
            "recorded_i0_i1": sum(outcome["i0_snapshot"] is not None for outcome in outcomes),
            "unavailable": sum(outcome["status"] == "unavailable" for outcome in outcomes),
            "failed": sum(outcome["status"] == "failed" for outcome in outcomes),
            "stage_status_counts": stage_status_counts,
            "i1_status_counts": i1_status_counts,
            "i4_readiness_counts": i4_readiness_counts,
            "i0_state_counts": _assessment_state_counts(outcomes),
            "i1_abstentions": sum(outcome["i1_assessment"] is not None
                                  and outcome["i1_assessment"]["status"] == "abstain" for outcome in outcomes),
            "selected_strategy_id_always_null": all(outcome["selected_strategy_id"] is None for outcome in outcomes),
            "actionable_always_false": all(outcome["actionable"] is False for outcome in outcomes),
            "outcome_ids": [outcome["outcome_id"] for outcome in outcomes],
            "processing_latency_ms": {"count": len(durations), "min": min(durations) if durations else None,
                                      "median": statistics.median(durations) if durations else None,
                                      "p95": percentile(0.95), "max": max(durations) if durations else None},
            "integration_errors": integration_errors,
        },
        "connection_intervals": connection_intervals,
        "clock_samples": clock_samples,
        "clock_sync_errors": clock_sync_errors,
        "feed_health": feed.health(ended_at).to_dict(),
        "restrictions": {"public_market_data_only": True, "credentials_used": False,
                         "private_endpoints_used": False, "orders_or_execution": False,
                         "portfolio_mutation": False, "reserved_data_access": False},
    }
    _atomic_write(output_root / "observation_summary.json",
                  (json.dumps(summary, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    return summary


def _capture_summary(path: Path) -> tuple[dict[str, int], list[str]]:
    """Count feed records and identify completed candles in a bounded-memory pass."""
    counts: dict[str, int] = {}
    candle_keys: list[str] = []
    if not path.exists():
        return counts, candle_keys
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            kind = row.get("kind")
            counts[kind] = counts.get(kind, 0) + 1
            if kind == "candle":
                candle_keys.append(row["payload"]["idempotency_key"])
    return counts, candle_keys


def _assessment_state_counts(outcomes: Sequence[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {state.value: 0 for state in AssessmentState}
    for outcome in outcomes:
        snapshot = outcome.get("i0_snapshot")
        if snapshot is None:
            continue
        for assessment in snapshot["assessments"]:
            counts[assessment["state"]] = counts.get(assessment["state"], 0) + 1
    return counts
