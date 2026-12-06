# Phase 9 — Shared-Account Paper Replay

## Architecture and lifecycle

`crypto_bot.portfolio_paper_replay` provides an offline batch API and the
`athena-paper-replay` command. The frozen-file entry point calls the existing
read-only `ingest_frozen_signals` boundary. It consumes only ensemble-selected
signals and the exact signal, metadata, candle, and input-manifest hashes that
were verified there. It adapts them to `PortfolioDecision` and `MarketBar`,
then runs one `ConcurrentPortfolioSimulator` instance. Fill economics remain
in `BarExecutionModel`; cash, positions, margin, funding, liquidation, and
reconciliation remain in `PortfolioLedger` and the Phase 6/7 simulator.

No strategy or signal is regenerated. No `forward_outcomes` value is read.
The older `PaperOnlyRunner` is left intact; shared-account events are not
routed through that separate single-position execution path.

## Chronology and causal rules

Within each instrument, candles must be unique, UTC-normalizable, aligned to
the configured interval, and exactly contiguous. The runner rejects any gap;
it never invents candles or marks. Each signal must have a source candle at
`available_at - interval`, reference that candle's close within the frozen
ingestion tolerance, and have an observed candle exactly at `available_at`.
That exact next open is the earliest execution opportunity. Missing or later
opens fail admission rather than silently delaying an entry.

The report timeline orders same-time records as completed candle close, signal
availability, next candle open, then simulator lifecycle events in the
simulator's deterministic sequence. The simulator preserves its existing
within-bar order: opening gap exits and safety checks, existing pending orders,
the simultaneous decision batch and deterministic allocation, intrabar exits,
funding, then close marks and safety checks. Candle lifecycle records retain
the repository's candle-open timestamp labels; the report does not infer exact
intrabar timestamps from OHLC extrema.

## Reports, recovery, and failure semantics

The runner reuses the Phase 8 artifact builder and immutable publisher. It adds
`replay_event_history.jsonl` and a replay manifest section containing verified
input hashes, normalized configuration identity, replay digest, ordering rules,
interval, gap policy, source revision, and ingestion manifest. The shared
report includes summary, trades, fills, orders, position/account histories,
cash journal, events, rejections, and per-instrument artifacts.

This is a full-span batch run that starts one fresh ledger. It cannot append to
or resume an existing account. A halted/insolvent result remains in that run's
report; rerunning the complete same stream recomputes from its start and does
not carry forward or silently reset prior state. Invalid bytes, duplicate
records, gaps, timing mismatches, missing source/execution candles, simulator
failures, or reconciliation failures stop before report publication. A crash
during writing can leave only a hidden run-specific staging directory; it is
never promoted automatically and must be inspected before removal or retry.
Existing output paths are never overwritten.

## Verification and boundaries

Synthetic tests cover two instruments, tied simultaneous signals, deterministic
reruns, signal availability and next-open timing, exact input hashes and
read-only source bytes, partial fills, fees, funding, rejection, margin breach,
forced liquidation, insolvency/permanent halt, gaps, duplicates, malformed
references, missing execution candles, and report collision. Existing Phase 8
CLI/report tests and the complete regression suite are run at acceptance.

No historical selected-signal evaluation, prospective holdout access, frozen
artifact modification, exchange connection, live order submission, signal
regeneration, profitability analysis, or AI/Evolution integration is performed
by implementation or tests.
