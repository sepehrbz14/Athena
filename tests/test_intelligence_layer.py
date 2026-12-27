from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import unittest

from crypto_bot.intelligence import (
    AssessmentState, CapabilityRecord, CapabilityRegistry, ComponentRegistration,
    ExistingEstimatorAdapter, EvidenceQualification, InferenceContext, IntelligenceAssessment,
    IntelligenceOrchestrator, ShadowProposal, ShadowRuntime,
)


UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
HASH = "a" * 64


class Stub:
    def __init__(self, *, fail=False, mismatched=False):
        self.fail, self.mismatched = fail, mismatched

    def assess(self, c):
        if self.fail:
            raise RuntimeError("synthetic failure")
        return IntelligenceAssessment(
            "btc.volatility" if not self.mismatched else "btc.other", "v1", HASH, HASH,
            c.dataset_id, c.manifest_sha256, c.instrument_id, c.venue, c.as_of,
            c.latest_source_observation_timestamp, c.latest_input_availability_timestamp,
            AssessmentState.VALID, output={"estimate": 0.2}, uncertainty={"kind": "un-calibrated score"},
            calibration_status="uncalibrated", evidence_qualification=EvidenceQualification.RESEARCH_ONLY,
        )


def context(**changes):
    fields = dict(dataset_id="synthetic", manifest_sha256=HASH, instrument_id="BTCUSDT-PERP",
                  venue="BINANCE_USDM", as_of=NOW,
                  latest_source_observation_timestamp=NOW - timedelta(minutes=15),
                  latest_input_availability_timestamp=NOW - timedelta(minutes=15), input_data=(1, 2, 3))
    fields.update(changes)
    return InferenceContext(**fields)


def registered(component=None, **changes):
    fields = dict(component_id="btc.volatility", component_version="v1", model_sha256=HASH,
                  configuration_sha256=HASH, qualification=EvidenceQualification.RESEARCH_ONLY,
                  component=component or Stub(), max_input_age_seconds=3600)
    fields.update(changes)
    return ComponentRegistration(**fields)


class IntelligenceLayerTests(unittest.TestCase):
    def test_deterministic_shadow_snapshot_and_no_confidence_promotion(self):
        o = IntelligenceOrchestrator(); o.register(registered())
        runtime = ShadowRuntime(o)
        a, _ = runtime.assess(context())
        b, _ = runtime.assess(context())
        self.assertEqual(a.snapshot_id, b.snapshot_id)
        self.assertTrue(a.shadow_only)
        self.assertEqual("uncalibrated", a.assessments[0].calibration_status)
        self.assertEqual("research_only", a.assessments[0].evidence_qualification.value)

    def test_assessment_payload_is_immutable(self):
        o = IntelligenceOrchestrator(); o.register(registered())
        a = o.run(context()).assessments[0]
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            a.component_id = "changed"
        with self.assertRaises(TypeError):
            a.output[0][1] = "changed"

    def test_future_input_rejected_before_component_call(self):
        o = IntelligenceOrchestrator(); o.register(registered())
        with self.assertRaisesRegex(ValueError, "future"):
            o.run(context(latest_input_availability_timestamp=NOW + timedelta(seconds=1)))

    def test_stale_component_is_unavailable_without_fallback(self):
        o = IntelligenceOrchestrator(); o.register(registered(max_input_age_seconds=1))
        result = o.run(context()).assessments[0]
        self.assertEqual(AssessmentState.UNAVAILABLE, result.state)
        self.assertIsNone(result.output)
        self.assertIn("stale_input", result.limitations)

    def test_failure_is_isolated_as_unavailable(self):
        o = IntelligenceOrchestrator(); o.register(registered(Stub(fail=True)))
        self.assertEqual(AssessmentState.UNAVAILABLE, o.run(context()).assessments[0].state)

    def test_hash_identity_mismatch_is_unavailable(self):
        o = IntelligenceOrchestrator(); o.register(registered(Stub(mismatched=True)))
        self.assertEqual(AssessmentState.UNAVAILABLE, o.run(context()).assessments[0].state)

    def test_decision_eligibility_cannot_be_registered_or_self_granted(self):
        o = IntelligenceOrchestrator()
        with self.assertRaisesRegex(ValueError, "governance"):
            o.register(registered(qualification=EvidenceQualification.DECISION_ELIGIBLE))
        with self.assertRaisesRegex(ValueError, "no authority"):
            CapabilityRecord("x", "v1", EvidenceQualification.DECISION_ELIGIBLE, "evidence", (), "model")

    def test_shadow_proposal_binds_to_snapshot_and_cannot_be_promoted(self):
        o = IntelligenceOrchestrator(); o.register(registered())
        runtime = ShadowRuntime(o)
        snapshot, _ = runtime.assess(context())
        proposal = ShadowProposal("p1", snapshot.snapshot_id, "hypothetical", "synthetic", True)
        self.assertEqual(proposal, runtime.assess(context(), proposal)[1])
        with self.assertRaises(ValueError):
            runtime.assess(context(), ShadowProposal("p2", "bad", "x", "x", False))

    def test_registry_preserves_all_existing_candidates_as_research_only(self):
        registry = CapabilityRegistry()
        self.assertEqual(5, len(registry.records))
        self.assertTrue(all(x.qualification is EvidenceQualification.RESEARCH_ONLY for x in registry.records))

    def test_existing_estimator_adapter_keeps_output_unqualified(self):
        class Estimator:
            def measure(self, candles):
                return {"score": len(candles), "probability": 0.9}
        adapter = ExistingEstimatorAdapter("btc.momentum", "v1", HASH, HASH,
            EvidenceQualification.RESEARCH_ONLY, Estimator(), "measure")
        o = IntelligenceOrchestrator()
        o.register(registered(component=adapter, component_id="btc.momentum"))
        result = o.run(context()).assessments[0]
        self.assertEqual("not_calibrated", result.calibration_status)
        self.assertEqual("research_only", result.evidence_qualification.value)
        self.assertEqual(3, dict(result.output)["score"])


if __name__ == "__main__":
    unittest.main()
