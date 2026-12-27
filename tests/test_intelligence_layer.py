from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import unittest
import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from crypto_bot.intelligence import (
    AssessmentState, CapabilityRecord, CapabilityRegistry, ComponentRegistration,
    ExistingEstimatorAdapter, EvidenceQualification, InferenceContext, IntelligenceAssessment,
    IntelligenceOrchestrator, ShadowProposal, ShadowRuntime,
    MomentumEstimator, RegimeDetector, TrendDetector, VolatilityEstimator,
)
from crypto_bot.intelligence.multi_signal import extract_multisignal
from crypto_bot.models import Candle


UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
HASH = "a" * 64


class Stub:
    def __init__(self, *, fail=False, mismatched=False, component_id="btc.volatility", version="research-baseline", model_sha256=None):
        self.fail, self.mismatched = fail, mismatched
        self.component_id, self.version, self.model_sha256 = component_id, version, model_sha256

    def assess(self, c):
        if self.fail:
            raise RuntimeError("synthetic failure")
        return IntelligenceAssessment(
            self.component_id if not self.mismatched else "btc.other", self.version, self.model_sha256, HASH,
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
    component_id = changes.get("component_id", "btc.volatility")
    canonical = CapabilityRegistry().get(component_id)
    version = changes.get("component_version", canonical.version)
    model_sha = changes.get("model_sha256", canonical.artifact_sha256)
    fields = dict(component_id=component_id, component_version=version, model_sha256=model_sha,
                  configuration_sha256=HASH, qualification=EvidenceQualification.RESEARCH_ONLY,
                  component=component or Stub(component_id=component_id, version=version, model_sha256=model_sha), max_input_age_seconds=3600)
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
            a.output.items[0] = ("changed", 1)

    def test_tagged_json_round_trip_preserves_shapes_and_rejects_nonfinite(self):
        payload = {"pairs": [["label", "value"], ["second", 2]], "empty_object": {}, "empty_array": [],
                   "nested": {"x": [[], {}, {"y": [1, 2]}]}}
        a = IntelligenceAssessment("c", "v1", HASH, HASH, "d", HASH, "i", "venue", NOW,
            NOW-timedelta(minutes=15), NOW-timedelta(minutes=15), AssessmentState.VALID, output=payload)
        self.assertEqual(payload, a.to_dict()["output"])
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                IntelligenceAssessment("c", "v1", HASH, HASH, "d", HASH, "i", "venue", NOW,
                    NOW, NOW, AssessmentState.VALID, output={"x": value})
        with self.assertRaises(TypeError):
            IntelligenceAssessment("c", "v1", HASH, HASH, "d", HASH, "i", "venue", NOW,
                NOW, NOW, AssessmentState.VALID, output={1: "bad"})

    def test_assessment_and_snapshot_serialize_against_published_schemas(self):
        o = IntelligenceOrchestrator(); o.register(registered())
        snap = o.run(context())
        root = Path(__file__).resolve().parents[1] / "schemas"
        assessment_schema = json.loads((root / "athena_intelligence_assessment.v1.schema.json").read_text())
        snapshot_schema = json.loads((root / "athena_intelligence_snapshot.v1.schema.json").read_text())
        registry = Registry().with_resource(assessment_schema["$id"], Resource.from_contents(assessment_schema))
        Draft202012Validator(assessment_schema, format_checker=FormatChecker()).validate(snap.assessments[0].to_dict())
        Draft202012Validator(snapshot_schema, registry=registry, format_checker=FormatChecker()).validate(snap.to_dict())
        invalid = snap.assessments[0].to_dict()
        invalid["assessment_timestamp"] = "2026-12-27T12:00:00+01:00"
        with self.assertRaises(Exception):
            Draft202012Validator(assessment_schema, format_checker=FormatChecker()).validate(invalid)
        invalid = snap.assessments[0].to_dict(); invalid["model_sha256"] = "bad"
        with self.assertRaises(Exception): Draft202012Validator(assessment_schema).validate(invalid)
        invalid = snap.assessments[0].to_dict(); invalid["state"] = "promoted"
        with self.assertRaises(Exception): Draft202012Validator(assessment_schema).validate(invalid)
        invalid = snap.to_dict(); invalid.pop("venue")
        with self.assertRaises(Exception): Draft202012Validator(snapshot_schema, registry=registry, format_checker=FormatChecker()).validate(invalid)
        self.assertEqual(json.loads(json.dumps(snap.to_dict(), allow_nan=False)), snap.to_dict())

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

    def test_component_cannot_promote_registration_qualification(self):
        for qualification in (EvidenceQualification.INDEPENDENTLY_VALIDATED, EvidenceQualification.DECISION_ELIGIBLE):
            class Promoter(Stub):
                def assess(self, c):
                    result = super().assess(c)
                    from dataclasses import replace
                    return replace(result, evidence_qualification=qualification)
            # An elevated declaration is rejected before any component can run.
            o = IntelligenceOrchestrator()
            with self.assertRaisesRegex(ValueError, "higher qualification"):
                o.register(registered(qualification=qualification))
            # A component-level elevation is also rejected after canonical research registration.
            o = IntelligenceOrchestrator(); o.register(registered(Promoter()))
            result = o.run(context()).assessments[0]
            self.assertEqual(AssessmentState.UNAVAILABLE, result.state)
            self.assertIsNone(result.output)

    def test_context_timestamp_and_portfolio_context_contract(self):
        with self.assertRaisesRegex(ValueError, "UTC"):
            context(as_of=NOW.replace(tzinfo=None))
        with self.assertRaisesRegex(TypeError, "PortfolioSnapshot"):
            context(portfolio_context={"equity": 100})

    def test_snapshot_defensively_freezes_assessment_collection(self):
        result = IntelligenceOrchestrator()
        result.register(registered())
        assessments = [result.run(context()).assessments[0]]
        from crypto_bot.intelligence import IntelligenceSnapshot
        snap = IntelligenceSnapshot(NOW, "synthetic", "BTCUSDT-PERP", "BINANCE_USDM", assessments)
        snapshot_id = snap.snapshot_id
        assessments.clear()
        self.assertEqual(1, len(snap.assessments))
        self.assertEqual(snapshot_id, snap.snapshot_id)

    def test_decision_eligibility_cannot_be_registered_or_self_granted(self):
        o = IntelligenceOrchestrator()
        with self.assertRaisesRegex(ValueError, "governance"):
            o.register(registered(qualification=EvidenceQualification.DECISION_ELIGIBLE))
        with self.assertRaisesRegex(ValueError, "research_only"):
            CapabilityRecord("x", "v1", EvidenceQualification.INDEPENDENTLY_VALIDATED, "evidence", (), "model", HASH)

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

    def test_registration_is_bound_to_canonical_id_version_and_artifact(self):
        for changes in ({"component_id": "btc.fabricated"},
                        {"component_version": "v999"},
                        {"model_sha256": "b" * 64}):
            o = IntelligenceOrchestrator()
            with self.assertRaises(ValueError):
                o.register(registered(**changes))
        with self.assertRaises(TypeError):
            CapabilityRegistry([CapabilityRecord("btc.volatility", "v1", EvidenceQualification.RESEARCH_ONLY,
                "fake", (), "caller", HASH)])
        with self.assertRaisesRegex(ValueError, "research_only"):
            CapabilityRecord("btc.volatility", "research-baseline", EvidenceQualification.INDEPENDENTLY_VALIDATED,
                "fake", (), "caller", HASH)

    def test_canonical_registry_records_match_all_orchestrator_registration_authority(self):
        registry = CapabilityRegistry()
        o = IntelligenceOrchestrator()
        for record in registry.records:
            self.assertEqual(EvidenceQualification.RESEARCH_ONLY, record.qualification)
            o.register(registered(component_id=record.component_id))
        self.assertEqual(5, len(o._components))

    def test_registry_is_stateless_and_fabricated_records_cannot_replace_canon(self):
        registry = CapabilityRegistry()
        fabricated = CapabilityRecord("btc.volatility", "research-baseline", EvidenceQualification.RESEARCH_ONLY,
            "caller evidence", (), "caller string is not authority", "b" * 64)
        with self.assertRaises((AttributeError, TypeError)):
            registry._records = (fabricated,)
        with self.assertRaises(TypeError):
            CapabilityRegistry((fabricated,))
        self.assertEqual(CapabilityRegistry().records, registry.records)
        self.assertEqual("3914b19b5fe071069e76e8544b0a6679e3074a7851e7f7de946785792cab8338",
                         registry.get("btc.volatility").artifact_sha256)

    def test_registry_subclass_override_is_rejected_by_orchestrator(self):
        class FakeRegistry(CapabilityRegistry):
            def get(self, component_id):
                return CapabilityRecord(component_id, "research-baseline", EvidenceQualification.RESEARCH_ONLY,
                                         "fake", (), "caller", "b" * 64)
        with self.assertRaisesRegex(TypeError, "canonical CapabilityRegistry"):
            IntelligenceOrchestrator(FakeRegistry())

    def test_fabricated_capability_cannot_authorize_alternate_artifact_digest(self):
        o = IntelligenceOrchestrator()
        with self.assertRaisesRegex(ValueError, "artifact"):
            o.register(registered(model_sha256="b" * 64))

    def test_existing_estimator_adapter_keeps_output_unqualified(self):
        class Estimator:
            def measure(self, candles):
                return {"score": len(candles), "probability": 0.9}
        canonical = CapabilityRegistry().get("btc.momentum")
        adapter = ExistingEstimatorAdapter("btc.momentum", canonical.version, canonical.artifact_sha256, HASH,
            EvidenceQualification.RESEARCH_ONLY, Estimator(), "measure")
        o = IntelligenceOrchestrator()
        o.register(registered(component=adapter, component_id="btc.momentum"))
        result = o.run(context()).assessments[0]
        self.assertEqual("not_calibrated", result.calibration_status)
        self.assertEqual("research_only", result.evidence_qualification.value)
        self.assertEqual(3, result.to_dict()["output"]["score"])

    def test_reusable_existing_inference_entry_points_smoke(self):
        candles = []
        start = NOW - timedelta(minutes=15 * 2881)
        prior = 100.0
        for i in range(2881):
            close = 100.0 + i * 0.01
            candles.append(Candle(start + timedelta(minutes=15*i), prior, max(prior, close)+0.2,
                                  min(prior, close)-0.2, close, 1.0))
            prior = close
        latest = candles[-1].timestamp
        ctx = context(input_data=tuple(candles), latest_source_observation_timestamp=latest,
                      latest_input_availability_timestamp=latest+timedelta(minutes=15))
        class Multi:
            def extract(self, values): return extract_multisignal(values)
        entries = (("btc.regime", RegimeDetector(), "predict", ()),
                   ("btc.volatility", VolatilityEstimator(), "predict", ()),
                   ("btc.trend", TrendDetector(), "predict", ()),
                   ("btc.momentum", MomentumEstimator(), "measure", ()),
                   ("btc.multi_signal", Multi(), "extract", ()))
        orchestrator = IntelligenceOrchestrator()
        for component_id, estimator, method, options in entries:
            canonical = CapabilityRegistry().get(component_id)
            adapter = ExistingEstimatorAdapter(component_id, canonical.version, canonical.artifact_sha256, HASH,
                EvidenceQualification.RESEARCH_ONLY, estimator, method, options)
            orchestrator.register(registered(component=adapter, component_id=component_id))
        snapshot = orchestrator.run(ctx)
        self.assertEqual(5, len(snapshot.assessments))
        self.assertTrue(all(a.state is AssessmentState.VALID for a in snapshot.assessments),
                        [a.limitations for a in snapshot.assessments])


if __name__ == "__main__":
    unittest.main()
