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

Within each instrument, candles must be unique, UTC-normalizable, and aligned
to the configured interval. The default `strict-continuity.v1` policy rejects
any gap. The explicit `flat-account-continuation.v1` policy is a proposed
alternative and is not authorized for historical use. It never invents
candles or marks. It checks the account immediately before the first observed
post-gap open and continues only if positions, open ledger positions, pending
orders, and reservations are all absent. It emits a `MARKET_DATA_GAP` event
with the observed endpoints and number of missing intervals, then continues
through the same simulator and ledger. If account state is not flat, the run
fails before report publication. No funding, stop, target, liquidation, or
fill is inferred inside the gap.

Each signal must have a source candle at
`available_at - interval`, reference that candle's close within the frozen
ingestion tolerance. Its exact next open is the earliest execution opportunity.
Under the gap-aware policy, if that exact open is inside the recorded missing
interval, the decision remains in the replay evidence and is recorded as
`NO_EXECUTION_CANDLE`; it is never delayed to the next observed open. A signal
whose source candle is absent still fails admission. Post-gap signals whose
source and next-open candles are both observed continue through the existing
causal feature and execution rules. `valid_prior_volume` remains authoritative:
it rejects stale/noncontiguous prior volume; this replay layer does not
override it or synthesize a volume value. Frozen signal fields such as
`gap_id` and feature-readiness evidence are not regenerated or used to alter
the selected signal stream.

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

## Gap-aware policy proposal and outstanding gates

The opt-in API and CLI policy identifier is
`flat-account-continuation.v1`. Reports identify it as
`PROPOSED_NOT_AUTHORIZED_FOR_HISTORICAL_USE`; strict continuity remains the
default. This changes Phase 9's admissible input domain and therefore requires
separate protocol-owner authorization before the frozen historical run. It
does not amend M0–M4, their estimands, or their frozen evidence.

The committed signal file was located at
`reports/independent_signal_research_gap_parity_2026-11-05/signals.csv`, SHA-256
`0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7`. The
candle file `tests/tests/combined.csv` hashes to
`5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d`. Repository
history and available refs contain the manifest schema, but not the original
authoritative input manifest. It must not be reconstructed from
`run_metadata.json`; this prevents historical input admission until the
authoritative manifest is recovered.

The frozen candle sequence has one discontinuity from
`2025-08-13T23:45:00Z` to `2025-08-15T00:00:00Z`, with 96 missing 15-minute
intervals. The recorded capture has 7,897 `gap_id=1` rows (4,315 selected).
The signal CSV does not contain a `stale_volume_after_gap` field; stale volume
is assessed at execution by the unchanged canonical `valid_prior_volume`
function. The capture's `feature_readiness` and gap metadata are retained as
historical evidence and are not recomputed. No Phase 4/5 artifact was edited.

Historical evaluation remains blocked independently by the missing original
manifest and the unchecked M3 Linux isolation acceptance items: an
independently verified restricted Linux VM/image, transfer boundary, resource
controls, and adversarial isolation suite. The current workstation is Windows;
WSL reports access denied, and this does not establish the required isolation.
No evaluation was run and no prospective holdout was accessed.
