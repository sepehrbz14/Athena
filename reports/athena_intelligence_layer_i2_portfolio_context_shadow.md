# Athena I2 — Portfolio Context & Risk Intelligence (Shadow)

## Purpose and authority boundary

I2 consumes an immutable I1 `StrategySelectionAssessment` and the existing immutable `PortfolioSnapshot`. It produces deterministic account-context diagnostics and per-candidate exposure observations. It never selects a strategy: the output contract fixes `status="abstain"`, `selected_strategy_id=null`, and `actionable=false`. It contains no risk-budget, trade-size, allocation, or intent field.

The Portfolio Simulator remains the authority for accounting, safety limits, order admission, and execution. I2 reads the snapshot's reported safety and liquidation state verbatim and never overrides it. Current I1 outputs abstain and carry only research-only I0 evidence; I2 repeats that qualification limitation.

## Snapshot fields used

Account diagnostics copy only recorded values: equity, drawdown fraction, gross exposure, aggregate stop risk, available collateral, used/reserved margin, reserved collateral, maintenance margin, margin utilization, safety state, liquidation flag, and counts. Position and pending-order observations group the snapshot records by instrument and strategy; they sum stored notional, stop-risk, and reserved-collateral values and count stored direction labels. I2 does not recalculate position accounting, margin, liquidation thresholds, stop risk, or PortfolioRiskConfig limits.

For each I1 hypothetical strategy, I2 reports existing target-instrument position/order counts and corresponding observed notional, stop risk, and reserved collateral, plus whether that same strategy already has positions or pending orders. These are descriptive overlaps, not suitability decisions.

`PortfolioSnapshot` has no account identifier, venue, or market-manifest identity. I2 does not invent one. It hashes the complete serialized snapshot as its portfolio provenance identity. Temporal consistency is strict: the I1 generated timestamp must exactly match the portfolio snapshot timestamp, and the explicit target instrument must match I1's instrument identity.

## Validation and fail-closed behavior

I2 verifies the canonical I1 assessment digest and abstention invariants, target instrument identity, exact timestamps, UTC requirements, immutable tuple contents, safety-state enum, and finite numeric snapshot fields. Invalid provenance or incompatible inputs are rejected. Research-only I1 evidence does not become independently validated. Missing or context-incomplete I1 hypotheses remain explicitly noted; conflicting I1 context is not resolved by I2.

The versioned contract is `schemas/athena_portfolio_context_assessment.v1.schema.json`. Its deterministic assessment ID hashes canonical output content, including I1 selection identity, complete portfolio snapshot hash, timestamp, diagnostics, exposure groups, and abstention reasons.

## Limits

- Account identity cannot be asserted because the existing snapshot has no account ID.
- PortfolioRiskConfig thresholds are not present in the input snapshot. I2 neither receives nor reproduces them.
- Exposure summaries include only fields recorded in `PositionSnapshot` and `PendingOrderSnapshot`.
- No market data, model output, strategy signal method, PortfolioSimulator method, decision producer, ledger, allocator, order manager, exchange, or paper/live runtime is called.
- No training, profitability evaluation, reserved-data access, or holdout access was performed.

## Reproduction

```powershell
python -m unittest tests.test_intelligence_portfolio_context -v
python -m unittest discover -s tests -v
```
