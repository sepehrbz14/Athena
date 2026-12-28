from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker

from crypto_bot.intelligence import (
    AssessmentState,
    CapabilityRegistry,
    CrossLayerReadinessEngine,
    EvidenceQualification,
    IntelligenceAssessment,
    IntelligenceSnapshot,
    PortfolioContextEngine,
    PolicyStatus,
    RiskConfigurationStatus,
    RiskPolicyContextEngine,
    StrategySelectionEngine,
)
from crypto_bot.intelligence.portfolio_context import PortfolioContextAssessment
from crypto_bot.intelligence.risk_policy_context import RiskPolicyContextAssessment
from crypto_bot.intelligence.strategy_selection import StrategySelectionAssessment
from crypto_bot.portfolio_simulator import (
    PendingOrderSnapshot,
    PortfolioRiskConfig,
    PortfolioSafetyState,
    PortfolioSnapshot,
    PositionSnapshot,
)


UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
HASH = "c" * 64


def make_selection(*, trend_state: str = "bull", dataset_id: str = "synthetic-i4") -> StrategySelectionAssessment:
    outputs = {
        "btc.regime": {"primary": "up_trend"},
        "btc.trend": {"state": trend_state, "trend_strength": 0.6},
        "btc.momentum": {"lookback_672bars_cumulative_log_return": 0.12},
        "btc.volatility": {"current_realized_volatility": 0.015},
        "btc.multi_signal": {"structure": [0.8, 0.0],
                             "structure_names": ["range_location_7d", "breakout_up"]},
    }
    assessments = []
    for component_id, output in outputs.items():
        record = CapabilityRegistry().get(component_id)
        assessments.append(IntelligenceAssessment(
            component_id, record.version, record.artifact_sha256, HASH, dataset_id, HASH,
            "BTCUSDT-PERP", "BINANCE_USDM", NOW, NOW - timedelta(minutes=15), NOW,
            AssessmentState.VALID, output=output, uncertainty={"kind": "synthetic"},
            calibration_status="not_calibrated", evidence_qualification=EvidenceQualification.RESEARCH_ONLY,
        ))
    snapshot = IntelligenceSnapshot(NOW, dataset_id, "BTCUSDT-PERP", "BINANCE_USDM", tuple(assessments))
    return StrategySelectionEngine().assess(snapshot)


def make_portfolio(*, config: PortfolioRiskConfig | None = None, **changes) -> PortfolioSnapshot:
    config = config or PortfolioRiskConfig()
    values = {
        "timestamp": NOW,
        "cash_usdt": 9_000.0,
        "equity_usdt": 10_000.0,
        "available_collateral_usdt": 5_000.0,
        "used_margin_usdt": 2_000.0,
        "reserved_margin_usdt": 500.0,
        "reserved_collateral_usdt": 400.0,
        "gross_exposure_usdt": 6_000.0,
        "aggregate_stop_risk_usdt": 200.0,
        "maintenance_margin_usdt": 100.0,
        "margin_utilization": 0.4,
        "initial_margin_utilization": 0.25,
        "safety_state": PortfolioSafetyState.NORMAL,
        "liquidation_required": False,
        "leverage": 0.6,
        "drawdown_fraction": 0.02,
        "return_fraction": -0.02,
        "positions": (),
        "pending_orders": (),
        "recent_rejections": (),
        "risk_config_sha256": config.canonical_sha256,
    }
    values.update(changes)
    return PortfolioSnapshot(**values)


def position(position_id: str, instrument: str = "BTCUSDT-PERP", *, notional: float = 1_000.0,
             risk: float = 20.0) -> PositionSnapshot:
    return PositionSnapshot(position_id, instrument, "trend_following", position_id, "long", 0.1,
                            100.0, 100.0, 90.0, notional, risk, 2.0, 50.0, 0.1)


def order(order_id: str, instrument: str, *, notional: float = 1_000.0) -> PendingOrderSnapshot:
    return PendingOrderSnapshot(order_id, instrument, "breakout", order_id, "long", notional / 100.0,
                                100.0, notional / 2.0, NOW + timedelta(minutes=15))


def make_chain(*, selection: StrategySelectionAssessment | None = None,
               portfolio: PortfolioSnapshot | None = None,
               config: PortfolioRiskConfig | None = None):
    config = config or PortfolioRiskConfig()
    selection = selection or make_selection()
    portfolio = portfolio or make_portfolio(config=config)
    i2 = PortfolioContextEngine().assess(selection, portfolio, target_instrument_id="BTCUSDT-PERP")
    i3 = RiskPolicyContextEngine().assess(i2, portfolio, config)
    i4 = CrossLayerReadinessEngine().assess(selection, i2, i3, portfolio)
    return selection, i2, i3, portfolio, i4


class CrossLayerReadinessTests(unittest.TestCase):
    def test_valid_join_is_deterministic_explainable_and_always_abstains(self):
        config = PortfolioRiskConfig()
        selection, i2, i3, portfolio, result = make_chain(config=config)
        again = CrossLayerReadinessEngine().assess(selection, i2, i3, portfolio)
        self.assertEqual(result.assessment_id, again.assessment_id)
        self.assertEqual(result.to_dict(), again.to_dict())
        self.assertEqual("abstain", result.status)
        self.assertIsNone(result.selected_strategy_id)
        self.assertFalse(result.actionable)
        self.assertEqual(4, len(result.candidates))
        self.assertTrue(all(not item.decision_ready for item in result.candidates))
        self.assertTrue(all(item.exposure is not None for item in result.candidates))
        self.assertEqual("context_complete_unqualified", result.readiness_state.value)
        self.assertTrue(any("research-only" in item for item in result.account_blockers))
        self.assertTrue(all(f"i1_abstention:{reason}" in result.account_blockers
                            for reason in selection.abstention_reasons))
        self.assertTrue(all(any(ref.qualification is EvidenceQualification.RESEARCH_ONLY for ref in item.evidence)
                            for item in result.candidates))
        self.assertTrue(all(item.policy_diagnostics for item in result.candidates))

    def test_i2_selection_identity_mismatch_is_rejected(self):
        first, i2, i3, portfolio, _ = make_chain()
        second = make_selection(dataset_id="another-synthetic-stream")
        with self.assertRaisesRegex(ValueError, "source selection ID"):
            CrossLayerReadinessEngine().assess(second, i2, i3, portfolio)

    def test_i2_portfolio_hash_mismatch_is_rejected(self):
        selection, i2, i3, portfolio, _ = make_chain()
        changed_i2 = replace(i2, portfolio_snapshot_sha256="d" * 64, assessment_id="")
        changed_i3 = replace(i3, source_i2_assessment_id=changed_i2.assessment_id, assessment_id="")
        with self.assertRaisesRegex(ValueError, "I2 portfolio hash"):
            CrossLayerReadinessEngine().assess(selection, changed_i2, changed_i3, portfolio)

    def test_i2_target_instrument_mismatch_is_rejected(self):
        selection, i2, i3, portfolio, _ = make_chain()
        changed_i2 = replace(i2, target_instrument_id="ETHUSDT-PERP", assessment_id="")
        changed_i3 = replace(i3, source_i2_assessment_id=changed_i2.assessment_id, assessment_id="")
        with self.assertRaisesRegex(ValueError, "target instrument"):
            CrossLayerReadinessEngine().assess(selection, changed_i2, changed_i3, portfolio)

    def test_i2_and_portfolio_timestamp_mismatches_are_rejected(self):
        selection, i2, i3, portfolio, _ = make_chain()
        changed_i2 = replace(i2, portfolio_snapshot_timestamp=NOW + timedelta(seconds=1),
                             generated_at=NOW + timedelta(seconds=1), assessment_id="")
        changed_i3 = replace(i3, source_i2_assessment_id=changed_i2.assessment_id,
                             portfolio_snapshot_timestamp=NOW + timedelta(seconds=1),
                             generated_at=NOW + timedelta(seconds=1), assessment_id="")
        with self.assertRaisesRegex(ValueError, "timestamps must match"):
            CrossLayerReadinessEngine().assess(selection, changed_i2, changed_i3, portfolio)

    def test_i3_source_i2_i1_portfolio_and_timestamp_mismatches_are_rejected(self):
        selection, i2, i3, portfolio, _ = make_chain()
        cases = (
            (replace(i3, source_i2_assessment_id="d" * 64, assessment_id=""), "source I2"),
            (replace(i3, source_i1_selection_id="d" * 64, assessment_id=""), "source I1"),
            (replace(i3, portfolio_snapshot_sha256="d" * 64, assessment_id=""), "portfolio hash"),
            (replace(i3, portfolio_snapshot_timestamp=NOW + timedelta(seconds=1),
                     generated_at=NOW + timedelta(seconds=1), assessment_id=""), "I3 timestamp"),
        )
        for broken, expected in cases:
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                CrossLayerReadinessEngine().assess(selection, i2, broken, portfolio)

    def test_snapshot_mutation_after_i2_creation_is_rejected(self):
        selection, i2, i3, portfolio, _ = make_chain()
        changed = replace(portfolio, equity_usdt=portfolio.equity_usdt - 1.0)
        with self.assertRaisesRegex(ValueError, "I2 portfolio hash"):
            CrossLayerReadinessEngine().assess(selection, i2, i3, changed)

    def test_risk_config_identity_and_status_consistency_are_verified(self):
        config = PortfolioRiskConfig()
        selection, i2, i3, portfolio, _ = make_chain(config=config)
        with self.assertRaisesRegex(ValueError, "configuration identity"):
            CrossLayerReadinessEngine().assess(
                selection, i2, replace(i3, risk_config_sha256="d" * 64, assessment_id=""), portfolio)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            CrossLayerReadinessEngine().assess(
                selection, i2,
                replace(i3, risk_configuration_status=RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE,
                        assessment_id=""),
                portfolio,
            )
        impossible = replace(i3, constraints=tuple(
            replace(row, status=PolicyStatus.EXCEEDED)
            if row.constraint_id == "max_gross_exposure_usdt" else row for row in i3.constraints
        ), assessment_id="")
        self.assertNotEqual(impossible.assessment_id, i3.assessment_id)
        with self.assertRaisesRegex(ValueError, "internally inconsistent"):
            CrossLayerReadinessEngine().assess(selection, i2, impossible, portfolio)
        false_observation = replace(i3, constraints=tuple(
            replace(row, observed_value=row.observed_value + 1.0)
            if row.constraint_id == "max_gross_exposure_usdt" else row for row in i3.constraints
        ), assessment_id="")
        with self.assertRaisesRegex(ValueError, "does not match PortfolioSnapshot"):
            CrossLayerReadinessEngine().assess(selection, i2, false_observation, portfolio)

        unknown_static = replace(i3, constraints=i3.constraints +
                                 (replace(i3.constraints[0], constraint_id="invented_static_policy"),),
                                 assessment_id="")
        with self.assertRaisesRegex(ValueError, "constraint catalog mismatch"):
            CrossLayerReadinessEngine().assess(selection, i2, unknown_static, portfolio)
        unknown_instrument = replace(i3, constraints=i3.constraints +
                                     (replace(i3.constraints[-1],
                                              constraint_id="max_instrument_notional_usdt:SOLUSDT-PERP"),),
                                     assessment_id="")
        with self.assertRaisesRegex(ValueError, "constraint catalog mismatch"):
            CrossLayerReadinessEngine().assess(selection, i2, unknown_instrument, portfolio)
        missing_required = replace(i3, constraints=i3.constraints[:-1], assessment_id="")
        with self.assertRaisesRegex(ValueError, "constraint catalog mismatch"):
            CrossLayerReadinessEngine().assess(selection, i2, missing_required, portfolio)
        duplicate = replace(i3, constraints=i3.constraints + (i3.constraints[0],), assessment_id="")
        with self.assertRaisesRegex(ValueError, "duplicate constraint"):
            CrossLayerReadinessEngine().assess(selection, i2, duplicate, portfolio)

    def test_complete_constraint_catalog_accepts_all_portfolio_instruments(self):
        config = PortfolioRiskConfig()
        portfolio = make_portfolio(config=config, positions=(
            position("btc", "BTCUSDT-PERP"), position("eth", "ETHUSDT-PERP")),
            pending_orders=(order("sol", "SOLUSDT-PERP"),))
        selection = make_selection()
        i2 = PortfolioContextEngine().assess(selection, portfolio, target_instrument_id="BTCUSDT-PERP")
        i3 = RiskPolicyContextEngine().assess(i2, portfolio, config)
        result = CrossLayerReadinessEngine().assess(selection, i2, i3, portfolio)
        ids = {item.constraint_id for item in result.account_policy_diagnostics}
        for instrument in ("BTCUSDT-PERP", "ETHUSDT-PERP", "SOLUSDT-PERP"):
            self.assertIn(f"max_instrument_notional_usdt:{instrument}", ids)
            self.assertIn(f"maintenance_margin_rate:{instrument}", ids)
        self.assertIn("configured_entry_leverage", ids)
        self.assertIn("maintenance_margin_rate:default", ids)

    def test_missing_risk_configuration_is_explicitly_incomplete_not_repaired(self):
        portfolio = make_portfolio(risk_config_sha256=None)
        selection = make_selection()
        i2 = PortfolioContextEngine().assess(selection, portfolio, target_instrument_id="BTCUSDT-PERP")
        i3 = RiskPolicyContextEngine().assess(i2, portfolio, None)
        result = CrossLayerReadinessEngine().assess(selection, i2, i3, portfolio)
        self.assertEqual(RiskConfigurationStatus.MISSING_SNAPSHOT_PROVENANCE,
                         result.risk_configuration_status)
        self.assertEqual("context_incomplete", result.readiness_state.value)
        self.assertTrue(any("configured policy thresholds" in item for item in result.account_blockers))
        self.assertTrue(all(item.configured_threshold is None for item in result.account_policy_diagnostics))
        invalid_unavailable = replace(
            i3,
            constraints=(replace(i3.constraints[0], comparison="maximum"),) + i3.constraints[1:],
            assessment_id="",
        )
        with self.assertRaisesRegex(ValueError, "without snapshot config provenance"):
            CrossLayerReadinessEngine().assess(selection, i2, invalid_unavailable, portfolio)

        configured = PortfolioRiskConfig()
        configured_portfolio = make_portfolio(config=configured)
        configured_i2 = PortfolioContextEngine().assess(
            selection, configured_portfolio, target_instrument_id="BTCUSDT-PERP")
        unavailable_i3 = RiskPolicyContextEngine().assess(configured_i2, configured_portfolio, None)
        unavailable_result = CrossLayerReadinessEngine().assess(
            selection, configured_i2, unavailable_i3, configured_portfolio)
        self.assertEqual(RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE,
                         unavailable_result.risk_configuration_status)
        self.assertEqual("context_incomplete", unavailable_result.readiness_state.value)
        self.assertTrue(all(item.configured_threshold is None
                            for item in unavailable_result.account_policy_diagnostics))

    def test_subclassed_input_contracts_cannot_spoof_serialized_provenance(self):
        selection, i2, i3, portfolio, _ = make_chain()

        class FakeI1(StrategySelectionAssessment):
            __slots__ = ()
            def to_dict(self): return selection.to_dict()

        fake_i1 = FakeI1(**{name: getattr(selection, name) for name in selection.__dataclass_fields__})
        with self.assertRaisesRegex(TypeError, "exact canonical I1"):
            CrossLayerReadinessEngine().assess(fake_i1, i2, i3, portfolio)

        class FakeI2(PortfolioContextAssessment):
            __slots__ = ()
            def to_dict(self): return i2.to_dict()

        fake_i2 = FakeI2(**{name: getattr(i2, name) for name in i2.__dataclass_fields__})
        with self.assertRaisesRegex(TypeError, "exact canonical I2"):
            CrossLayerReadinessEngine().assess(selection, fake_i2, i3, portfolio)

        class FakeI3(RiskPolicyContextAssessment):
            __slots__ = ()
            def to_dict(self): return i3.to_dict()

        fake_i3 = FakeI3(**{name: getattr(i3, name) for name in i3.__dataclass_fields__})
        with self.assertRaisesRegex(TypeError, "exact canonical I3"):
            CrossLayerReadinessEngine().assess(selection, i2, fake_i3, portfolio)

    def test_duplicate_and_unknown_strategy_ids_are_rejected(self):
        selection, initial_i2, initial_i3, portfolio, _ = make_chain()
        duplicate = replace(selection, hypotheses=selection.hypotheses + (selection.hypotheses[0],),
                            selection_id="")
        i2 = PortfolioContextEngine().assess(duplicate, portfolio, target_instrument_id="BTCUSDT-PERP")
        i3 = RiskPolicyContextEngine().assess(i2, portfolio, PortfolioRiskConfig())
        with self.assertRaisesRegex(ValueError, "duplicate strategy"):
            CrossLayerReadinessEngine().assess(duplicate, i2, i3, portfolio)

        unknown_hypothesis = replace(selection.hypotheses[0], strategy_id="invented_strategy")
        unknown = replace(selection, hypotheses=(unknown_hypothesis,), selection_id="")
        i2_unknown = PortfolioContextEngine().assess(unknown, portfolio, target_instrument_id="BTCUSDT-PERP")
        i3_unknown = RiskPolicyContextEngine().assess(i2_unknown, portfolio, PortfolioRiskConfig())
        with self.assertRaisesRegex(ValueError, "unknown strategy"):
            CrossLayerReadinessEngine().assess(unknown, i2_unknown, i3_unknown, portfolio)

        missing_candidate = replace(selection, hypotheses=selection.hypotheses[:-1], selection_id="")
        with self.assertRaisesRegex(ValueError, "every canonical strategy candidate"):
            CrossLayerReadinessEngine().assess(missing_candidate, initial_i2, initial_i3, portfolio)

        selection, i2, _, portfolio, _ = make_chain()
        duplicate_exposures = replace(i2, strategy_exposures=(i2.strategy_exposures[0],
                                                               i2.strategy_exposures[0],),
                                      assessment_id="")
        i3_duplicate = RiskPolicyContextEngine().assess(duplicate_exposures, portfolio,
                                                        PortfolioRiskConfig())
        with self.assertRaisesRegex(ValueError, "duplicate strategy exposure"):
            CrossLayerReadinessEngine().assess(selection, duplicate_exposures, i3_duplicate, portfolio)
        unknown_exposure = replace(i2.strategy_exposures[0], strategy_id="invented_strategy")
        unknown_exposures = replace(i2, strategy_exposures=(unknown_exposure,), assessment_id="")
        i3_unknown_exposure = RiskPolicyContextEngine().assess(unknown_exposures, portfolio,
                                                               PortfolioRiskConfig())
        with self.assertRaisesRegex(ValueError, "unknown strategy identifier in I2"):
            CrossLayerReadinessEngine().assess(selection, unknown_exposures, i3_unknown_exposure, portfolio)

    def test_missing_candidate_exposure_is_reported_without_inference(self):
        selection, i2, _, portfolio, _ = make_chain()
        changed_i2 = replace(i2, strategy_exposures=i2.strategy_exposures[:-1], assessment_id="")
        i3 = RiskPolicyContextEngine().assess(changed_i2, portfolio, PortfolioRiskConfig())
        result = CrossLayerReadinessEngine().assess(selection, changed_i2, i3, portfolio)
        missing = [item for item in result.candidates if item.exposure is None]
        self.assertEqual(1, len(missing))
        self.assertIn("i2_strategy_exposure_observation_missing", missing[0].readiness_blockers)
        self.assertEqual("context_incomplete", missing[0].readiness_state.value)
        self.assertTrue(any("exposure observations are missing" in item for item in result.account_blockers))

    def test_multiple_policy_violations_and_i1_conflicts_remain_visible(self):
        config = PortfolioRiskConfig(
            max_gross_exposure_usdt=5_000.0, max_instrument_notional_usdt=500.0,
            max_simultaneous_positions=1, max_used_margin_fraction=0.2,
            minimum_free_collateral_usdt=6_000.0, max_aggregate_stop_risk_usdt=100.0,
            max_leverage=1.0, leverage=1.0, margin_warning_utilization=0.4,
        )
        portfolio = make_portfolio(config=config,
            positions=(position("p1", notional=1_000.0, risk=120.0),),
            pending_orders=(order("o1", "ETHUSDT-PERP", notional=1_000.0),),
            gross_exposure_usdt=5_001.0, initial_margin_utilization=0.21,
            available_collateral_usdt=5_999.0, aggregate_stop_risk_usdt=120.0, leverage=1.1)
        selection = make_selection(trend_state="bear")
        i2 = PortfolioContextEngine().assess(selection, portfolio, target_instrument_id="BTCUSDT-PERP")
        i3 = RiskPolicyContextEngine().assess(i2, portfolio, config)
        result = CrossLayerReadinessEngine().assess(selection, i2, i3, portfolio)
        exceeded = [item for item in result.account_policy_diagnostics if item.status is PolicyStatus.EXCEEDED]
        self.assertGreaterEqual(len(exceeded), 6)
        self.assertEqual("context_incomplete", result.readiness_state.value)
        trend = next(item for item in result.candidates if item.strategy_id == "trend_following")
        self.assertTrue(any("conflicting_directional_context" in item
                            for item in trend.missing_or_conflicting_evidence))
        self.assertTrue(any(item.constraint_id == "max_instrument_notional_usdt:BTCUSDT-PERP"
                            for item in trend.policy_diagnostics))
        eth_constraint = "max_instrument_notional_usdt:ETHUSDT-PERP"
        self.assertTrue(any(item.constraint_id == eth_constraint
                            for item in result.account_policy_diagnostics))
        self.assertFalse(any(item.constraint_id == eth_constraint for item in trend.policy_diagnostics))
        self.assertFalse(any(f"risk_policy_exceeded:{eth_constraint}" in item
                             for item in trend.readiness_blockers))
        self.assertIsNone(result.selected_strategy_id)
        self.assertFalse(result.actionable)

        nonconflicting = make_selection()
        clean_i2 = PortfolioContextEngine().assess(nonconflicting, portfolio,
                                                   target_instrument_id="BTCUSDT-PERP")
        clean_i3 = RiskPolicyContextEngine().assess(clean_i2, portfolio, config)
        clean_result = CrossLayerReadinessEngine().assess(nonconflicting, clean_i2, clean_i3, portfolio)
        self.assertEqual("context_complete_with_policy_blockers", clean_result.readiness_state.value)

    def test_nested_output_is_immutable_and_schema_validates_exact_file(self):
        _, _, _, _, result = make_chain()
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            result.candidates[0].decision_ready = True
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            result.account_policy_diagnostics[0].status = PolicyStatus.EXCEEDED
        with self.assertRaisesRegex(ValueError, "nonempty strings"):
            replace(result.candidates[0], limitations=(["mutable nested list"],))
        schema_path = Path(__file__).resolve().parents[1] / "schemas" / \
            "athena_cross_layer_readiness_assessment.v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        validator.validate(result.to_dict())
        candidate_payload = result.to_dict()["candidates"]
        invalid_candidate_sets = (
            candidate_payload[:-1],
            candidate_payload[:-1] + [dict(candidate_payload[0])],
            candidate_payload[:-1] + [{**candidate_payload[-1], "strategy_id": "unknown_strategy"}],
        )
        for candidates in invalid_candidate_sets:
            with self.subTest(candidate_ids=[item["strategy_id"] for item in candidates]):
                with self.assertRaises(Exception):
                    validator.validate({**result.to_dict(), "candidates": candidates})
        invalid_cases = (
            {**result.to_dict(), "readiness_state": "approved"},
            {**result.to_dict(), "selected_strategy_id": "trend_following"},
            {**result.to_dict(), "actionable": True},
            {**result.to_dict(), "assessment_id": "z" * 64},
            {**result.to_dict(), "generated_at": "2026-12-27T12:00:00+01:00"},
            {key: value for key, value in result.to_dict().items() if key != "source_i3_assessment_id"},
        )
        for payload in invalid_cases:
            with self.subTest(payload=payload):
                with self.assertRaises(Exception):
                    validator.validate(payload)

    def test_module_has_no_decision_allocation_ledger_or_exchange_dependency(self):
        path = Path(__file__).resolve().parents[1] / "crypto_bot" / "intelligence" / \
            "cross_layer_readiness.py"
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
        forbidden = ("decisionproducer", "execution", "exchange", "ledger", "allocator", "orders")
        self.assertFalse([name for name in imports if any(item in name.lower() for item in forbidden)])
        for forbidden_name in ("PortfolioDecision", "DecisionProducer", "PortfolioSimulator", "PortfolioLedger"):
            self.assertNotIn(forbidden_name, source)


if __name__ == "__main__":
    unittest.main()
