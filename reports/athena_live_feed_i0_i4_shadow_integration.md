# Athena Live Feed to I0–I4 Shadow Integration

## Scope and status

This integration consumes only completed Binance USD-M `BTCUSDT` 15-minute candles. It preserves the accepted feed parser, clock checks, deduplication, append-only capture, and the existing I0–I4 contracts. Every accepted candle gets one hash-bound shadow outcome, including explicit unavailable or failed states. Outputs remain non-actionable: `selected_strategy_id` is null, `actionable` is false, and the five I0 capabilities remain `research_only`.

The repository has no live, read-only `PortfolioSnapshot` source. The integration therefore does not invent an account, instantiate a default portfolio as if it were real, or infer zero exposure. Live and replay outcomes run I0 and I1 and mark I2–I4 unavailable with `portfolio_snapshot_unavailable`. The complete I0–I4 call path is exercised only with synthetic snapshots in tests. Operational I0–I4 completion remains blocked until a genuine provider supplies a canonical snapshot whose timestamp equals the feed assessment time, plus a risk configuration whose hash matches snapshot provenance.

## Data path

```text
Binance public completed kline
  → existing Feed.process_message / clock and OHLCV validation
  → feed append-only capture record and idempotency key
  → immutable Candle history (completed candles only)
  → point-in-time InferenceContext / I0 research-only adapters
  → I1 abstaining suitability assessment
  → I2–I4 only when a real canonical PortfolioSnapshot is available
  → append-only outcome journal with the input capture-record hash
```

The I0 adapter factory registers only the five canonical reusable inference entry points: regime, volatility, trend, momentum, and M/V/S feature extraction. It uses the existing capability registry, canonical artifact hashes, explicit deterministic configuration hashes, and research-only qualification. It does not load research CSVs, backfill history, or use uncompleted stream frames. Current history starts at the prospective feed start; insufficient lookbacks remain unavailable instead of being filled.

The integration manifest fixes the venue, perpetual instrument identity, interval, stream, source type, integration commit, and portfolio-context policy. Each outcome binds the manifest SHA-256, input candle idempotency key, feed capture record hash, candle times, source/availability times, feed health and clock state, per-stage status, I0/I1 output identities, and (only when possible) the unified pipeline assessment. Processing-duration measurements are journal metadata and do not alter deterministic assessment IDs.

## Provenance and time

For a live accepted candle, the bridge uses the feed's exchange clock offset to express the latest exchange event timestamp in the local UTC reference, and records the local receipt as both input availability and assessment time. It rejects a source timestamp later than local availability. It carries the feed's state, synchronization state, offset, uncertainty, event-to-receipt delay, reference age, and integrity counters into the outcome. Feed quality other than healthy/accepted-by-feed, a missing or out-of-bounds clock reference, or source/availability inconsistency blocks I0 inference and is recorded as unavailable.

Replay first performs read-only SHA-256 chain and checkpoint validation of the accepted capture, verifies the observation summary against its capture hash/count/terminal hash, checks the captured instrument and interval, and rechecks canonical candle identity and ordering. It uses only the accepted capture's completed candle records and its recorded clock samples. It never reads the reserved extension or another historical dataset.

## Failure, retry and idempotency behavior

- Feed-rejected, incomplete, duplicate, out-of-order, or malformed frames never reach the intelligence bridge. Their feed integrity records remain in the feed capture.
- Each accepted candle is keyed by the feed's venue/symbol/interval/open-time idempotency key and bound to its feed record hash. A repeat with the same key and same source/output is not appended again; a changed source or output for the same key fails closed.
- The outcome journal is a separate append-only hash chain. A bridge or journal exception marks integration persistence failed and requests feed shutdown. The feed capture records the failure when storage still permits it; the final summary reports any accepted candle without a corresponding outcome.
- Component failures are preserved by I0 as unavailable assessments; I1 remains abstaining. Provider, provenance, or pipeline exceptions become an explicit failed outcome; no fallback model or portfolio snapshot is substituted.
- Reconnects remain handled by the accepted feed. The live runner records connection intervals, clock synchronization attempts, health, capture hashes, per-candle processing latency, stage counts, and outcome IDs.

## Reproduction

Run the deterministic replay of the previously accepted public live capture into a new directory outside the checkout:

```powershell
python tools/run_feed_i0_i4_shadow.py replay `
  --source-capture-root reports/athena_feed_live_connectivity_acceptance/evidence/accepted_monitoring_a9b6b08 `
  --source-summary reports/athena_feed_live_connectivity_acceptance/evidence/accepted_monitoring_a9b6b08/observation_summary.json `
  --output-root "$env:TEMP\athena-i0-i4-replay-<unique-run-id>"
```

Run the requested prospective observation in a separate empty directory outside the checkout:

```powershell
python tools/run_feed_i0_i4_shadow.py live `
  --duration-seconds 86400 `
  --output-root "$env:TEMP\athena-i0-i4-live-<unique-run-id>"
```

The live mode refuses a shorter requested duration and refuses a nonempty output root. It uses only the public stream and no private endpoints or credentials. The default runtime has no portfolio provider, so its report must show I2–I4 unavailable. A completed 24-hour feed capture alone must not be described as 24-hour full I0–I4 execution.

## Verification and operational evidence

The versioned outcome and manifest schemas are `schemas/athena_live_feed_i0_i4_shadow_outcome.v1.schema.json` and `schemas/athena_live_feed_i0_i4_shadow_manifest.v1.schema.json`. Schema tests resolve the local component schemas through an in-process registry; no schema network retrieval is needed.

Synthetic tests cover actual accepted-capture replay, deterministic IDs across separate replays, hash/checkpoint verification, duplicate one-shot journal writes, missing portfolio context, stale/degraded feed and clock rejection, malformed/uncompleted/mismatched/out-of-order inputs, component failure and recovery, full synthetic I0–I4 composition, schema validation, immutable shadow outputs, and the 24-hour minimum. The synthetic portfolio provider exists only inside tests.

The accepted source capture is previous operational public-market data, not independent market evidence or an evaluation dataset. The 24-hour observation report and manifests will be recorded separately after a real run. This report does not claim predictive value or profitability.

## Remaining limitations

1. No genuine timestamp-matched read-only portfolio snapshot provider is available, so operational outcomes cannot reach I2–I4.
2. Live-only warm-up cannot provide the 30-day histories required by some existing estimators; those components remain unavailable until enough causally captured candles exist. No historical data is merged to accelerate warm-up.
3. No live 24-hour result is claimed until its capture and outcome chains, summary, clock samples, and every-candle coverage are verified.
4. The existing capture chain is application-level tamper evidence. It does not establish WORM retention or independent backup custody.
5. All models remain research-only. Shadow outcomes are not strategy selection, allocation, paper trading, or execution.
