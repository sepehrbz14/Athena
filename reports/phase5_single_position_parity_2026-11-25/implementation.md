# Phase 5 — Single-Position Compatibility Bridge

**Base:** Phase 4 ingestion branch after `b4ad3324432cabf59007535597fd0ab0a6c7e4d5`  
**Scope:** synthetic-only implementation and verification. No historical portfolio evaluation or holdout access.

## Implementation

`crypto_bot.single_position_portfolio.run_single_position_portfolio()` accepts canonical candles and immutable, admitted `FrozenSignalEvent` records. It never invokes `StrategyEnsemble`. It creates a fresh `PortfolioLedger` per call and delegates fill prices, participation, fees, slippage, funding, and stop/target resolution to the shared `BarExecutionModel`. The bridge preserves the existing single-position sizing convention (closed realized equity), next-open timing, gap and partial-fill handling, funding-before-intrabar-exit order, and optional end-of-data close.

The result includes the legacy-compatible `BacktestResult`, an independent cash journal, ledger reconciliation, and selected-signal disposition records. Input signals and candles are not mutated. A selected event must match a source candle and its immediate next execution candle. The Phase 4 frozen portfolio ledger is neither passed in nor reused.

## Synthetic verification

- `tests.test_single_position_portfolio` checks all admissible synthetic legacy execution cases for trade rows, fill prices, fees, slippage effects, funding, partial fills, stops/targets, equity, drawdown, and fresh-ledger determinism.
- The stale-liquidity fixture whose selected event has no immediate next candle is rejected at this frozen input boundary; it is not replayed through the new bridge.
- Focused ingestion plus bridge tests: 16 passing.
- Full regression suite: 118 passing.

## Remaining gate

The authoritative frozen selected-signal stream has **not** been run through either portfolio implementation for parity. This directive prohibits historical portfolio evaluation. That final Phase 5 parity run remains pending separate authorization. No prospective holdout was accessed.
