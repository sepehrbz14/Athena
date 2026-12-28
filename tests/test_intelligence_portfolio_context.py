from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker

from crypto_bot.intelligence import (
    AssessmentState, CapabilityRegistry, EvidenceQualification, IntelligenceAssessment,
    IntelligenceSnapshot, PortfolioContextEngine,
    SelectionStatus, StrategySelectionEngine,
)
from crypto_bot.portfolio_simulator import (
    PendingOrderSnapshot, PortfolioSafetyState, PortfolioSnapshot, PositionSnapshot,
)


UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
HASH = "c" * 64


def make_selection(*, trend_state="bull", component_ids=("btc.regime", "btc.trend")):
    items = []
    outputs = {"btc.regime": {"primary": "up_trend"},
               "btc.trend": {"state": trend_state, "trend_strength": 0.6}}
    for component_id in component_ids:
        output = outputs[component_id]
        record = CapabilityRegistry().get(component_id)
        items.append(IntelligenceAssessment(
            component_id, record.version, record.artifact_sha256, HASH, "synthetic-i2", HASH,
            "BTCUSDT-PERP", "BINANCE_USDM", NOW, NOW - timedelta(minutes=15), NOW,
            AssessmentState.VALID, output=output, uncertainty={"kind": "synthetic"},
            calibration_status="not_calibrated", evidence_qualification=EvidenceQualification.RESEARCH_ONLY,
        ))
    snapshot = IntelligenceSnapshot(NOW, "synthetic-i2", "BTCUSDT-PERP", "BINANCE_USDM", tuple(items))
    return StrategySelectionEngine().assess(snapshot)


def portfolio(*, positions=(), orders=(), timestamp=NOW,
              state=PortfolioSafetyState.NORMAL, liquidation=False, drawdown=0.0):
    return PortfolioSnapshot(
        timestamp=timestamp, cash_usdt=9_000.0, equity_usdt=9_500.0,
        available_collateral_usdt=5_000.0, used_margin_usdt=2_000.0,
        reserved_margin_usdt=300.0, reserved_collateral_usdt=400.0,
        gross_exposure_usdt=sum(item.notional_usdt for item in positions),
        aggregate_stop_risk_usdt=sum(item.stop_risk_usdt for item in positions),
        maintenance_margin_usdt=100.0, margin_utilization=0.4,
        initial_margin_utilization=0.45, safety_state=state,
        liquidation_required=liquidation, leverage=2.0, drawdown_fraction=drawdown,
        return_fraction=-drawdown, positions=tuple(positions), pending_orders=tuple(orders),
        recent_rejections=(),
    )


def position(position_id, instrument, strategy, direction, notional, risk):
    return PositionSnapshot(position_id, instrument, strategy, position_id, direction, 0.1,
                            100.0, 100.0, 90.0, notional, risk, 2.0, 50.0, 0.2)


def order(order_id, instrument, strategy, direction, reserved):
    return PendingOrderSnapshot(order_id, instrument, strategy, order_id, direction,
                                0.1, 100.0, reserved, NOW + timedelta(minutes=15))


class PortfolioContextTests(unittest.TestCase):
    def test_empty_portfolio_emits_deterministic_non_actionable_diagnostics(self):
        engine = PortfolioContextEngine()
        selection = make_selection()
        account = portfolio()
        result = engine.assess(selection, account, target_instrument_id="BTCUSDT-PERP")
        again = engine.assess(selection, account, target_instrument_id="BTCUSDT-PERP")
        self.assertEqual(result.assessment_id, again.assessment_id)
        self.assertEqual(result.to_dict(), again.to_dict())
        self.assertEqual("abstain", result.status)
        self.assertIsNone(result.selected_strategy_id)
        self.assertFalse(result.actionable)
        self.assertEqual(0, result.diagnostics.position_count)
        self.assertIn("research-only", " ".join(result.abstention_reasons))

    def test_positions_group_by_instrument_strategy_and_capture_long_short_risk(self):
        positions = (
            position("p1", "BTCUSDT-PERP", "trend_following", "long", 1_000.0, 20.0),
            position("p2", "BTCUSDT-PERP", "trend_following", "short", 500.0, 12.0),
            position("p3", "ETHUSDT-PERP", "mean_reversion", "long", 300.0, 5.0),
        )
        result = PortfolioContextEngine().assess(make_selection(), portfolio(positions=positions),
                                                 target_instrument_id="BTCUSDT-PERP")
        btc = next(item for item in result.diagnostics.exposure_groups if item.instrument_id == "BTCUSDT-PERP")
        self.assertEqual(2, btc.position_count)
        self.assertEqual((1, 1), (btc.long_position_count, btc.short_position_count))
        self.assertEqual(1_500.0, btc.gross_notional_usdt)
        self.assertEqual(32.0, btc.aggregate_stop_risk_usdt)
        trend = next(item for item in result.strategy_exposures if item.strategy_id == "trend_following")
        self.assertEqual(2, trend.same_strategy_position_count)
        self.assertEqual(2, trend.same_instrument_position_count)

    def test_pending_orders_and_reserved_collateral_are_reported(self):
        orders = (order("o1", "BTCUSDT-PERP", "breakout", "long", 125.0),
                  order("o2", "BTCUSDT-PERP", "breakout", "short", 75.0))
        result = PortfolioContextEngine().assess(make_selection(), portfolio(orders=orders),
                                                 target_instrument_id="BTCUSDT-PERP")
        group = next(item for item in result.diagnostics.exposure_groups if item.strategy_id == "breakout")
        self.assertEqual(2, group.pending_order_count)
        self.assertEqual(200.0, group.reserved_collateral_usdt)
        breakout = next(item for item in result.strategy_exposures if item.strategy_id == "breakout")
        self.assertEqual(2, breakout.same_instrument_pending_order_count)
        self.assertEqual(200.0, breakout.same_instrument_reserved_collateral_usdt)

    def test_drawdown_margin_warning_and_liquidation_restrictions_remain_authoritative(self):
        for state, liquidation in ((PortfolioSafetyState.MARGIN_WARNING, False),
                                   (PortfolioSafetyState.LIQUIDATION_REQUIRED, True),
                                   (PortfolioSafetyState.PERMANENTLY_HALTED, True)):
            result = PortfolioContextEngine().assess(
                make_selection(), portfolio(state=state, liquidation=liquidation, drawdown=0.45),
                target_instrument_id="BTCUSDT-PERP")
            self.assertEqual(state, result.diagnostics.safety_state)
            self.assertTrue(result.diagnostics.liquidation_required is liquidation)
            self.assertEqual(0.45, result.diagnostics.drawdown_fraction)
            self.assertIn(f"portfolio_safety_restriction:{state.value}", result.abstention_reasons)
            self.assertIsNone(result.selected_strategy_id)
            self.assertFalse(result.actionable)

    def test_timestamp_and_instrument_mismatches_reject(self):
        selection = make_selection()
        with self.assertRaisesRegex(ValueError, "timestamps must match"):
            PortfolioContextEngine().assess(selection, portfolio(timestamp=NOW + timedelta(seconds=1)),
                                             target_instrument_id="BTCUSDT-PERP")
        with self.assertRaisesRegex(ValueError, "does not match"):
            PortfolioContextEngine().assess(selection, portfolio(), target_instrument_id="ETHUSDT-PERP")

    def test_unavailable_or_conflicting_i1_context_remains_abstaining(self):
        conflicting = make_selection(trend_state="bear")
        result = PortfolioContextEngine().assess(conflicting, portfolio(), target_instrument_id="BTCUSDT-PERP")
        self.assertEqual(SelectionStatus.ABSTAIN, conflicting.status)
        self.assertTrue(any("conflict" in note for item in result.strategy_exposures
                            for note in item.observation_notes))
        self.assertIsNone(result.selected_strategy_id)

    def test_incomplete_i1_hypotheses_are_reported_without_promotion(self):
        selection = make_selection(component_ids=("btc.regime",))
        result = PortfolioContextEngine().assess(selection, portfolio(), target_instrument_id="BTCUSDT-PERP")
        self.assertEqual("abstain", result.status)
        self.assertTrue(all(not item.hypothesis_generated for item in selection.hypotheses))
        self.assertTrue(any("context-complete" in note for note in result.diagnostics.observation_notes))
        self.assertIsNone(result.selected_strategy_id)
        self.assertFalse(result.actionable)

    def test_fabricated_selection_provenance_is_rejected(self):
        selection = make_selection()
        with self.assertRaises(ValueError):
            replace(selection, source_snapshot_id=HASH)

    def test_output_is_immutable_and_schema_valid_with_no_allocation_fields(self):
        result = PortfolioContextEngine().assess(make_selection(), portfolio(), target_instrument_id="BTCUSDT-PERP")
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            result.status = "selected"
        self.assertNotIn("risk_budget", json.dumps(result.to_dict()).lower())
        schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" /
                             "athena_portfolio_context_assessment.v1.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(result.to_dict())
        invalid = result.to_dict()
        invalid["actionable"] = True
        with self.assertRaises(Exception):
            Draft202012Validator(schema).validate(invalid)

    def test_module_does_not_import_decision_or_execution_authority(self):
        path = Path(__file__).resolve().parents[1] / "crypto_bot" / "intelligence" / "portfolio_context.py"
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
        forbidden = ("decisionproducer", "portfoliosimulator", "execution", "exchange", "ledger", "evolution")
        self.assertFalse([name for name in imports if any(item in name.lower() for item in forbidden)])
        self.assertNotIn("PortfolioDecision", source)
        self.assertNotIn("DecisionProducer", source)


if __name__ == "__main__":
    unittest.main()
