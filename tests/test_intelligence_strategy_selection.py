from __future__ import annotations

import ast
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker

from crypto_bot.intelligence import (
    AssessmentState,
    CapabilityRegistry,
    DEFAULT_STRATEGY_CANDIDATES,
    EvidenceQualification,
    IntelligenceAssessment,
    IntelligenceSnapshot,
    SelectionStatus,
    StrategyRequirements,
    StrategySelectionAssessment,
    StrategySelectionEngine,
)
from crypto_bot.strategies import StrategyEnsemble


UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
HASH = "b" * 64


def assessment(component_id: str, *, age_seconds: int = 0, output=None,
               state: AssessmentState = AssessmentState.VALID,
               qualification: EvidenceQualification = EvidenceQualification.RESEARCH_ONLY,
               model_sha256: str | None = None, manifest_sha256: str = HASH) -> IntelligenceAssessment:
    record = CapabilityRegistry().get(component_id)
    available = NOW - timedelta(seconds=age_seconds)
    observed = available - timedelta(minutes=15)
    if output is None:
        output = {
            "btc.regime": {"primary": "up_trend"},
            "btc.trend": {"state": "bull", "trend_strength": 0.6},
            "btc.momentum": {"lookback_672bars_cumulative_log_return": 0.12},
            "btc.volatility": {"current_realized_volatility": 0.015},
            "btc.multi_signal": {"structure": [0.8, 0.0], "structure_names": ["range_location_7d", "breakout_up"]},
        }[component_id]
    return IntelligenceAssessment(
        component_id=component_id,
        component_version=record.version,
        model_sha256=model_sha256 or record.artifact_sha256,
        configuration_sha256=HASH,
        dataset_id="synthetic-i1",
        manifest_sha256=manifest_sha256,
        instrument_id="BTCUSDT-PERP",
        venue="BINANCE_USDM",
        assessment_timestamp=NOW,
        latest_source_observation_timestamp=observed,
        latest_input_availability_timestamp=available,
        state=state,
        output=output if state is AssessmentState.VALID else None,
        uncertainty={"kind": "synthetic; not calibrated"},
        calibration_status="not_calibrated",
        evidence_qualification=qualification,
        limitations=("synthetic fixture",),
        rejection_reason="synthetic rejection" if state is AssessmentState.REJECTED else None,
    )


def snapshot(*component_ids: str, trend_state: str = "bull", regime: str = "up_trend",
             trend_age: int = 0, model_mismatch: str | None = None) -> IntelligenceSnapshot:
    outputs = {
        "btc.regime": {"primary": regime},
        "btc.trend": {"state": trend_state, "trend_strength": 0.6},
        "btc.momentum": {"lookback_672bars_cumulative_log_return": 0.12},
        "btc.volatility": {"current_realized_volatility": 0.015},
        "btc.multi_signal": {"structure": [0.8, 0.0], "structure_names": ["range_location_7d", "breakout_up"]},
    }
    items = []
    for component_id in component_ids:
        items.append(assessment(component_id,
                                age_seconds=trend_age if component_id == "btc.trend" else 0,
                                output=outputs[component_id],
                                model_sha256=HASH if component_id == model_mismatch else None))
    return IntelligenceSnapshot(NOW, "synthetic-i1", "BTCUSDT-PERP", "BINANCE_USDM", tuple(items))


class StrategySelectionTests(unittest.TestCase):
    def test_catalog_adapts_exact_existing_strategy_ids_and_allowed_regimes(self):
        existing = {strategy.name: tuple(sorted(regime.value for regime in strategy.allowed_regimes))
                    for strategy in StrategyEnsemble().strategies}
        adapted = {candidate.strategy_id: candidate.requirements.allowed_regimes
                   for candidate in DEFAULT_STRATEGY_CANDIDATES}
        self.assertEqual(existing, adapted)
        self.assertEqual({"trend_following", "breakout", "momentum", "mean_reversion"}, set(adapted))
        self.assertTrue(all(candidate.limitations for candidate in DEFAULT_STRATEGY_CANDIDATES))

    def test_valid_context_generates_only_research_hypotheses_and_abstains(self):
        evidence = tuple(f"btc.{name}" for name in ("regime", "trend", "momentum", "volatility", "multi_signal"))
        result = StrategySelectionEngine().assess(snapshot(*evidence))
        self.assertEqual(SelectionStatus.ABSTAIN, result.status)
        self.assertIsNone(result.selected_strategy_id)
        self.assertFalse(result.actionable)
        self.assertTrue(all(not item.actionable for item in result.hypotheses))
        trend = next(item for item in result.hypotheses if item.strategy_id == "trend_following")
        self.assertTrue(trend.hypothesis_generated)
        self.assertEqual({"btc.regime", "btc.trend"}, {ref.component_id for ref in trend.supporting_assessments})
        self.assertTrue(all(ref.dataset_id == "synthetic-i1" and ref.manifest_sha256 == HASH
                            and ref.instrument_id == "BTCUSDT-PERP" and ref.venue == "BINANCE_USDM"
                            for ref in trend.supporting_assessments))
        self.assertTrue(any("insufficient_qualification" in reason
                            for item in result.hypotheses for reason in item.missing_or_conflicting_evidence))
        self.assertIn("research_only", " ".join(result.abstention_reasons))

    def test_missing_and_unavailable_required_assessments_abstain(self):
        only_regime = StrategySelectionEngine().assess(snapshot("btc.regime"))
        trend = next(item for item in only_regime.hypotheses if item.strategy_id == "trend_following")
        self.assertFalse(trend.hypothesis_generated)
        self.assertIn("missing_assessment:btc.trend", trend.missing_or_conflicting_evidence)

        unavailable = IntelligenceAssessment(
            "btc.trend", CapabilityRegistry().get("btc.trend").version,
            CapabilityRegistry().get("btc.trend").artifact_sha256, HASH, "synthetic-i1", HASH,
            "BTCUSDT-PERP", "BINANCE_USDM", NOW, NOW - timedelta(minutes=15), NOW,
            AssessmentState.UNAVAILABLE, calibration_status="not_assessed",
            evidence_qualification=EvidenceQualification.RESEARCH_ONLY,
            limitations=("synthetic unavailable",),
        )
        snap = IntelligenceSnapshot(NOW, "synthetic-i1", "BTCUSDT-PERP", "BINANCE_USDM",
                                    (assessment("btc.regime"), unavailable))
        result = StrategySelectionEngine().assess(snap)
        trend = next(item for item in result.hypotheses if item.strategy_id == "trend_following")
        self.assertFalse(trend.hypothesis_generated)
        self.assertIn("assessment_not_valid:btc.trend:unavailable", trend.missing_or_conflicting_evidence)
        self.assertIsNone(result.selected_strategy_id)

    def test_stale_evidence_abstains(self):
        result = StrategySelectionEngine().assess(
            snapshot("btc.regime", "btc.trend", trend_age=3601))
        trend = next(item for item in result.hypotheses if item.strategy_id == "trend_following")
        self.assertFalse(trend.hypothesis_generated)
        self.assertIn("stale_assessment:btc.trend", trend.missing_or_conflicting_evidence)

    def test_conflicting_regime_and_trend_abstains(self):
        result = StrategySelectionEngine().assess(
            snapshot("btc.regime", "btc.trend", trend_state="bear", regime="up_trend"))
        trend = next(item for item in result.hypotheses if item.strategy_id == "trend_following")
        self.assertFalse(trend.hypothesis_generated)
        self.assertIn("conflicting_directional_context", trend.missing_or_conflicting_evidence)
        self.assertIsNone(result.selected_strategy_id)

    def test_non_allowed_market_context_does_not_generate_candidate_hypothesis(self):
        result = StrategySelectionEngine().assess(
            snapshot("btc.regime", "btc.trend", regime="bear_trend", trend_state="bear"))
        mean_reversion = next(item for item in result.hypotheses if item.strategy_id == "mean_reversion")
        self.assertFalse(mean_reversion.hypothesis_generated)
        self.assertIn("regime_not_allowed:bear_trend", mean_reversion.missing_or_conflicting_evidence)

    def test_qualification_elevation_and_canonical_provenance_mismatch_fail_closed(self):
        elevated = assessment("btc.regime", qualification=EvidenceQualification.INDEPENDENTLY_VALIDATED)
        elevated_snapshot = IntelligenceSnapshot(NOW, "synthetic-i1", "BTCUSDT-PERP", "BINANCE_USDM", (elevated,))
        result = StrategySelectionEngine().assess(elevated_snapshot)
        self.assertIn("canonical_identity_mismatch:btc.regime", result.abstention_reasons)
        self.assertFalse(any(item.hypothesis_generated for item in result.hypotheses))

        split_manifest = assessment("btc.trend", manifest_sha256="c" * 64)
        inconsistent = IntelligenceSnapshot(
            NOW, "synthetic-i1", "BTCUSDT-PERP", "BINANCE_USDM",
            (assessment("btc.regime"), split_manifest))
        result = StrategySelectionEngine().assess(inconsistent)
        self.assertIn("input_manifest_mismatch", result.abstention_reasons)
        self.assertFalse(any(item.hypothesis_generated for item in result.hypotheses))

        mismatch_snapshot = snapshot("btc.regime", "btc.trend", model_mismatch="btc.regime")
        result = StrategySelectionEngine().assess(mismatch_snapshot)
        self.assertIn("canonical_identity_mismatch:btc.regime", result.abstention_reasons)
        self.assertFalse(any(item.hypothesis_generated for item in result.hypotheses))

    def test_snapshot_identity_is_recomputed_before_use(self):
        authentic = snapshot("btc.regime", "btc.trend")
        forged = replace(authentic, snapshot_id=HASH)
        with self.assertRaisesRegex(ValueError, "canonical"):
            StrategySelectionEngine().assess(forged)

    def test_selection_output_is_deterministic_and_actionable_construction_is_rejected(self):
        engine = StrategySelectionEngine()
        snap = snapshot("btc.regime", "btc.trend")
        first = engine.assess(snap)
        second = engine.assess(snap)
        self.assertEqual(first.selection_id, second.selection_id)
        self.assertEqual(first.to_dict(), second.to_dict())
        with self.assertRaisesRegex(ValueError, "cannot select"):
            StrategySelectionAssessment(
                source_snapshot_id=snap.snapshot_id, dataset_id=snap.dataset_id,
                instrument_id=snap.instrument_id, venue=snap.venue, generated_at=NOW,
                hypotheses=(), abstention_reasons=("test",), selected_strategy_id="trend_following")
        with self.assertRaisesRegex(ValueError, "cannot select"):
            StrategySelectionAssessment(
                source_snapshot_id=snap.snapshot_id, dataset_id=snap.dataset_id,
                instrument_id=snap.instrument_id, venue=snap.venue, generated_at=NOW,
                hypotheses=(), abstention_reasons=("test",), actionable=True)

    def test_requirements_cannot_lower_independent_validation_floor(self):
        with self.assertRaisesRegex(ValueError, "cannot lower"):
            StrategyRequirements(("btc.regime",), ("bull_trend",),
                                 minimum_qualification=EvidenceQualification.RESEARCH_ONLY)

    def test_engine_has_no_replaceable_registry_or_candidate_state(self):
        engine = StrategySelectionEngine()
        fabricated_registry = CapabilityRegistry()
        with self.assertRaises(AttributeError):
            engine._registry = fabricated_registry
        with self.assertRaises(AttributeError):
            engine._candidates = ()
        with self.assertRaises(AttributeError):
            engine.candidates = ()
        self.assertEqual(DEFAULT_STRATEGY_CANDIDATES, engine.candidates)

    def test_fabricated_registry_cannot_change_research_qualification(self):
        class FakeRegistry(CapabilityRegistry):
            def get(self, component_id):
                record = super().get(component_id)
                return replace(record, qualification=EvidenceQualification.INDEPENDENTLY_VALIDATED)

        engine = StrategySelectionEngine()
        with self.assertRaises(AttributeError):
            engine._registry = FakeRegistry()
        result = engine.assess(snapshot("btc.regime", "btc.trend"))
        self.assertEqual(SelectionStatus.ABSTAIN, result.status)
        self.assertTrue(any("insufficient_qualification" in reason
                            for item in result.hypotheses for reason in item.missing_or_conflicting_evidence))

    def test_valid_v1_output_contains_only_canonical_strategy_ids(self):
        result = StrategySelectionEngine().assess(snapshot("btc.regime", "btc.trend"))
        actual = {item.strategy_id for item in result.hypotheses}
        expected = {"trend_following", "breakout", "momentum", "mean_reversion"}
        self.assertEqual(expected, actual)
        self.assertEqual("abstain", result.to_dict()["status"])
        self.assertIsNone(result.to_dict()["selected_strategy_id"])
        self.assertFalse(result.to_dict()["actionable"])

    def test_schema_matches_runtime_contract(self):
        result = StrategySelectionEngine().assess(
            snapshot("btc.regime", "btc.trend", "btc.momentum", "btc.volatility", "btc.multi_signal"))
        schema_path = Path(__file__).resolve().parents[1] / "schemas" / "athena_strategy_suitability.v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        validator.validate(result.to_dict())
        invalid = result.to_dict()
        invalid["selected_strategy_id"] = "trend_following"
        with self.assertRaises(Exception):
            validator.validate(invalid)
        invalid = result.to_dict()
        invalid["status"] = "selected"
        with self.assertRaises(Exception):
            validator.validate(invalid)

    def test_module_has_no_portfolio_or_execution_import_boundary(self):
        source = (Path(__file__).resolve().parents[1] / "crypto_bot" / "intelligence" / "strategy_selection.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
        forbidden = ("portfolio", "evolution", "execution", "exchange", "order", "decisionproducer")
        self.assertFalse([name for name in imported if any(part in name.lower() for part in forbidden)])
        self.assertNotIn("DecisionProducer", source)
        self.assertNotIn("PortfolioDecision", source)


if __name__ == "__main__":
    unittest.main()
