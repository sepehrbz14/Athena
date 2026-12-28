"""Deterministic I0-I4 composition; all outputs remain shadow-only."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
import hashlib
import json
import math
from typing import Any

from ..portfolio_simulator import PortfolioRiskConfig, PortfolioSnapshot
from .contracts import IntelligenceSnapshot
from .orchestration import InferenceContext, IntelligenceOrchestrator
from .strategy_selection import StrategySelectionEngine, StrategySelectionAssessment
from .portfolio_context import PortfolioContextEngine, PortfolioContextAssessment
from .risk_policy_context import RiskPolicyContextEngine, RiskPolicyContextAssessment
from .cross_layer_readiness import CrossLayerReadinessEngine, CrossLayerReadinessAssessment

SCHEMA_VERSION = "athena.i0_i4_unified_shadow_pipeline.v1"
_HEX = frozenset("0123456789abcdef")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _snapshot_hash(value: PortfolioSnapshot) -> str:
    def clean(item):
        if hasattr(item, "isoformat"):
            return item.isoformat().replace("+00:00", "Z")
        if hasattr(item, "value"):
            return item.value
        if hasattr(item, "__dataclass_fields__"):
            return {k: clean(v) for k, v in vars(item).items()}
        if isinstance(item, dict): return {str(k): clean(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)): return [clean(v) for v in item]
        if isinstance(item, float) and not math.isfinite(item): raise ValueError("non-finite portfolio value")
        return item
    return _digest(clean(value))


@dataclass(frozen=True, slots=True)
class UnifiedShadowPipelineAssessment:
    i0_snapshot: IntelligenceSnapshot
    i1_assessment: StrategySelectionAssessment
    i2_assessment: PortfolioContextAssessment
    i3_assessment: RiskPolicyContextAssessment
    i4_assessment: CrossLayerReadinessAssessment
    portfolio_snapshot_sha256: str
    risk_config_sha256: str | None
    pipeline_assessment_id: str = ""
    status: str = "abstain"
    selected_strategy_id: None = None
    actionable: bool = False
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION or self.status != "abstain" \
                or self.selected_strategy_id is not None or self.actionable is not False:
            raise ValueError("pipeline is fixed-version, permanently abstaining, and non-actionable")
        canonical_types = (IntelligenceSnapshot, StrategySelectionAssessment, PortfolioContextAssessment,
                           RiskPolicyContextAssessment, CrossLayerReadinessAssessment)
        values = (self.i0_snapshot, self.i1_assessment, self.i2_assessment,
                  self.i3_assessment, self.i4_assessment)
        if any(type(value) is not expected for value, expected in zip(values, canonical_types)):
            raise TypeError("pipeline constituents must use their exact canonical contract types")
        ids = (self.i0_snapshot.snapshot_id, self.i1_assessment.selection_id,
               self.i2_assessment.assessment_id, self.i3_assessment.assessment_id,
               self.i4_assessment.assessment_id)
        if any(not isinstance(value, str) or len(value) != 64 or not set(value) <= _HEX for value in ids):
            raise ValueError("pipeline constituent identities are required")
        i0, i1, i2, i3, i4 = values
        if i1.source_snapshot_id != i0.snapshot_id:
            raise ValueError("I1 source snapshot identity does not match I0")
        if i2.source_selection_id != i1.selection_id:
            raise ValueError("I2 source selection identity does not match I1")
        if i3.source_i1_selection_id != i1.selection_id or i3.source_i2_assessment_id != i2.assessment_id:
            raise ValueError("I3 provenance does not match I1 and I2")
        if (i4.source_i1_selection_id != i1.selection_id
                or i4.source_i2_assessment_id != i2.assessment_id
                or i4.source_i3_assessment_id != i3.assessment_id):
            raise ValueError("I4 provenance does not match I1, I2, and I3")
        portfolio_hashes = (i2.portfolio_snapshot_sha256, i3.portfolio_snapshot_sha256,
                            i4.portfolio_snapshot_sha256, self.portfolio_snapshot_sha256)
        if len(set(portfolio_hashes)) != 1 or any(
                not isinstance(value, str) or len(value) != 64 or not set(value) <= _HEX
                for value in portfolio_hashes):
            raise ValueError("pipeline portfolio snapshot identities do not agree")
        risk_hashes = (i3.risk_config_sha256, i4.risk_config_sha256, self.risk_config_sha256)
        if len(set(risk_hashes)) != 1 or any(value is not None and
                (not isinstance(value, str) or len(value) != 64 or not set(value) <= _HEX)
                for value in risk_hashes):
            raise ValueError("pipeline risk configuration identities do not agree")
        if (i0.instrument_id != i1.instrument_id or i1.instrument_id != i2.target_instrument_id
                or i1.instrument_id != i4.instrument_id or i0.venue != i1.venue or i1.venue != i4.venue):
            raise ValueError("pipeline instrument or venue identities do not agree")
        timestamps = (i0.snapshot_timestamp, i1.generated_at, i2.portfolio_snapshot_timestamp,
                      i2.generated_at, i3.portfolio_snapshot_timestamp, i3.generated_at,
                      i4.assessment_timestamp, i4.generated_at)
        if len(set(timestamps)) != 1 or timestamps[0].tzinfo is None \
                or timestamps[0].utcoffset() != timezone.utc.utcoffset(timestamps[0]):
            raise ValueError("pipeline constituent timestamps do not agree in UTC")
        if i0.dataset_id != i1.dataset_id or i0.snapshot_timestamp > i1.generated_at:
            raise ValueError("pipeline I0/I1 dataset, venue, or timestamp provenance differs")
        expected = _digest({"schema_version": SCHEMA_VERSION, "i0_snapshot_id": ids[0],
                            "i1_selection_id": ids[1], "i2_assessment_id": ids[2],
                            "i3_assessment_id": ids[3], "i4_assessment_id": ids[4],
                            "portfolio_snapshot_sha256": self.portfolio_snapshot_sha256,
                            "risk_config_sha256": self.risk_config_sha256})
        if self.pipeline_assessment_id and self.pipeline_assessment_id != expected:
            raise ValueError("pipeline assessment ID mismatch")
        object.__setattr__(self, "pipeline_assessment_id", expected)

    def _body(self):
        return {"schema_version": self.schema_version, "pipeline_assessment_id": self.pipeline_assessment_id,
                "i0_snapshot": self.i0_snapshot.to_dict(), "i1_assessment": self.i1_assessment.to_dict(),
                "i2_assessment": self.i2_assessment.to_dict(), "i3_assessment": self.i3_assessment.to_dict(),
                "i4_assessment": self.i4_assessment.to_dict(),
                "portfolio_snapshot_sha256": self.portfolio_snapshot_sha256,
                "risk_config_sha256": self.risk_config_sha256, "status": "abstain",
                "selected_strategy_id": None, "actionable": False}

    def to_dict(self): return self._body()


class I0I4ShadowPipeline:
    __slots__ = ("_i0", "_i1", "_i2", "_i3", "_i4")

    def __init__(self, i0: IntelligenceOrchestrator):
        if type(i0) is not IntelligenceOrchestrator:
            raise TypeError("pipeline requires existing IntelligenceOrchestrator")
        self._i0 = i0
        self._i1, self._i2 = StrategySelectionEngine(), PortfolioContextEngine()
        self._i3, self._i4 = RiskPolicyContextEngine(), CrossLayerReadinessEngine()

    def run(self, context: InferenceContext, target_instrument_id: str,
            risk_config: PortfolioRiskConfig | None = None) -> UnifiedShadowPipelineAssessment:
        portfolio = context.portfolio_context
        if type(portfolio) is not PortfolioSnapshot:
            raise TypeError("unified pipeline requires canonical PortfolioSnapshot in context")
        if portfolio.timestamp != context.as_of:
            raise ValueError("portfolio timestamp must equal inference as_of")
        if context.instrument_id != target_instrument_id:
            raise ValueError("target instrument must match inference context instrument")
        if context.latest_source_observation_timestamp > context.latest_input_availability_timestamp \
                or context.latest_input_availability_timestamp > context.as_of:
            raise ValueError("future or misordered context timestamps rejected")
        if risk_config is not None and (type(risk_config) is not PortfolioRiskConfig
                or portfolio.risk_config_sha256 != risk_config.canonical_sha256):
            raise ValueError("risk config does not match snapshot-captured identity")
        i0 = self._i0.run(context)
        i1 = self._i1.assess(i0)
        i2 = self._i2.assess(i1, portfolio, target_instrument_id=target_instrument_id)
        i3 = self._i3.assess(i2, portfolio, risk_config)
        i4 = self._i4.assess(i1, i2, i3, portfolio)
        return UnifiedShadowPipelineAssessment(i0, i1, i2, i3, i4,
                                               i4.portfolio_snapshot_sha256, portfolio.risk_config_sha256)
