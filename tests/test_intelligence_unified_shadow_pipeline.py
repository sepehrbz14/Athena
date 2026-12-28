from __future__ import annotations

from datetime import datetime, timedelta, timezone
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from crypto_bot.intelligence import (
    AssessmentState, CapabilityRegistry, ComponentRegistration, EvidenceQualification,
    I0I4ShadowPipeline, InferenceContext, IntelligenceAssessment, IntelligenceOrchestrator,
    PortfolioContextEngine, RiskConfigurationStatus, StrategySelectionEngine,
    UnifiedShadowPipelineAssessment,
)
from crypto_bot.intelligence.orchestration import InferenceComponent
from crypto_bot.portfolio_simulator import PortfolioRiskConfig, PortfolioSafetyState, PortfolioSnapshot

UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
DATASET = "synthetic-i0-i4"
MANIFEST = "a" * 64
CONFIG = "b" * 64


class SyntheticComponent:
    def __init__(self, record, output, fail=False):
        self.record, self.output, self.fail = record, output, fail

    def assess(self, context):
        if self.fail:
            raise RuntimeError("synthetic component failure")
        return IntelligenceAssessment(
            self.record.component_id, self.record.version, self.record.artifact_sha256, CONFIG,
            context.dataset_id, context.manifest_sha256, context.instrument_id, context.venue,
            context.as_of, context.latest_source_observation_timestamp,
            context.latest_input_availability_timestamp, AssessmentState.VALID,
            output=self.output, calibration_status="not_calibrated",
            evidence_qualification=EvidenceQualification.RESEARCH_ONLY,
        )


def portfolio(config_hash):
    return PortfolioSnapshot(
        timestamp=NOW, cash_usdt=9_000, equity_usdt=10_000, available_collateral_usdt=5_000,
        used_margin_usdt=2_000, reserved_margin_usdt=500, reserved_collateral_usdt=400,
        gross_exposure_usdt=6_000, aggregate_stop_risk_usdt=200, maintenance_margin_usdt=100,
        margin_utilization=0.4, initial_margin_utilization=0.25, safety_state=PortfolioSafetyState.NORMAL,
        liquidation_required=False, leverage=0.6, drawdown_fraction=0.02, return_fraction=-0.02,
        positions=(), pending_orders=(), recent_rejections=(), risk_config_sha256=config_hash,
    )


def setup_pipeline(*, failed_component=None, config_state="matched"):
    config = PortfolioRiskConfig()
    saved_hash = config.canonical_sha256 if config_state != "missing" else None
    port = portfolio(saved_hash)
    orchestrator = IntelligenceOrchestrator()
    outputs = {
        "btc.regime": {"primary": "up_trend"},
        "btc.volatility": {"current_realized_volatility": 0.015},
        "btc.trend": {"state": "bull", "trend_strength": 0.6},
        "btc.momentum": {"lookback_672bars_cumulative_log_return": 0.12},
        "btc.multi_signal": {"structure": [0.8, 0.0],
                             "structure_names": ["range_location_7d", "breakout_up"]},
    }
    for component_id, output in outputs.items():
        record = CapabilityRegistry().get(component_id)
        orchestrator.register(ComponentRegistration(
            record.component_id, record.version, record.artifact_sha256, CONFIG,
            EvidenceQualification.RESEARCH_ONLY, SyntheticComponent(record, output,
            fail=component_id == failed_component), 3600,
        ))
    context = InferenceContext(DATASET, MANIFEST, "BTCUSDT-PERP", "BINANCE_USDM", NOW,
                               NOW - timedelta(minutes=15), NOW, (object(),), port)
    return I0I4ShadowPipeline(orchestrator), context, port, config


class UnifiedShadowPipelineTests(unittest.TestCase):
    def test_complete_run_is_deterministic_linked_and_schema_valid(self):
        pipeline, context, port, config = setup_pipeline()
        result = pipeline.run(context, "BTCUSDT-PERP", config)
        repeat = pipeline.run(context, "BTCUSDT-PERP", config)
        self.assertEqual(result.pipeline_assessment_id, repeat.pipeline_assessment_id)
        self.assertEqual(result.i1_assessment.source_snapshot_id, result.i0_snapshot.snapshot_id)
        self.assertEqual(result.i2_assessment.source_selection_id, result.i1_assessment.selection_id)
        self.assertEqual(result.i3_assessment.source_i2_assessment_id, result.i2_assessment.assessment_id)
        self.assertEqual(result.i4_assessment.source_i3_assessment_id, result.i3_assessment.assessment_id)
        self.assertEqual(result.i4_assessment.portfolio_snapshot_sha256, result.portfolio_snapshot_sha256)
        self.assertIsNone(result.selected_strategy_id)
        self.assertEqual("abstain", result.status)
        self.assertFalse(result.actionable)
        schema_dir = Path(__file__).resolve().parents[1] / "schemas"
        schema_path = schema_dir / "athena_i0_i4_unified_shadow_pipeline.v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        resources = []
        for path in schema_dir.glob("*.schema.json"):
            document = json.loads(path.read_text(encoding="utf-8"))
            resources.append((f"https://athena.local/schemas/{path.name}",
                              Resource.from_contents(document)))
        registry = Registry().with_resources(resources)
        validator = Draft202012Validator(schema, format_checker=FormatChecker(), registry=registry)
        valid_payload = result.to_dict()
        validator.validate(valid_payload)
        invalid_payloads = []
        for field in ("i0_snapshot", "i1_assessment", "i2_assessment", "i3_assessment", "i4_assessment"):
            invalid_payloads.append({**valid_payload, field: {}})
        invalid_payloads.append({**valid_payload, "i1_assessment": {
            **valid_payload["i1_assessment"], "schema_version": "wrong.version"}})
        invalid_payloads.append({**valid_payload, "i2_assessment": {
            **valid_payload["i2_assessment"], "status": "approved"}})
        invalid_payloads.append({**valid_payload, "i3_assessment": {
            **valid_payload["i3_assessment"], "unexpected": True}})
        invalid_payloads.append({**valid_payload, "i4_assessment": {
            key: value for key, value in valid_payload["i4_assessment"].items()
            if key != "source_i3_assessment_id"}})
        for invalid in invalid_payloads:
            with self.assertRaises(Exception):
                validator.validate(invalid)

    def test_component_failure_propagates_as_unavailable_and_abstention(self):
        pipeline, context, _, config = setup_pipeline(failed_component="btc.trend")
        result = pipeline.run(context, "BTCUSDT-PERP", config)
        healthy, healthy_context, _, healthy_config = setup_pipeline()
        healthy_result = healthy.run(healthy_context, "BTCUSDT-PERP", healthy_config)
        self.assertNotEqual(result.pipeline_assessment_id, healthy_result.pipeline_assessment_id)
        failed = next(item for item in result.i0_snapshot.assessments if item.component_id == "btc.trend")
        self.assertIs(AssessmentState.UNAVAILABLE, failed.state)
        self.assertEqual("abstain", result.i1_assessment.status)
        self.assertEqual("context_incomplete", result.i4_assessment.readiness_state.value)
        self.assertFalse(result.actionable)

    def test_stale_i0_inputs_remain_unavailable_without_substitution(self):
        pipeline, context, _, config = setup_pipeline()
        pipeline._i0._components = {
            key: replace(registration, max_input_age_seconds=0)
            for key, registration in pipeline._i0._components.items()
        }
        stale_context = InferenceContext(
            context.dataset_id, context.manifest_sha256, context.instrument_id, context.venue,
            NOW, NOW - timedelta(minutes=30), NOW - timedelta(minutes=15), context.input_data,
            context.portfolio_context,
        )
        result = pipeline.run(stale_context, "BTCUSDT-PERP", config)
        self.assertTrue(all(item.state is AssessmentState.UNAVAILABLE for item in result.i0_snapshot.assessments))
        self.assertEqual("context_incomplete", result.i4_assessment.readiness_state.value)
        self.assertFalse(result.actionable)

    def test_missing_i0_component_propagates_as_missing_evidence(self):
        pipeline, context, _, config = setup_pipeline()
        del pipeline._i0._components["btc.momentum"]
        result = pipeline.run(context, "BTCUSDT-PERP", config)
        self.assertNotIn("btc.momentum", {item.component_id for item in result.i0_snapshot.assessments})
        self.assertTrue(any("missing_assessment:btc.momentum" in reason
                            for candidate in result.i1_assessment.hypotheses
                            for reason in candidate.missing_or_conflicting_evidence))
        self.assertEqual("context_incomplete", result.i4_assessment.readiness_state.value)

    def test_all_risk_configuration_states_are_preserved(self):
        cases = (("matched", RiskConfigurationStatus.MATCHED, True),
                 ("missing", RiskConfigurationStatus.MISSING_SNAPSHOT_PROVENANCE, False),
                 ("unavailable", RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE, False))
        for state, expected, provide_config in cases:
            pipeline, context, _, config = setup_pipeline(config_state=state)
            result = pipeline.run(context, "BTCUSDT-PERP", config if provide_config else None)
            self.assertIs(expected, result.i3_assessment.risk_configuration_status)
            if not provide_config:
                self.assertEqual("context_incomplete", result.i4_assessment.readiness_state.value)

    def test_context_timestamp_target_and_config_mismatches_fail_closed(self):
        pipeline, context, _, config = setup_pipeline()
        with self.assertRaisesRegex(ValueError, "portfolio timestamp"):
            pipeline.run(InferenceContext(context.dataset_id, context.manifest_sha256, context.instrument_id,
                context.venue, NOW + timedelta(seconds=1), context.latest_source_observation_timestamp,
                context.latest_input_availability_timestamp, context.input_data, context.portfolio_context),
                "BTCUSDT-PERP", config)
        with self.assertRaisesRegex(ValueError, "target instrument"):
            pipeline.run(context, "ETHUSDT-PERP", config)
        with self.assertRaisesRegex(ValueError, "risk config"):
            pipeline.run(context, "BTCUSDT-PERP", PortfolioRiskConfig(max_leverage=2.0))

    def test_unified_contract_rejects_broken_constituent_chains(self):
        pipeline, context, _, config = setup_pipeline()
        result = pipeline.run(context, "BTCUSDT-PERP", config)
        bad_i1 = replace(result.i1_assessment, source_snapshot_id="f" * 64, selection_id="")
        bad_i2 = replace(result.i2_assessment, source_selection_id="f" * 64, assessment_id="")
        bad_i3 = replace(result.i3_assessment, source_i1_selection_id="f" * 64, assessment_id="")
        bad_i4 = replace(result.i4_assessment, source_i2_assessment_id="f" * 64, assessment_id="")
        cases = (
            ({"i1_assessment": bad_i1}, "I1 source snapshot"),
            ({"i2_assessment": bad_i2}, "I2 source selection"),
            ({"i3_assessment": bad_i3}, "I3 provenance"),
            ({"i4_assessment": bad_i4}, "I4 provenance"),
            ({"portfolio_snapshot_sha256": "f" * 64}, "portfolio snapshot identities"),
            ({"risk_config_sha256": "f" * 64}, "risk configuration identities"),
        )
        for changes, expected in cases:
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                replace(result, pipeline_assessment_id="", **changes)

        bad_instrument = replace(result.i4_assessment, instrument_id="ETHUSDT-PERP", assessment_id="")
        with self.assertRaisesRegex(ValueError, "instrument or venue identities"):
            replace(result, i4_assessment=bad_instrument, pipeline_assessment_id="")

    def test_same_portfolio_object_is_passed_to_i2_i3_i4(self):
        pipeline, context, port, config = setup_pipeline()
        seen = []
        i2_original = PortfolioContextEngine.assess
        i3_original = __import__("crypto_bot.intelligence.risk_policy_context", fromlist=["RiskPolicyContextEngine"]).RiskPolicyContextEngine.assess
        i4_original = __import__("crypto_bot.intelligence.cross_layer_readiness", fromlist=["CrossLayerReadinessEngine"]).CrossLayerReadinessEngine.assess
        def i2_spy(self, *args, **kwargs):
            seen.append(args[1]); return i2_original(self, *args, **kwargs)
        def i3_spy(self, *args, **kwargs):
            seen.append(args[1]); return i3_original(self, *args, **kwargs)
        def i4_spy(self, *args, **kwargs):
            seen.append(args[3]); return i4_original(self, *args, **kwargs)
        with patch.object(PortfolioContextEngine, "assess", i2_spy), \
             patch("crypto_bot.intelligence.unified_shadow_pipeline.RiskPolicyContextEngine.assess", i3_spy), \
             patch("crypto_bot.intelligence.unified_shadow_pipeline.CrossLayerReadinessEngine.assess", i4_spy):
            pipeline.run(context, "BTCUSDT-PERP", config)
        self.assertEqual(3, len(seen))
        self.assertTrue(all(item is port for item in seen))


if __name__ == "__main__":
    unittest.main()
