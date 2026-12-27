"""Read-only qualification registry; no model can promote itself."""
from __future__ import annotations

from dataclasses import dataclass
from .contracts import EvidenceQualification


@dataclass(frozen=True, slots=True)
class CapabilityRecord:
    component_id: str
    version: str
    qualification: EvidenceQualification
    evidence_reference: str
    limitations: tuple[str, ...]
    authorized_by: str

    def __post_init__(self) -> None:
        if not all((self.component_id, self.version, self.evidence_reference, self.authorized_by)):
            raise ValueError("capability records require identity, evidence and governance authority")
        if self.qualification is EvidenceQualification.DECISION_ELIGIBLE:
            raise ValueError("I0 registry has no authority to grant decision eligibility")


DEFAULT_CAPABILITIES = (
    CapabilityRecord("btc.regime", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_regime_research_and_calibration.md", ("not predictive-qualified",), "research-governance"),
    CapabilityRecord("btc.volatility", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_volatility_forecasting_research_and_calibration.md", ("independent validation blocked/limited",), "research-governance"),
    CapabilityRecord("btc.trend", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_trend_research_and_calibration.md", ("not predictive-qualified",), "research-governance"),
    CapabilityRecord("btc.momentum", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_momentum_research_and_calibration.md", ("not predictive-qualified",), "research-governance"),
    CapabilityRecord("btc.multi_signal", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_multisignal_information_research.md", ("no robust complementarity established",), "research-governance"),
)


class CapabilityRegistry:
    def __init__(self, records=DEFAULT_CAPABILITIES):
        self._records = tuple(records)
        if len({r.component_id for r in self._records}) != len(self._records):
            raise ValueError("duplicate capability")

    @property
    def records(self):
        return self._records

    def get(self, component_id: str) -> CapabilityRecord:
        return next(r for r in self._records if r.component_id == component_id)
