# Athena — BTC Intelligence Independent Evidence and Construct Gate

**Status:** protocol and eligibility gate; no model was trained, tuned, or scored.
**Evidence base:** accepted synthesis commit `cc8dd8726ba84472bb492db02d0d03416d630a26`.
**Decision:** Track A remains blocked under its frozen volatility protocol. Track B has no eligible independent period identified in the audited repository record. No previous result is upgraded to independent evidence.

## Executive decision

Athena has reproducible causal measurements, but the five completed studies do not establish predictive capability for strategy selection. This gate separates two data tracks that must not be conflated:

- **Track A, frozen volatility validation:** retain the September 2026–August 2027 reserved interval and its candidate, target, split, minimum-sample, and inference rules unchanged. The accepted maintenance report records three complete months (September–November 2026) as of 2026-12-22. The 12-month gate is therefore still blocked. The extension was not opened or scored in this work.
- **Track B, future general intelligence evidence:** no distinct eligible period is identified in the committed evidence inventory. The previous five studies all used the pinned 2020–2026 development tape; their validation windows have already been examined. The September 2026 onward extension is reserved for Track A and cannot serve Track B. Track B has no scores and is not ready to run.

These are separate tracks. Track A completion would not automatically establish independent evidence for trend, regime, momentum, or multi-signal claims. Conversely, Track B cannot borrow Track A data or alter its protocol.

## Audit basis and evidence status

The committed synthesis records the official Binance USD-M BTCUSDT perpetual 15-minute development source as 233,760 rows, from `2020-01-01T00:00:00Z` through candle open `2026-08-31T23:45:00Z`, with normalized CSV SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`. This is a **previously verified and committed provenance fact**. This protocol milestone did not reopen the raw candle package to rehash it.

The synthesis's 44-entry research provenance inventory was checked against the repository: 44/44 recorded file hashes and byte counts match. This verifies the committed research inventory, not the contents of any external dataset location. The Track A count and backup evidence below are quoted from the accepted acquisition/maintenance reports; the reserved raw package was not inspected. Restricted prospective data was neither searched nor accessed.

The source boundary is consequential: all prior model studies share examined development history, and their targets/splits differ. They remain historical research evidence, not independent replication. The market-identity-unknown older BTC tape is not a substitute. Existing research excludes funding and gappy mark/index/premium reference data where timestamp meaning or alignment was uncertain.

## Separate data tracks

| Track | Permitted purpose | Current evidence status | Gate to proceed |
|---|---|---|---|
| A — frozen volatility independent validation | Execute only the frozen EWMA, rolling variance, naive same-horizon variance, and HAR-RV comparison on the reserved period under its existing authorization | **Blocked.** Existing maintenance report says 3/12 complete months as of 2026-12-22; nine more complete months are required. The frozen config also requires 100 overall origins, 50 per interpretable condition, and 100 high-volatility origins. | Complete September 2026–August 2027 coverage, checksum and integrity gate, and frozen sample-support gate; then obtain/confirm the existing experiment authorization. Do not tune or inspect outcomes before the authorized run. |
| B — future nonrestricted intelligence research | Test a separately frozen directional, persistence, structure, regime, or multi-signal construct | **No eligible period identified.** All five studies used previously exposed history; the only known later period is reserved for A. | Provenance-verified BTCUSDT USD-M perpetual data outside the reserved window and disjoint from all prior input/target windows, explicitly classified as ordinary research data; construct and one primary comparison frozen before test outcomes are examined. |

Track A routine archive acquisition, publisher checksum verification, continuity checks, and package integrity checks remain permitted under its maintenance protocol. Such checks do not authorize model feature exploration or scoring. Track B must not read, inspect, summarize, stratify, or derive features from any Track A file.

## Formal construct contracts

These are proposed future research contracts, not retroactive changes to any frozen study. Existing results retain their own target definitions. A future experiment must choose and freeze a target contract before viewing its independent outcomes.

### Common origin and availability

Let `C_i` be the close of completed 15-minute candle `i`, with UTC open time `o_i`. The candle's decision-time availability is the next interval boundary, `a_i = o_i + 15 minutes` (Binance's close-time field denotes the final millisecond inside the candle and is not an earlier information time). An origin sampled at the daily 23:45 candle uses that candle and earlier completed candles only. Every feature must carry `available_at_utc <= origin_available_at_utc`.

For horizon `H` 15-minute bars, future returns are

`r_(i+k) = ln(C_(i+k) / C_(i+k-1)), k = 1..H`,

and the target window is `(C_i, C_(i+H)]`. It begins strictly after the origin information set. Its endpoint availability is `a_(i+H)`. The entire target must be present and continuous. If an input or target window crosses a missing interval, the origin is excluded and counted; no price, return, or label is imputed.

### Directional movement

The primary, transparent direction construct is the sign of future cumulative log return:

`F_(i,H) = sum_(k=1..H) r_(i+k)`.

- `up` if `F_(i,H) > 0`;
- `down` if `F_(i,H) < 0`;
- exact zero is `neutral` and excluded from binary up/down scoring while remaining explicitly counted.

This asks whether the net future return is positive or negative. It does not imply path persistence, economic materiality, or a tradable event. A nonzero but tiny return remains a directional outcome in this exact-sign contract. If a later study needs an indifference band `delta_H`, it must justify `delta_H` from an external measurement or decision rationale, freeze it before the untouched test, and report neutral counts; it must not pick it to balance classes. The current work does not choose a new `delta_H` or rescore prior studies.

### Path persistence

Net return direction and persistence are distinct. A future path may have a positive net return with few positive bars, or a negative net return despite most bars aligning with the direction known at origin.

A candidate operational construct is origin-direction alignment. Let `d_i = sign(ln(C_i/C_(i-H)))`, a trailing, horizon-matched direction known at origin. Define

`A_(i,H) = (1/H) * sum_(k=1..H) I(d_i * r_(i+k) > 0)`.

Exact-zero future bar returns count as not aligned. If `d_i = 0`, persistence is undefined and the row is reported as origin-neutral, not assigned a direction. For defined rows, `A > 0.5` means a strict majority of future bar returns aligned with the origin direction; `A < 0.5` does not; `A = 0.5` is a tie/ambiguous outcome. Report continuous `A` and the future net-return sign separately. This measures bar-sign continuation relative to an origin direction; it is not a universal definition of trend. It is a **proposed construct** and must be selected or rejected before Track B scoring.

Path efficiency, `abs(F_(i,H)) / sum(abs(r_(i+k)))`, is a separate continuous straightness measure. The previous experiments' fold-specific median split of path efficiency is an operational label, not ground truth, and must not be silently renamed as directional persistence.

Daily origins with 1d, 3d, or 7d target windows share future returns. For any split boundary, purge training rows whose target end touches or crosses the boundary. Use an embargo of at least the maximum evaluated horizon before a later block is treated as untouched. For walk-forward training, an earlier test outcome can enter a later fit only after that entire target would have become observable; it can never be used to select the earlier test model.

### Volatility measurements and events

For a forward window of `H` returns, realized variance and realized volatility are distinct from a forecast:

`RV_(i,H) = sum_(k=1..H) r_(i+k)^2`; `realized_vol_(i,H) = sqrt(RV_(i,H))`.

A forecast `Vhat_(i,H)` is produced at `a_i` using only available history and is evaluated against `RV_(i,H)` after the target ends. A realized target must never be described as a forecast, and a predictor must never include returns from its own target window.

For event research, the continuous per-bar expansion ratio

`X_(i,H) = sqrt(RV_(i,H)/H) / sqrt(RV_past(i,L)/L)`

(where the trailing baseline length `L` is frozen and ends at origin) is preferable to a threshold-created class. `X > 1` indicates realized expansion relative to the specified trailing scale; `X < 1` indicates contraction; equality is neither. This is a descriptive future outcome, not a model forecast. A separate “high-volatility event” threshold requires an external operational rationale or a development-only threshold fixed before validation; a validation/test quantile must not define its own event labels. The frozen volatility protocol's origin-time q10/q90 condition strata and high-volatility sample gate remain exactly as written in its existing files.

### Market structure, regimes, breakouts, and reversals

A descriptive partition (including an Athena detector output or a rule applied to trailing returns) is a state assignment, not an externally interpretable event and not ground truth. Its coverage, duration, and transition frequency characterize the partition only.

For a future annotated reference, the codebook must distinguish:

- **Trend:** persistent directional structure visible by the origin, supported by directional displacement and successive swing structure; a positive/negative net return alone is insufficient.
- **Range:** repeated movement between identifiable boundaries with failed excursions and no confirmed close outside the predeclared boundary in the observation window.
- **Breakout:** a completed candle close outside a previously established range boundary, under a boundary/buffer rule specified in advance. It is a contemporaneous event at the origin, not a prediction of continuation.
- **Reversal:** a confirmed change from a previously established direction to opposing structure visible by the origin. A future reversal is a separate future event target; current reversal structure cannot be labeled using candles after origin.
- **Ambiguous / insufficient evidence:** evidence does not meet the codebook or multiple descriptions conflict. Keep this as a first-class label; do not force assignment.

These verbal definitions do not yet fix numeric swing, boundary, buffer, or confirmation rules. That is intentional: an annotation codebook and reliability pilot must be frozen before such labels can be used for model scoring. If reference annotations are pursued, use three independent raters, randomized chart IDs, identical fixed-length price-only context ending at the origin, no future candles, no detector outputs, no candidate scores, and no prior labels. Store every initial rating and confidence before adjudication; a third-party adjudicator may resolve cases only after ratings are locked. Report class support and nominal Krippendorff's alpha with a dependence-aware 95% interval. Proposed minimum: alpha point estimate at least 0.80 and lower interval at least 0.67 for confirmatory reference scoring; 0.67–0.80 supports exploratory work only. Below 0.67, do not score a classifier as if labels were reliable. These are proposed gates requiring protocol freeze, not measured reliability.

## Future Track B experimental design (proposal; not run or frozen)

### Eligibility and separation

1. Require the same official Binance USD-M BTCUSDT perpetual contract and native finalized 15-minute trade klines. Spot data or an identity-unknown candle series is not interchangeable.
2. Preserve monthly ZIP archives and publisher `.CHECKSUM` bytes, exact object/checksum URLs, retrieval time, publisher verification result, raw and normalized SHA-256, schema/version, row counts, UTC first/last opens, and all gaps/duplicates/invalid rows. Compare the package boundary with existing inputs and list every excluded interval.
3. Freeze an overlap register against all prior study inputs **and their target end times**, not merely forecast origins. Track A's September 2026–August 2027 interval is ineligible for Track B even when its files are complete.
4. Require continuous, finalized, point-in-time usable rows for every scored origin/target. Never forward fill, interpolate, or synthesize. Publish exclusion counts and reasons.
5. Record a written classification that the proposed period is ordinary, nonrestricted research data. Restricted or prospective holdout data remains out of scope; a separate authorization is required before access.

### Chronology, selection, and primary comparison

The future package must support at least 48 continuous months outside prior-exposed and reserved intervals as a proposed minimum: at least 24 months for development/model selection, followed by at least 12 months for validation/calibration and at least 12 months for a final untouched test. This calendar floor does not guarantee power or condition coverage. If no such period is available, the gate remains blocked or the protocol must be revised and approved before any test outcome is observed.

Freeze the exact calendar boundaries, horizons, primary target, exclusions, and all candidate definitions before opening outcome rows. Purge training targets across every boundary and embargo at least the longest target horizon. Fit all transforms and parameters on development only. Use validation only for the predeclared candidate selection/calibration step. Pick **one** candidate and **one** horizon-matched strongest simple baseline using development/validation rules; lock that single primary contrast before the test. Do not require every candidate to beat every baseline. Use the untouched test once. After test access, it cannot be called untouched for another construct or candidate.

For direction, candidate comparisons must include prevalence and horizon-matched trailing-return sign persistence. For persistence, include an origin-alignment or trailing-efficiency baseline matching the frozen definition. For volatility, Track A's candidates and method are governed only by Track A; no Track B result may alter them. Use interpretable feature families already available first. Any new family requires a concrete question and a new pre-test freeze.

### Metrics, uncertainty, multiplicity, and practical value

For categorical primary targets, use balanced accuracy as the proposed primary metric, with macro-F1, per-class precision/recall, confusion matrix, and prevalence as secondary. For probabilistic outputs, add Brier score, log loss, reliability bins, and calibration error; fit any calibrator without test data. For continuous variance forecasts, use the frozen Track A QLIKE/error methods only when Track A is authorized; otherwise define a new target-appropriate metric before Track B.

A proposed minimum meaningful categorical gain is **+0.02 absolute balanced accuracy** against the locked baseline. Require the paired dependence-aware 95% interval for the improvement to exclude zero after correction, the point estimate to meet the +0.02 floor, no material class-specific collapse, and no meaningful probability-score/calibration regression. Treat this as a predeclared research gate, not proof of economic value. A continuous forecast should specify a domain-justified minimum relative error improvement before its test; do not borrow or change Track A's frozen threshold.

Use paired moving-block bootstrap on test-origin differences, with blocks at least 14 daily origins for horizons up to 7d, fixed seed and replicate count in the frozen manifest. Show year/period and condition counts. Require at least 100 observations for every claimed primary class/condition and at least 20 effective 14-origin blocks; otherwise label the comparison under-supported. These are conservative operational floors, not a formal power guarantee. Predeclare one primary contrast. Apply Holm across the declared family of secondary horizon/construct comparisons; do not run every candidate/baseline pair and then report only winners. Report raw and adjusted intervals/p-values plus point effect and sample counts.

A claim of descriptive construct validity is separate from predictive skill. For annotated states, pass the inter-rater gate first; then report agreement/coverage and state-duration/transition behavior separately from future prediction. Balanced frequencies are never an acceptance criterion.

### Leakage and reproducibility acceptance tests

Before any future run, tests must prove: (a) no feature timestamp is later than origin availability; (b) mutation of future candles cannot change past features; (c) first target return starts after origin and target endpoint equals declared horizon; (d) every target is complete and stays within the declared split; (e) purge/embargo removes all overlapping boundary targets; (f) no missing interval is filled; (g) condition assignment uses only origin-available values; (h) empty/under-supported groups are explicit; (i) model/threshold/calibration selection uses development/validation only; (j) final test is not read by selection code; (k) repeated outputs are deterministic; and (l) input, source, config, methodology, and output hashes verify. Separate access controls and paths must make the reserved Track A files unavailable to Track B runners.

## Existing capability and infrastructure assessment

| Item | Reusable status | Evidence and limitation |
|---|---|---|
| Official 15m candle identity and handoff schema | Reuse | Existing schema describes UTC open/close times, USDT/BTC prices, base/quote volume, trade count, and taker-buy volumes. Market identity must remain USD-M BTCUSDT perpetual. |
| Monthly acquisition and publisher checksum verification | Reuse without redesign | `tools/acquire_btc_market_data.py` supports explicit month bounds and preserves raw archives plus `.CHECKSUM` sidecars; exact coverage and unavailable objects are recorded. Routine Track A maintenance only. |
| Extension integrity/continuity validator | Reuse | `tools/validate_btc_dataset_extension.py` checks complete months, order, duplicates, gaps, OHLCV and boundary continuity, keeping packages separate. It does not authorize scoring. |
| Candle input validation | Reuse | `crypto_bot/intelligence/_validation.py` enforces UTC/ordering/continuity checks for component inputs. Extend only if a concrete contract defect is found. |
| Causal momentum, volatility, and structure measurements | Reuse as measurements | Prior tests and reports support deterministic trailing measurements. Predictive value is not robust; a measured feature is not an eligible model. |
| Frozen volatility candidate/config and data gate | Preserve exactly | `candidate_configurations.json` and `data_gate.json` remain authoritative. This report does not change thresholds, horizons, sample floors, or bootstrap method. |
| Funding and reference series | Exclude until question-specific verification | Existing acquisition records note uncertain funding timestamp meaning and gaps in mark/index/premium series. Acquire/align them only for a named hypothesis after timestamp semantics and coverage are verified. |
| Older research BTC tape | Do not merge | Its market identity is unknown and it is not an eligible substitute for the official perpetual source. |

## Blockers and authorizations

- **Track A:** nine complete months remained as of the 2026-12-22 maintenance report; 12-month continuity and the 100 high-volatility-origin requirement remain separate gates. No forecast, score, or high-vol sample count was calculated here. Execute only with the existing frozen protocol and its authorization.
- **Track B:** no eligible ordinary independent period is recorded. Obtain or identify compatible data outside the reserved interval, prove non-overlap with all earlier research inputs/targets, and document that it is not restricted. Do not use the reserved extension for general research.
- **Constructs:** direction is straightforward but near-zero practical significance is unresolved; the proposed persistence target is operational; market-structure terms need a numeric codebook and reliable annotations before they become reference labels; volatility event thresholds require a rationale. These issues must be frozen before an independent test.
- **Data additions:** no extra market feed is required merely because it exists. Funding/mark/index/premium data is justified only if a specific causal information question is registered and event time, availability, market identity, coverage, and gap handling can be independently established.
- **Authorization:** this gate does not authorize Track A execution, Track B data access if classified restricted, model training/scoring, portfolio evaluation, strategy selection, or use of any holdout.

## Prioritized next steps

1. Continue Track A's acquisition/checksum/continuity maintenance only. Reassess its existing coverage and sample gates when the full reserved window is complete; do not repurpose it.
2. Do not build another predictor. First establish whether an ordinary, compatible Track B period exists outside Track A and all prior exposure. If it does not, wait for eligible data rather than relabeling old validation.
3. If Track B data becomes eligible, freeze one primary construct. For descriptive regime work, run the blinded annotation reliability pilot before classifier scoring; for direction/persistence, freeze the exact target and tie/neutral handling first.
4. Freeze the chronology, one primary candidate-versus-baseline contrast, meaningful effect floor, bootstrap, multiplicity family, power/support rules, access controls, and artifacts before test access.
5. Only after independent evidence passes may a separate, explicit authorization consider a controlled downstream strategy-selection experiment. Forecasting or classification metrics alone never establish profitability.

## Consolidated conclusion

The defensible answer is: define each market claim as a timestamped construct; evaluate it once against a horizon-matched baseline on provenance-verified, untouched, nonrestricted data; use dependence-aware uncertainty and reliability gates; and keep the two validation tracks isolated. At present, Track A is incomplete and Track B is ineligible. No model was developed or evaluated in this milestone, and no readiness upgrade is supported.

## Provenance

The companion machine-readable record is [`btc_intelligence_independent_evidence_gate_protocol.v1.json`](btc_intelligence_independent_evidence_gate_protocol.v1.json). The source/output SHA-256 inventory is [`btc_intelligence_independent_evidence_gate_provenance.json`](btc_intelligence_independent_evidence_gate_provenance.json); a detached checksum list covers the report, protocol record, and provenance file at [`btc_intelligence_independent_evidence_gate_checksums.sha256`](btc_intelligence_independent_evidence_gate_checksums.sha256). The inherited 44-file research inventory is [`btc_intelligence_research_provenance.json`](btc_intelligence_research_provenance.json). Raw development data and all reserved files were not opened as part of this report.