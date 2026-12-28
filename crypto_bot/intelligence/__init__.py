"""Independent, advisory BTC market-context estimators."""

from .regime import RegimeDetector, RegimeOutput, RegimeState
from .momentum import MomentumConfig, MomentumEstimator, MomentumMeasurement, MomentumSnapshot
from .multi_signal import MultiSignalSnapshot, extract_multisignal
from .trend import TrendConfig, TrendDetector, TrendFeatures, TrendSnapshot, TrendState
from .volatility import VolatilityEstimator, VolatilityForecast
from .contracts import (AssessmentState, EvidenceQualification, IntelligenceAssessment, IntelligenceSnapshot)
from .orchestration import (ComponentRegistration, ExistingEstimatorAdapter, InferenceContext, IntelligenceOrchestrator, ShadowProposal, ShadowRuntime)
from .capability_registry import CapabilityRecord, CapabilityRegistry, DEFAULT_CAPABILITIES

__all__ = [
    "RegimeDetector", "RegimeOutput", "RegimeState",
    "MomentumConfig", "MomentumEstimator", "MomentumMeasurement", "MomentumSnapshot",
    "MultiSignalSnapshot", "extract_multisignal",
    "TrendConfig", "TrendDetector", "TrendFeatures", "TrendSnapshot", "TrendState",
    "VolatilityEstimator", "VolatilityForecast",
    "AssessmentState", "EvidenceQualification", "IntelligenceAssessment", "IntelligenceSnapshot",
    "ComponentRegistration", "ExistingEstimatorAdapter", "InferenceContext", "IntelligenceOrchestrator", "ShadowProposal", "ShadowRuntime",
    "CapabilityRecord", "CapabilityRegistry", "DEFAULT_CAPABILITIES",
]

from .strategy_selection import (DEFAULT_STRATEGY_CANDIDATES, SelectionStatus, StrategyCandidate,
                                 StrategyRequirements, StrategySelectionAssessment, StrategySelectionEngine,
                                 SuitabilityHypothesis)

__all__ += [
    "DEFAULT_STRATEGY_CANDIDATES", "SelectionStatus", "StrategyCandidate", "StrategyRequirements",
    "StrategySelectionAssessment", "StrategySelectionEngine", "SuitabilityHypothesis",
]

from .unified_shadow_pipeline import I0I4ShadowPipeline, UnifiedShadowPipelineAssessment
__all__ += ["I0I4ShadowPipeline", "UnifiedShadowPipelineAssessment"]

from .portfolio_context import (AccountContextDiagnostics, PortfolioContextAssessment,
                                PortfolioContextEngine, PortfolioExposureGroup,
                                StrategyExposureObservation)

__all__ += [
    "AccountContextDiagnostics", "PortfolioContextAssessment", "PortfolioContextEngine",
    "PortfolioExposureGroup", "StrategyExposureObservation",
]

from .risk_policy_context import (ConstraintDiagnostic, PolicyStatus, RiskConfigurationStatus,
                                  RiskPolicyContextAssessment, RiskPolicyContextEngine)

__all__ += [
    "ConstraintDiagnostic", "PolicyStatus", "RiskConfigurationStatus",
    "RiskPolicyContextAssessment", "RiskPolicyContextEngine",
]

from .cross_layer_readiness import (CandidateReadiness, CandidateReadinessState,
                                    CrossLayerReadinessAssessment, CrossLayerReadinessEngine,
                                    EvidenceQualificationReference, ExposureSummary,
                                    PolicyDiagnosticReference, ReadinessState)

__all__ += [
    "CandidateReadiness", "CandidateReadinessState", "CrossLayerReadinessAssessment",
    "CrossLayerReadinessEngine", "EvidenceQualificationReference", "ExposureSummary",
    "PolicyDiagnosticReference", "ReadinessState",
]

from .unified_shadow_pipeline import I0I4ShadowPipeline, UnifiedShadowPipelineAssessment

__all__ += ["I0I4ShadowPipeline", "UnifiedShadowPipelineAssessment"]
