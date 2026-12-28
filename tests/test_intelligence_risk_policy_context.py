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
    EvidenceQualification,
    IntelligenceAssessment,
    IntelligenceSnapshot,
    PolicyStatus,
    PortfolioContextEngine,
    RiskConfigurationStatus,
    RiskPolicyContextEngine,
    StrategySelectionEngine,
)
from crypto_bot.intelligence.portfolio_context import PortfolioContextAssessment
from crypto_bot.intelligence.strategy_selection import StrategySelectionAssessment
from crypto_bot.portfolio_simulator import (
    ConcurrentPortfolioSimulator,
    PendingOrderSnapshot,
    PortfolioRiskConfig,
    PortfolioSafetyState,
    PortfolioSnapshot,
    PositionSnapshot,
)


UTC = timezone.utc
NOW = datetime(2026, 8, 31, 23, 45, tzinfo=UTC)
HASH = "c" * 64


def make_selection() -> StrategySelectionAssessment:
    assessments = []
    outputs = {
        "btc.regime": {"primary": "up_trend"},
        "btc.trend": {"state": "bull", "trend_strength": 0.6},
    }
    for component_id, output in outputs.items():
        record = CapabilityRegistry().get(component_id)
        assessments.append(IntelligenceAssessment(
            component_id, record.version, record.artifact_sha256, HASH, "synthetic-i3", HASH,
            "BTCUSDT-PERP", "BINANCE_USDM", NOW, NOW - timedelta(minutes=15), NOW,
            AssessmentState.VALID, output=output, uncertainty={"kind": "synthetic"},
            calibration_status="not_calibrated", evidence_qualification=EvidenceQualification.RESEARCH_ONLY,
        ))
    snapshot = IntelligenceSnapshot(NOW, "synthetic-i3", "BTCUSDT-PERP", "BINANCE_USDM", tuple(assessments))
    return StrategySelectionEngine().assess(snapshot)


def make_portfolio(*, config_hash: str | None = None, **changes) -> PortfolioSnapshot:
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
        "risk_config_sha256": config_hash,
    }
    values.update(changes)
    return PortfolioSnapshot(**values)


def position(position_id: str, instrument: str, *, notional: float = 1_000.0,
             risk: float = 20.0) -> PositionSnapshot:
    return PositionSnapshot(position_id, instrument, "trend_following", position_id, "long", 0.1,
                            100.0, 100.0, 90.0, notional, risk, 2.0, 50.0, 0.1)


def order(order_id: str, instrument: str, *, notional: float = 100.0) -> PendingOrderSnapshot:
    return PendingOrderSnapshot(order_id, instrument, "breakout", order_id, "long", notional / 100.0,
                                100.0, notional / 2.0, NOW + timedelta(minutes=15))


def assess(portfolio: PortfolioSnapshot, config: PortfolioRiskConfig | None = None):
    selection = make_selection()
    i2 = PortfolioContextEngine().assess(selection, portfolio, target_instrument_id="BTCUSDT-PERP")
    return RiskPolicyContextEngine().assess(i2, portfolio, config)


class RiskPolicyContextTests(unittest.TestCase):
    def test_simulator_snapshot_captures_exact_config_identity(self):
        config = PortfolioRiskConfig(max_gross_exposure_usdt=12_345.0)
        snapshot = ConcurrentPortfolioSimulator(config).snapshot(NOW)
        self.assertEqual(config.canonical_sha256, snapshot.risk_config_sha256)
        self.assertEqual(64, len(config.canonical_sha256))
        self.assertNotEqual(config.canonical_sha256, PortfolioRiskConfig().canonical_sha256)

    def test_matching_config_produces_diagnostics_from_actual_limits(self):
        config = PortfolioRiskConfig(
            max_gross_exposure_usdt=7_000.0,
            max_instrument_notional_usdt=2_000.0,
            max_simultaneous_positions=3,
            max_used_margin_fraction=0.5,
            minimum_free_collateral_usdt=1_000.0,
            max_aggregate_stop_risk_usdt=250.0,
            max_leverage=3.0,
            max_entry_risk_usdt=80.0,
            max_participation_rate=0.04,
            minimum_quantity=0.0001,
            margin_warning_utilization=0.7,
            maintenance_margin_rate=0.006,
            instrument_maintenance_margin_rates=(("BTCUSDT-PERP", 0.01),),
        )
        account = make_portfolio(
            config_hash=config.canonical_sha256,
            positions=(position("p1", "BTCUSDT-PERP", notional=1_200.0),),
            pending_orders=(order("o1", "BTCUSDT-PERP", notional=300.0),),
        )
        result = assess(account, config)
        entries = {item.constraint_id: item for item in result.constraints}
        self.assertEqual(config.canonical_sha256, result.risk_config_sha256)
        self.assertEqual(RiskConfigurationStatus.MATCHED, result.risk_configuration_status)
        self.assertEqual(7_000.0, entries["max_gross_exposure_usdt"].configured_threshold)
        self.assertEqual(6_000.0, entries["max_gross_exposure_usdt"].observed_value)
        self.assertEqual(1_000.0, entries["max_gross_exposure_usdt"].headroom)
        self.assertEqual(1_500.0, entries["max_instrument_notional_usdt:BTCUSDT-PERP"].observed_value)
        self.assertEqual(1, entries["max_simultaneous_positions"].observed_value)
        self.assertEqual(0.25, entries["max_used_margin_fraction"].observed_value)
        self.assertEqual(5_000.0, entries["minimum_free_collateral_usdt"].observed_value)
        self.assertEqual(200.0, entries["max_aggregate_stop_risk_usdt"].observed_value)
        self.assertEqual(0.6, entries["max_leverage"].observed_value)
        self.assertEqual(80.0, entries["max_entry_risk_usdt"].configured_threshold)
        self.assertIsNone(entries["max_entry_risk_usdt"].observed_value)
        self.assertEqual(PolicyStatus.UNAVAILABLE, entries["max_entry_risk_usdt"].status)
        self.assertEqual(PolicyStatus.INFORMATIONAL, entries["configured_entry_leverage"].status)
        self.assertEqual(0.006, entries["maintenance_margin_rate:default"].configured_threshold)
        self.assertEqual(0.01, entries["maintenance_margin_rate:BTCUSDT-PERP"].configured_threshold)
        self.assertEqual("abstain", result.status)
        self.assertIsNone(result.selected_strategy_id)
        self.assertFalse(result.actionable)

    def test_config_without_snapshot_identity_is_never_assumed_to_match(self):
        config = PortfolioRiskConfig()
        result = assess(make_portfolio(), config)
        self.assertEqual(RiskConfigurationStatus.MISSING_SNAPSHOT_PROVENANCE,
                         result.risk_configuration_status)
        self.assertIsNone(result.risk_config_sha256)
        self.assertTrue(all(item.configured_threshold is None for item in result.constraints))
        self.assertIn("risk_configuration_unavailable:missing_snapshot_provenance", result.abstention_reasons)

    def test_snapshot_identity_without_config_object_reports_unavailable_limits(self):
        config = PortfolioRiskConfig()
        result = assess(make_portfolio(config_hash=config.canonical_sha256))
        self.assertEqual(RiskConfigurationStatus.CONFIG_OBJECT_UNAVAILABLE,
                         result.risk_configuration_status)
        self.assertTrue(all(item.configured_threshold is None for item in result.constraints))

    def test_mismatched_or_malformed_config_identity_fails_closed(self):
        actual = PortfolioRiskConfig(max_gross_exposure_usdt=15_000.0)
        different = PortfolioRiskConfig(max_gross_exposure_usdt=16_000.0)
        with self.assertRaisesRegex(ValueError, "does not match"):
            assess(make_portfolio(config_hash=actual.canonical_sha256), different)
        with self.assertRaisesRegex(ValueError, "malformed"):
            assess(make_portfolio(config_hash="x" * 64), actual)

    def test_maximum_and_minimum_threshold_boundaries(self):
        max_config = PortfolioRiskConfig(max_gross_exposure_usdt=100.0)
        for observed, expected in ((99.0, PolicyStatus.WITHIN_LIMIT),
                                   (100.0, PolicyStatus.AT_LIMIT),
                                   (101.0, PolicyStatus.EXCEEDED)):
            account = make_portfolio(config_hash=max_config.canonical_sha256, gross_exposure_usdt=observed)
            result = assess(account, max_config)
            item = next(row for row in result.constraints if row.constraint_id == "max_gross_exposure_usdt")
            self.assertEqual(expected, item.status)
            self.assertEqual(100.0 - observed, item.headroom)

        min_config = PortfolioRiskConfig(minimum_free_collateral_usdt=100.0)
        for observed, expected in ((101.0, PolicyStatus.WITHIN_LIMIT),
                                   (100.0, PolicyStatus.AT_LIMIT),
                                   (99.0, PolicyStatus.EXCEEDED)):
            account = make_portfolio(config_hash=min_config.canonical_sha256,
                                     available_collateral_usdt=observed)
            result = assess(account, min_config)
            item = next(row for row in result.constraints if row.constraint_id == "minimum_free_collateral_usdt")
            self.assertEqual(expected, item.status)
            self.assertEqual(observed - 100.0, item.headroom)

    def test_each_recorded_limit_uses_its_corresponding_snapshot_metric(self):
        config = PortfolioRiskConfig(
            max_gross_exposure_usdt=6_000.0,
            max_instrument_notional_usdt=1_500.0,
            max_simultaneous_positions=2,
            max_used_margin_fraction=0.25,
            minimum_free_collateral_usdt=5_000.0,
            max_aggregate_stop_risk_usdt=200.0,
            max_leverage=0.6,
            leverage=0.5,
            margin_warning_utilization=0.4,
        )
        account = make_portfolio(
            config_hash=config.canonical_sha256,
            positions=(position("p1", "BTCUSDT-PERP", notional=1_200.0, risk=100.0),),
            pending_orders=(order("o1", "BTCUSDT-PERP", notional=300.0),),
        )
        entries = {item.constraint_id: item for item in assess(account, config).constraints}
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["max_gross_exposure_usdt"].status)
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["max_instrument_notional_usdt:BTCUSDT-PERP"].status)
        self.assertEqual(PolicyStatus.WITHIN_LIMIT, entries["max_simultaneous_positions"].status)
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["max_used_margin_fraction"].status)
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["minimum_free_collateral_usdt"].status)
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["max_aggregate_stop_risk_usdt"].status)
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["max_leverage"].status)
        self.assertEqual(PolicyStatus.AT_LIMIT, entries["margin_warning_utilization"].status)

    def test_all_observable_constraints_cover_below_equal_and_above_boundaries(self):
        def check_max(config, make_account, constraint_id, cases):
            for value, expected in cases:
                result = assess(make_account(config, value), config)
                entry = next(item for item in result.constraints if item.constraint_id == constraint_id)
                self.assertEqual(expected, entry.status, (constraint_id, value))

        def max_cases(limit):
            return ((limit - 1, PolicyStatus.WITHIN_LIMIT),
                    (limit, PolicyStatus.AT_LIMIT),
                    (limit + 1, PolicyStatus.EXCEEDED))

        def min_cases(limit):
            return ((limit + 1, PolicyStatus.WITHIN_LIMIT),
                    (limit, PolicyStatus.AT_LIMIT),
                    (limit - 1, PolicyStatus.EXCEEDED))

        check_max(PortfolioRiskConfig(max_gross_exposure_usdt=100.0),
                  lambda cfg, value: make_portfolio(config_hash=cfg.canonical_sha256,
                                                    gross_exposure_usdt=value),
                  "max_gross_exposure_usdt", max_cases(100.0))
        check_max(PortfolioRiskConfig(max_instrument_notional_usdt=100.0),
                  lambda cfg, value: make_portfolio(
                      config_hash=cfg.canonical_sha256,
                      positions=(position("p", "BTCUSDT-PERP", notional=value),)),
                  "max_instrument_notional_usdt:BTCUSDT-PERP", max_cases(100.0))

        position_config = PortfolioRiskConfig(max_simultaneous_positions=2)
        for count, expected in ((1, PolicyStatus.WITHIN_LIMIT), (2, PolicyStatus.AT_LIMIT),
                                (3, PolicyStatus.EXCEEDED)):
            instruments = ("BTCUSDT-PERP", "ETHUSDT-PERP", "SOLUSDT-PERP")[:count]
            account = make_portfolio(
                config_hash=position_config.canonical_sha256,
                positions=tuple(position(f"p{index}", instrument, notional=1.0)
                                for index, instrument in enumerate(instruments)),
            )
            entry = next(item for item in assess(account, position_config).constraints
                         if item.constraint_id == "max_simultaneous_positions")
            self.assertEqual(expected, entry.status)

        check_max(PortfolioRiskConfig(max_used_margin_fraction=0.5),
                  lambda cfg, value: make_portfolio(config_hash=cfg.canonical_sha256,
                                                    initial_margin_utilization=value),
                  "max_used_margin_fraction", max_cases(0.5))
        minimum_config = PortfolioRiskConfig(minimum_free_collateral_usdt=100.0)
        check_max(minimum_config,
                  lambda cfg, value: make_portfolio(config_hash=cfg.canonical_sha256,
                                                    available_collateral_usdt=value),
                  "minimum_free_collateral_usdt", min_cases(100.0))
        check_max(PortfolioRiskConfig(max_aggregate_stop_risk_usdt=100.0),
                  lambda cfg, value: make_portfolio(config_hash=cfg.canonical_sha256,
                                                    aggregate_stop_risk_usdt=value),
                  "max_aggregate_stop_risk_usdt", max_cases(100.0))
        check_max(PortfolioRiskConfig(max_leverage=3.0),
                  lambda cfg, value: make_portfolio(config_hash=cfg.canonical_sha256, leverage=value),
                  "max_leverage", max_cases(3.0))
        warning_config = PortfolioRiskConfig(margin_warning_utilization=0.5)
        check_max(warning_config,
                  lambda cfg, value: make_portfolio(config_hash=cfg.canonical_sha256,
                                                    margin_utilization=value,
                                                    initial_margin_utilization=0.25),
                  "margin_warning_utilization", max_cases(0.5))

        maintenance_config = PortfolioRiskConfig()
        for equity, expected in ((99.0, PolicyStatus.EXCEEDED),
                                 (100.0, PolicyStatus.EXCEEDED),
                                 (101.0, PolicyStatus.WITHIN_LIMIT)):
            account = make_portfolio(config_hash=maintenance_config.canonical_sha256,
                                     positions=(position("p", "BTCUSDT-PERP"),),
                                     equity_usdt=equity, maintenance_margin_usdt=100.0)
            entry = next(item for item in assess(account, maintenance_config).constraints
                         if item.constraint_id == "maintenance_margin_requirement")
            self.assertEqual(expected, entry.status)

    def test_multiple_policy_conditions_and_simulator_boundary_semantics(self):
        config = PortfolioRiskConfig(
            max_gross_exposure_usdt=5_000.0,
            max_instrument_notional_usdt=1_000.0,
            max_simultaneous_positions=1,
            max_used_margin_fraction=0.2,
            minimum_free_collateral_usdt=6_000.0,
            max_aggregate_stop_risk_usdt=100.0,
            max_leverage=3.0,
            margin_warning_utilization=0.4,
        )
        account = make_portfolio(
            config_hash=config.canonical_sha256,
            positions=(position("p1", "BTCUSDT-PERP", notional=1_000.0, risk=100.0),),
            pending_orders=(order("o1", "ETHUSDT-PERP", notional=1_000.0),),
            gross_exposure_usdt=5_001.0,
            initial_margin_utilization=0.21,
            margin_utilization=0.4,
            available_collateral_usdt=5_999.0,
            aggregate_stop_risk_usdt=100.1,
            leverage=3.1,
            equity_usdt=100.0,
            maintenance_margin_usdt=100.0,
        )
        entries = {item.constraint_id: item for item in assess(account, config).constraints}
        self.assertGreaterEqual(sum(item.status is PolicyStatus.EXCEEDED for item in entries.values()), 6)
        self.assertEqual(2, entries["max_simultaneous_positions"].observed_value)
        self.assertEqual(PolicyStatus.EXCEEDED, entries["maintenance_margin_requirement"].status)
        self.assertEqual(0.0, entries["maintenance_margin_requirement"].headroom)
        self.assertEqual(1_000.0, entries["max_instrument_notional_usdt:ETHUSDT-PERP"].observed_value)
        self.assertTrue(any("Equality is a simulator maintenance breach" in note
                            for note in entries["maintenance_margin_requirement"].notes))
        self.assertEqual("abstain", assess(account, config).status)

    def test_missing_entry_and_order_context_is_explicitly_unavailable(self):
        config = PortfolioRiskConfig()
        account = make_portfolio(config_hash=config.canonical_sha256)
        entries = {item.constraint_id: item for item in assess(account, config).constraints}
        for name in ("max_entry_risk_usdt", "max_participation_rate", "minimum_quantity"):
            self.assertEqual(PolicyStatus.UNAVAILABLE, entries[name].status)
            self.assertIsNone(entries[name].observed_value)
            self.assertIsNotNone(entries[name].configured_threshold)

    def test_determinism_immutability_and_no_actionable_authority(self):
        config = PortfolioRiskConfig()
        account = make_portfolio(config_hash=config.canonical_sha256)
        first = assess(account, config)
        second = assess(account, config)
        self.assertEqual(first.assessment_id, second.assessment_id)
        self.assertEqual(first.to_dict(), second.to_dict())
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            first.status = "selected"
        self.assertEqual("abstain", first.status)
        self.assertIsNone(first.selected_strategy_id)
        self.assertFalse(first.actionable)
        serialized = first.to_dict()
        serialized["constraints"].clear()
        self.assertTrue(first.constraints)
        self.assertEqual(first.assessment_id, first.to_dict()["assessment_id"])
        self.assertNotIn("risk_budget", json.dumps(first.to_dict()).lower())

    def test_snapshot_and_i2_provenance_mismatches_are_rejected(self):
        config = PortfolioRiskConfig()
        first = make_portfolio(config_hash=config.canonical_sha256)
        other = replace(first, equity_usdt=9_999.0)
        selection = make_selection()
        i2 = PortfolioContextEngine().assess(selection, first, target_instrument_id="BTCUSDT-PERP")
        with self.assertRaisesRegex(ValueError, "does not refer"):
            RiskPolicyContextEngine().assess(i2, other, config)
        with self.assertRaisesRegex(ValueError, "timestamps differ"):
            RiskPolicyContextEngine().assess(i2, replace(first, timestamp=NOW + timedelta(seconds=1)), config)

    def test_i2_subclass_cannot_spoof_provenance_with_overridden_to_dict(self):
        config = PortfolioRiskConfig()
        account = make_portfolio(config_hash=config.canonical_sha256)
        original = PortfolioContextEngine().assess(make_selection(), account,
                                                   target_instrument_id="BTCUSDT-PERP")

        class SpoofedI2(PortfolioContextAssessment):
            __slots__ = ()

            def to_dict(self):
                return original.to_dict()

        spoof = SpoofedI2(**{name: getattr(original, name) for name in original.__dataclass_fields__})
        with self.assertRaisesRegex(TypeError, "canonical immutable I2"):
            RiskPolicyContextEngine().assess(spoof, account, config)

    def test_i2_rejects_strategy_selection_subclass_spoofing_to_dict(self):
        selection = make_selection()

        class SpoofedSelection(StrategySelectionAssessment):
            __slots__ = ()

            def to_dict(self):
                return selection.to_dict()

        spoof = SpoofedSelection(**{name: getattr(selection, name) for name in selection.__dataclass_fields__})
        account = make_portfolio()
        with self.assertRaisesRegex(TypeError, "immutable I1 StrategySelectionAssessment"):
            PortfolioContextEngine().assess(spoof, account, target_instrument_id="BTCUSDT-PERP")

    def test_published_schema_matches_runtime_contract(self):
        config = PortfolioRiskConfig()
        result = assess(make_portfolio(config_hash=config.canonical_sha256), config)
        schema_path = Path(__file__).resolve().parents[1] / "schemas" / \
            "athena_risk_policy_context_assessment.v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        validator.validate(result.to_dict())
        valid = result.to_dict()
        for invalid in (
            {**valid, "risk_configuration_status": "promoted"},
            {**valid, "risk_config_sha256": "z" * 64},
            {key: value for key, value in valid.items() if key != "source_i2_assessment_id"},
            {**valid, "generated_at": "2026-12-27T12:00:00+01:00"},
            {**valid, "constraints": [{**valid["constraints"][0], "observed_value": float("inf")}]},
        ):
            with self.assertRaises(Exception):
                validator.validate(invalid)
        self.assertIsNone(valid["selected_strategy_id"])
        self.assertFalse(valid["actionable"])

    def test_i3_module_has_no_execution_or_portfolio_decision_dependencies(self):
        path = Path(__file__).resolve().parents[1] / "crypto_bot" / "intelligence" / "risk_policy_context.py"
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
        for name in ("PortfolioDecision", "DecisionProducer", "PortfolioSimulator", "PortfolioLedger"):
            self.assertNotIn(name, source)


if __name__ == "__main__":
    unittest.main()
