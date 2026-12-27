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
    artifact_sha256: str

    def __post_init__(self) -> None:
        if not all((self.component_id, self.version, self.evidence_reference, self.authorized_by)):
            raise ValueError("capability records require identity, evidence and governance authority")
        if len(self.artifact_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.artifact_sha256):
            raise ValueError("capability artifact identity must be SHA-256")
        if self.qualification is not EvidenceQualification.RESEARCH_ONLY:
            raise ValueError("I0 has no signed governance verifier; registry records must remain research_only")


DEFAULT_CAPABILITIES = (
    CapabilityRecord("btc.regime", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_regime_research_and_calibration.md", ("not predictive-qualified",), "research-governance", "acd074eeb6ecd83c47bf76a5db56c704a4ef7240a5f8ba71725f9410d1fb199a"),
    CapabilityRecord("btc.volatility", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_volatility_forecasting_research_and_calibration.md", ("independent validation blocked/limited",), "research-governance", "3914b19b5fe071069e76e8544b0a6679e3074a7851e7f7de946785792cab8338"),
    CapabilityRecord("btc.trend", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_trend_research_and_calibration.md", ("not predictive-qualified",), "research-governance", "c4ab795be767a2f3e7e7145242f80a719c44b536be50342402e5607ad25bb6db"),
    CapabilityRecord("btc.momentum", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_momentum_research_and_calibration.md", ("not predictive-qualified",), "research-governance", "c8dd5f6a3bd90a39a2b2299277a496cab12a2e2a914fdb5d86df64a888431588"),
    CapabilityRecord("btc.multi_signal", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                     "reports/btc_multisignal_information_research.md", ("no robust complementarity established",), "research-governance", "8854390dde772f371167d5b3ad1c8cef2328e1a7e31bf1d97e5417ceb89a7fb0"),
)


class CapabilityRegistry:
    def __init__(self):
        self._records = DEFAULT_CAPABILITIES

    @property
    def records(self):
        return self._records

    def get(self, component_id: str) -> CapabilityRecord:
        for record in self._records:
            if record.component_id == component_id: return record
        raise ValueError("component is not in the canonical I0 capability registry")
