# Phase 8 — Reporting and CLI

## Architecture

`crypto_bot.portfolio_cli` provides a separate command surface for the shared
account `ConcurrentPortfolioSimulator`. It accepts one explicit, versioned JSON
input; rejects duplicate keys, unknown fields, non-finite numbers, malformed
timestamps, and invalid decision provenance; then delegates execution and
accounting to the Phase 6/7 simulator and ledger. It does not discover or load
market/signal datasets and rejects forward-outcome fields by the closed schema.

Reports are assembled from the simulator's canonical result, ledger journal,
events, trades, and immutable snapshots. The manifest binds raw input bytes,
canonical configuration, source revision/dirty state, simulator digest, UTC
date coverage, row counts, methodology, and hashes for every report artifact.
Artifacts are staged in a sibling directory and published by rename only when
complete. Existing output directories are never overwritten; failed staging
directories are retained for inspection.

## Output files

- `summary.json`: account safety/margin state, reconciliation, drawdown, costs,
  exit/rejection counts, and portfolio trade metrics.
- `trade_history.csv`: normalized closed trades with cost decomposition and
  instrument identity.
- `orders.csv`, `fills.csv`: lifecycle events and fill-level execution rows.
- `position_history.csv`, `account_history.csv`: snapshot-level positions,
  risk contributions, collateral, equity, exposure, and margin.
- `cash_ledger.csv`, `event_history.jsonl`, `rejections.csv`: canonical
  accounting and diagnostic records.
- `instrument_metrics.json`: per-instrument closed-trade metrics.
- `manifest.json`: provenance and SHA-256 commitments for the other files.

Undefined profit factor (no losing trades) is serialized as JSON `null`; the
existing `trade_metrics` helper and its callers remain unchanged. Reports
describe only the explicitly supplied run and make no profitability claim.

## Verification

Synthetic end-to-end tests exercise CLI invocation, deterministic repeated
publication, report hash verification, ledger reconciliation, output collision,
duplicate JSON keys, unknown fields, and rejection of future-outcome fields.
Phase 4/5/6/7 behavior and frozen artifacts remain untouched.
