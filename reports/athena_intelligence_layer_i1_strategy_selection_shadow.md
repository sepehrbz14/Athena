# Athena I1 — Strategy Selection Shadow Foundation

## Status

I1 implements a deterministic, model-neutral suitability-hypothesis engine over immutable I0 `IntelligenceSnapshot` values. It **always abstains**: `status` is `abstain`, `selected_strategy_id` is `null`, and every hypothesis has `actionable=false`. This is a contract and integration foundation, not evidence that any strategy is effective.

The engine never calls a strategy's signal function. It uses only identity and allowed-regime metadata from the existing built-in strategy catalog, together with explicit I1 evidence requirements. It has no import or reference to portfolio decisions, allocation, risk budgets, orders, the ledger, exchange APIs, or paper/live execution.

## Existing strategy inventory and I1 evidence requirements

The adapter reads the existing `StrategyEnsemble` built-ins and preserves their identifiers and allowed regimes. It does not add candidates.

| Existing strategy ID | Existing allowed-regime metadata | I1 context requirements |
| --- | --- | --- |
| `trend_following` | bull and bear trend | regime and trend assessments |
| `breakout` | bull trend, bear trend, high volatility | regime, volatility, and multi-signal assessments |
| `momentum` | bull and bear trend | regime, momentum, and trend assessments |
| `mean_reversion` | range and low volatility | regime, trend, and volatility assessments |

Every candidate requires assessments no older than one hour and requires `independently_validated` evidence. That floor is intentionally not configurable downward. All current I0 records are `research_only`, so the qualification gate is unmet for all candidates. Candidate-specific limitations also state which entry trigger and execution details are outside the snapshot contract. Regime compatibility is contextual metadata only; it is not an assertion that a strategy signal or setup is present.

## Decision flow

1. Accept an I0 snapshot only when its v1 schema, shadow flag, deterministic snapshot identity, UTC timestamps, shared dataset/instrument/venue/manifest, and canonical component identity are consistent.
2. Resolve each candidate's required assessment IDs from the fixed metadata adapter. Missing, rejected, unavailable, stale, future-dated, mismatched, or noncanonical evidence is recorded explicitly.
3. Extract only declared descriptive regime/trend/momentum fields. Opposing nonzero directional descriptors create a conflict. Unrecognized or disallowed regime context does not generate a hypothesis.
4. Emit a research-only hypothesis when the required assessments are present, fresh, canonical, directionally consistent, and regime-compatible. The hypothesis preserves assessment hashes, model/configuration hashes, versions, qualifications, timestamps, context rationale, and limitations.
5. Emit the aggregate abstention regardless of the hypothesis count. Current evidence cannot satisfy I1's independent-validation floor, and this I1 contract has no promotion or selection path.

Hypotheses do not rank strategies, choose a winner, produce a probability of success, call strategy code, or reach a portfolio allocator. Evidence references are SHA-256 digests of the serialized I0 assessments. The selection identity hashes canonical JSON containing the source snapshot ID and full result content. Repeated inputs therefore produce identical outputs and identities.

## Contracts and validation

The runtime contract is implemented in `crypto_bot/intelligence/strategy_selection.py` and published as `schemas/athena_strategy_suitability.v1.schema.json`. The output schema fixes `status` to `abstain`, `selected_strategy_id` to null, and `actionable` to false. Timestamps must be UTC. Candidate and evidence collections are tuples in frozen dataclasses and serialize as JSON arrays.

Synthetic tests cover existing-catalog correspondence, valid non-actionable hypotheses, missing and unavailable evidence, staleness, conflicting direction, incompatible regime, qualification and artifact-provenance mismatches, snapshot-ID forgery, deterministic identity, attempted actionable construction, schema validation, and absence of portfolio/execution imports.

## Limitations

- Existing intelligence capabilities remain research-only; I1 cannot claim validated strategy suitability.
- Some current strategy conditions depend on candle-level breakout, range, volume, ATR, and execution information not represented by I0 snapshots. Those conditions are explicitly listed as limitations and are not inferred.
- The strategy catalog adapter is intentionally tied to the current four built-ins. A catalog change fails closed pending an explicit adapter update.
- Directional consistency checks recognize only explicit known fields; they do not infer direction from arbitrary scores or probabilities.
- The result is a hypothetical context description. No strategy-selection or portfolio-profitability evaluation was performed.
- No reserved Track A data, holdout data, model training, historical scoring, portfolio simulator, or execution interface was accessed or changed.

## Reproduction

Run the focused synthetic tests with:

```powershell
python -m unittest tests.test_intelligence_strategy_selection -v
```

Run the project's complete suite with:

```powershell
python -m unittest discover -s tests -v
```
