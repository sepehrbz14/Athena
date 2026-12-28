# Athena I3 — Portfolio Risk Policy Context (Shadow)

## Purpose and authority

I3 extends I2's read-only account diagnostics with comparisons against the exact `PortfolioRiskConfig` used by the Portfolio Simulator when it generated a `PortfolioSnapshot`. I3 is deterministic and shadow-only. It always emits `status="abstain"`, `selected_strategy_id=null`, and `actionable=false`; it has no allocation, position-sizing, risk-budget, order, ledger, or execution interface.

The Portfolio Simulator remains the sole authority for accounting, admission, margin, liquidation, order handling, and execution. I3 reports observed snapshot values beside configured limits and does not reimplement or override those simulator decisions.

## Snapshot-to-configuration provenance

`PortfolioRiskConfig` is a frozen dataclass. Its `canonical_sha256` property hashes canonical JSON containing the version tag `athena.portfolio_risk_config.v1` and every configuration field. `ConcurrentPortfolioSimulator.snapshot()` stores that digest in the additive `PortfolioSnapshot.risk_config_sha256` field at snapshot creation, using the same `self.config` instance that drives simulation.

I3 accepts an optional `PortfolioRiskConfig` only when its canonical digest exactly matches the snapshot-captured digest. A missing snapshot digest or missing config object produces explicit unavailable diagnostics. A malformed digest or mismatched config is rejected. I3 never assumes that a separately supplied config belongs to a snapshot and never supplies defaults. The SHA-256 value is an integrity identifier for content; it is not a signature and does not establish who produced the config or snapshot.

## Diagnostic semantics

| Diagnostic | Recorded observation | Configured reference | Boundary behavior |
| --- | --- | --- | --- |
| Maximum gross exposure | Snapshot gross exposure, which includes pending orders under simulator accounting | `max_gross_exposure_usdt` | Below is within, equality is at limit, above is exceeded |
| Maximum instrument notional | Position notional plus remaining pending-order quantity at reference price per instrument | `max_instrument_notional_usdt` | Below / equal / above map to within / at / exceeded |
| Maximum simultaneous positions | Unique instruments occupied by positions or pending orders | `max_simultaneous_positions` | Below / equal / above map to within / at / exceeded |
| Maximum used-margin fraction | Snapshot initial-margin utilization, including reserved margin | `max_used_margin_fraction` | Equality is at limit; simulator's breach test is strictly greater-than |
| Minimum free collateral | Snapshot available collateral | `minimum_free_collateral_usdt` | Above / equal / below map to within / at / exceeded |
| Maximum aggregate stop risk | Snapshot aggregate stop risk (the simulator's recorded aggregate) | `max_aggregate_stop_risk_usdt` | Below / equal / above map to within / at / exceeded |
| Maximum leverage | Snapshot gross leverage | `max_leverage` | Below / equal / above map to within / at / exceeded |
| Entry risk | No proposed entry exists | `max_entry_risk_usdt` | Threshold is shown; observation is unavailable |
| Participation rate | No proposed order and market-bar volume exist | `max_participation_rate` | Threshold is shown; observation is unavailable |
| Minimum quantity | I3 creates no quantity or order proposal | `minimum_quantity` | Minimum is shown; observation is unavailable |
| Margin warning | Maximum of snapshot maintenance and initial-margin utilization | `margin_warning_utilization` | Equality is at limit; the simulator warning activates at greater-than-or-equal |
| Maintenance requirement | Snapshot equity compared with snapshot maintenance requirement | Derived by simulator from configured maintenance rates | With positions, equality is a simulator maintenance breach and is marked exceeded; without positions it is informational |
| Maintenance-margin rates | Default rate and effective configured rate for target/occupied instruments | Config default and per-instrument overrides | Informational configuration references; I3 does not recalculate liquidation requirements |
| Configured entry leverage | No proposed entry exists | `leverage` | Informational configuration reference |

Headroom is `threshold - observed` for maximum limits and `observed - threshold` for minimum limits. Where no observation or threshold can be verified, headroom is null and status is unavailable. Simulator operational parameters such as fees, slippage, funding, and candle duration are not risk limits and are not represented as policy comparisons.

## I2 provenance hardening

`PortfolioContextEngine` now accepts only the exact I1 `StrategySelectionAssessment` class. A subclass cannot override `to_dict()` to spoof I1 provenance and pass I2 digest validation. I3 likewise requires the exact immutable I2 assessment class and rechecks its content identity, abstention invariants, timestamp, and complete snapshot digest before producing diagnostics.

## Contract and reproducibility

The output contract is `athena.risk_policy_context_assessment.v1`, published at `schemas/athena_risk_policy_context_assessment.v1.schema.json`. Assessments are frozen records with tuple-backed constraint, limitation, and abstention collections. Their deterministic `assessment_id` hashes the complete canonical serialized output, including I1/I2 and portfolio/config provenance.

Focused synthetic coverage checks snapshot capture, config match/mismatch/missing provenance, all observable limit boundaries, unavailable proposal-only limits, maintenance-warning equality semantics, multiple simultaneous violations, schema behavior, deterministic identity, immutable output, I2 subclass spoof rejection, and absence of execution dependencies. No market data or actual portfolio run is needed for these tests.

```powershell
python -m unittest tests.test_intelligence_risk_policy_context tests.test_intelligence_portfolio_context -v
python -m unittest discover -s tests -v
```

## Limits and status

- Existing I1 is abstaining and its evidence remains research-only. I3 does not qualify or promote it.
- I3 provides diagnostics only. A status such as `within_limit` does not mean a trade or portfolio action is approved.
- `PortfolioSnapshot` has no account identifier; I3 uses the complete snapshot SHA-256 identity and timestamp.
- A content hash detects mismatched content when the expected digest is trusted, but it does not authenticate a producer. Stronger producer authentication requires a separately governed signed provenance mechanism.
- Missing config provenance in manually constructed or legacy snapshots intentionally prevents policy-threshold evaluation.
- No model training, profitability evaluation, historical strategy evaluation, reserved-data access, portfolio mutation, paper trading, live trading, or exchange connection was performed.

## Verification state

Local verification on Python 3.13: the focused I3/I2 test command passed 26 tests, and standard discovery (`python -m unittest discover -s tests -v`) passed all 336 tests. Hosted run [188](https://github.com/sepehrbz14/Athena/actions/runs/52210235512), for source commit `d615198c176a344111e5c242291abb6af610a2f7`, passed all 336 regression tests on Ubuntu 24.04, Ubuntu latest, and Windows; the dedicated synthetic Linux custody acceptance also passed. The final report-only commit receives its own hosted matrix run, recorded in the delivery summary.
