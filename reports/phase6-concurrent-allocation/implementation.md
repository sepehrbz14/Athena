# Phase 6 — Concurrent Portfolio Allocation

Status: implementation in progress; synthetic verification only.

## Architecture and contracts

`crypto_bot/portfolio_simulator.py` coordinates one shared `PortfolioLedger` and delegates fill price, fee, slippage, liquidity, stop/target, gap, and funding calculations to the existing `BarExecutionModel`. It does not read files. The caller supplies `MarketBar` and `PortfolioDecision` records; the frozen ingestion adapter `decision_from_frozen_signal` converts an already-admitted event without reopening its source.

Every decision carries strategy, instrument, side, confidence, requested stop-risk budget, signal ID, availability time, reference price, stop/target, and artifact provenance. Confidence only determines deterministic batch priority; it never overrides sizing or risk limits. `DecisionProducer` receives an immutable `PortfolioSnapshot` and only bars that have closed. The snapshot contains frozen position/order records and tuples, not mutable ledger objects.

A simulator instance owns one account and is single-use. Candidate decisions sharing the same availability timestamp are assessed against the same pre-allocation snapshot, then considered in this stable order: descending confidence, instrument ID, strategy ID, and typed signal ID. Account resources are recalculated after each accepted reservation. Each instrument can have one position or pending order; pyramiding and implicit netting are disallowed.

## Event sequence and accounting

For each UTC candle-open timestamp, the engine processes: (1) existing gap exits, (2) eligible pending orders, (3) the new decision allocation batches, (4) intrabar stop/target exits, (5) funding and close marks, (6) ledger reconciliation and portfolio halt checks. A close-time producer sees only the completed candle; its decisions become available at the next candle open. Missing bars are not synthesized. Liquidity uses only the prior contiguous candle's volume through the canonical execution helper.

The shared ledger owns cash, margin, reservations, fees, funding, realized P&L, and journal entries. The simulator reconciles pending reservations to the ledger after mutations. Candidate sizing considers current positions and pending commitments against position count, instrument notional, gross exposure, leverage, used-margin fraction (including reserved margin), free collateral, aggregate stop risk, per-entry risk, and prior-volume participation. Rejection reasons are structured and retained.

Phase 1's frozen funding convention charges the full elapsed candle amount through its close, including a position that exits within that candle. Phase 6 records a gap or OHLC exit at its canonical execution price first, then posts that same already-determined full-candle funding amount to the completed position with an additive ledger operation. This changes event/journal ordering to satisfy the Phase 6 event sequence; it does not change the funding amount or historical Phase 1/5 evaluator behavior.

## Current limitations and safeguards

This milestone does not add forced liquidation (Phase 7), external venues, paper integration, or live execution. A margin/equity breach is retained in account state and halts new allocations; it is not repaired with a new liquidation policy. Only synthetic tests are authorized here. No historical selected-signal portfolio evaluation or prospective holdout access has occurred.

## Verification record

Focused synthetic tests and the complete Python 3.13 regression workflow are tracked in the Phase 6 implementation log. CI on Ubuntu and Windows is required before milestone acceptance.
