"""Deterministic, model-agnostic shadow orchestration; never allocates or executes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Mapping, Protocol
from dataclasses import asdict, is_dataclass

from .contracts import AssessmentState, EvidenceQualification, IntelligenceAssessment, IntelligenceSnapshot
from ..portfolio_simulator import PortfolioSnapshot
from .capability_registry import CapabilityRegistry


@dataclass(frozen=True, slots=True)
class InferenceContext:
    dataset_id: str
    manifest_sha256: str
    instrument_id: str
    venue: str
    as_of: datetime
    latest_source_observation_timestamp: datetime
    latest_input_availability_timestamp: datetime
    input_data: object
    portfolio_context: object | None = None  # caller supplies a frozen PortfolioSnapshot only

    def __post_init__(self) -> None:
        for name in ("as_of", "latest_source_observation_timestamp", "latest_input_availability_timestamp"):
            value = getattr(self, name)
            if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
                raise ValueError(f"{name} must be timezone-aware UTC")
        if self.latest_source_observation_timestamp > self.latest_input_availability_timestamp or self.latest_input_availability_timestamp > self.as_of:
            raise ValueError("context timestamps violate point-in-time ordering; future input or availability rejected")
        if self.portfolio_context is not None and not isinstance(self.portfolio_context, PortfolioSnapshot):
            raise TypeError("portfolio_context must be an immutable PortfolioSnapshot")


class InferenceComponent(Protocol):
    def assess(self, context: InferenceContext) -> IntelligenceAssessment: ...


@dataclass(frozen=True, slots=True)
class ExistingEstimatorAdapter:
    """Explicit adapter for current causal inference APIs; research scripts are not adapters."""
    component_id: str
    component_version: str
    model_sha256: str
    configuration_sha256: str
    qualification: EvidenceQualification
    estimator: object
    method: str
    call_options: tuple[tuple[str, object], ...] = ()

    def assess(self, context: InferenceContext) -> IntelligenceAssessment:
        candles = context.input_data
        if not isinstance(candles, (tuple, list)):
            raise ValueError("existing BTC estimators require a candle sequence")
        fn = getattr(self.estimator, self.method)
        raw = fn(candles, **dict(self.call_options))
        if hasattr(raw, "as_dict"):
            output = raw.as_dict()
        elif isinstance(raw, Mapping):
            output = dict(raw)
        elif is_dataclass(raw):
            output = asdict(raw)
        else:
            output = {k: (v.value if hasattr(v, "value") else v) for k, v in vars(raw).items()}
        # Enum keys/values and nested dataclasses are converted to JSON-safe values.
        def clean(v):
            if isinstance(v, datetime):
                return v.isoformat().replace("+00:00", "Z")
            if hasattr(v, "value"):
                return v.value
            if is_dataclass(v):
                return clean(asdict(v))
            if isinstance(v, dict):
                return {str(clean(k)): clean(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [clean(x) for x in v]
            return v
        output = clean(output)
        return IntelligenceAssessment(self.component_id, self.component_version, self.model_sha256,
            self.configuration_sha256, context.dataset_id, context.manifest_sha256, context.instrument_id,
            context.venue, context.as_of, context.latest_source_observation_timestamp,
            context.latest_input_availability_timestamp, AssessmentState.VALID, output=output,
            calibration_status="not_calibrated", evidence_qualification=self.qualification,
            limitations=("causal inference adapter; no predictive qualification implied",))


@dataclass(frozen=True, slots=True)
class ComponentRegistration:
    component_id: str
    component_version: str
    model_sha256: str
    configuration_sha256: str
    qualification: EvidenceQualification
    component: InferenceComponent
    max_input_age_seconds: int


class IntelligenceOrchestrator:
    def __init__(self, registry: CapabilityRegistry | None = None) -> None:
        if registry is not None and not isinstance(registry, CapabilityRegistry):
            raise TypeError("orchestrator requires the canonical CapabilityRegistry")
        self._registry = registry or CapabilityRegistry()
        self._components: dict[str, ComponentRegistration] = {}

    def register(self, registration: ComponentRegistration) -> None:
        if registration.component_id in self._components:
            raise ValueError("component already registered")
        if registration.max_input_age_seconds < 0:
            raise ValueError("max_input_age_seconds must be nonnegative")
        if registration.qualification is not EvidenceQualification.RESEARCH_ONLY:
            raise ValueError("higher qualification requires a separately verified governance artifact; unavailable to I0")
        canonical = self._registry.get(registration.component_id)
        if (registration.component_version != canonical.version
                or registration.model_sha256 != canonical.artifact_sha256
                or canonical.qualification is not EvidenceQualification.RESEARCH_ONLY):
            raise ValueError("registration identity/version/artifact does not match canonical capability record")
        self._components[registration.component_id] = registration

    def run(self, context: InferenceContext) -> IntelligenceSnapshot:
        if context.latest_source_observation_timestamp > context.latest_input_availability_timestamp:
            raise ValueError("input availability precedes observation")
        if context.latest_input_availability_timestamp > context.as_of:
            raise ValueError("future input rejected")
        assessments = []
        for component_id in sorted(self._components):
            reg = self._components[component_id]
            age = (context.as_of - context.latest_input_availability_timestamp).total_seconds()
            if age > reg.max_input_age_seconds:
                assessments.append(self._unavailable(reg, context, "stale_input"))
                continue
            try:
                result = reg.component.assess(context)
                if not isinstance(result, IntelligenceAssessment):
                    raise TypeError("component returned non-assessment")
                if (result.component_id != reg.component_id or result.component_version != reg.component_version
                    or result.model_sha256 != reg.model_sha256 or result.configuration_sha256 != reg.configuration_sha256):
                    raise ValueError("component provenance mismatch")
                if result.evidence_qualification is not reg.qualification:
                    raise ValueError("component qualification exceeds or differs from authoritative registration")
                if (result.dataset_id != context.dataset_id or result.manifest_sha256 != context.manifest_sha256
                    or result.instrument_id != context.instrument_id or result.venue != context.venue):
                    raise ValueError("component input identity mismatch")
                if result.assessment_timestamp > context.as_of:
                    raise ValueError("future assessment")
                if result.latest_input_availability_timestamp > context.as_of:
                    raise ValueError("future component input")
                if result.latest_source_observation_timestamp != context.latest_source_observation_timestamp:
                    raise ValueError("component observation timestamp mismatch")
                if result.latest_input_availability_timestamp != context.latest_input_availability_timestamp:
                    raise ValueError("component availability timestamp mismatch")
                assessments.append(result)
            except Exception as exc:  # isolate failures without substituting a model
                assessments.append(self._unavailable(reg, context, f"component_error:{type(exc).__name__}"))
        return IntelligenceSnapshot(context.as_of, context.dataset_id, context.instrument_id, context.venue, tuple(assessments))

    @staticmethod
    def _unavailable(reg: ComponentRegistration, ctx: InferenceContext, reason: str) -> IntelligenceAssessment:
        return IntelligenceAssessment(reg.component_id, reg.component_version, reg.model_sha256,
            reg.configuration_sha256, ctx.dataset_id, ctx.manifest_sha256, ctx.instrument_id, ctx.venue,
            ctx.as_of, ctx.latest_source_observation_timestamp, ctx.latest_input_availability_timestamp,
            AssessmentState.UNAVAILABLE, calibration_status="not_assessed", evidence_qualification=reg.qualification,
            limitations=(reason,))


@dataclass(frozen=True, slots=True)
class ShadowProposal:
    proposal_id: str
    snapshot_id: str
    hypothetical_strategy_id: str
    rationale: str
    shadow_only: bool = True


class ShadowRuntime:
    """Stores hypothetical proposals as data; has no allocator/ledger reference."""
    def __init__(self, orchestrator: IntelligenceOrchestrator) -> None:
        self.orchestrator = orchestrator

    def assess(self, context: InferenceContext, proposal: ShadowProposal | None = None) -> tuple[IntelligenceSnapshot, ShadowProposal | None]:
        snapshot = self.orchestrator.run(context)
        if proposal is not None and (not proposal.shadow_only or proposal.snapshot_id != snapshot.snapshot_id):
            raise ValueError("shadow proposal must bind to current snapshot and remain shadow_only")
        return snapshot, proposal

