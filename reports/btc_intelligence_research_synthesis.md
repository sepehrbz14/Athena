# Athena BTC Intelligence Research Synthesis and Capability Assessment

## Executive assessment

Across five completed research areas, Athena has established that its BTC inputs can be measured causally and its research outputs can be reproduced. It has **not** established a regime, trend, momentum, volatility forecast, or combination that is sufficiently robust for strategy selection. The results are not a failed project: they narrow the claim. BTC 15-minute history supports useful descriptive measurements and some promising validation-period volatility scores, but present evidence is limited by one shared historical tape, operational target definitions, overlapping targets, limited condition support, and no eligible independent validation period for the frozen volatility experiment.

**Overall intelligence capability: research infrastructure and causal measurement are demonstrated; predictive capability is not ready.** No production, strategy-selection, portfolio, or trading use is supported.

This synthesis did not rerun or tune any candidate. It reads only the previously committed reports, configurations, metrics, and manifests listed in the provenance inventory below. The reserved September 2026 onward extension was not accessed.

## Comparison matrix

| Area | Question and evidence | Demonstrated | Inconclusive / unsupported | Accepted readiness |
|---|---|---|---|---|
| Regime detection | Could a causal detector distinguish bull, bear, range, transition, and volatility states? The frozen detector produced 722/730 transition labels (98.9%) in the regime experiment; bear and range were absent. Alternatives either fragmented into short states or over-assigned range and missed directional states. | The failure mechanism is understood: neutral prior plus confidence cutoff dominates weak class scores; current state logic lacks persistence modeling. Causal diagnostics, frequency, duration, and sensitivity are reproducible. | There is no adjudicated regime ground truth. Alternative descriptive partitions are not evidence of future prediction. A separate trend detector experiment reports 89.1% transition (651/731), not 98.9%; these are distinct component/configuration samples and should not be conflated. | Existing detector **rejected**; transparent alternatives **research-only**. |
| Volatility forecasting | Compared EWMA variants, rolling variance, naive same-horizon variance, and HAR-RV on one 70/30 chronological split (723 daily validation origins; 1h, 4h, 1d, 7d). | Relative validation scores vary by horizon: EWMA variants lead QLIKE at 1h/4h; HAR-RV leads at 1d/7d in that experiment. The forecasts have reproducible error and calibration diagnostics. | Forecast/realized variance ratios show substantial overforecasting at short/medium horizons. High-volatility strata contain only 14 origins. Overlapping targets make daily errors dependent. Most importantly, the independent-validation gate found no eligible period: the tape ends at 2026-08-31 and prior 7d targets reach that end. | **Research-only**. Independent experiment remains gated; no forecast has independent validation. |
| Trend intelligence | Descriptive states and future operational bull/bear/sideways labels, with logistic and transparent baselines on one chronological validation period. | Causal availability and label/feature alignment were tested. The moving-average descriptive rule gives broader state outputs than the current detector. Logistic macro-F1 improves over base rate at 3d/7d. | Detector had no bull/bear labels and 89.1% transition in its validation sample. Logistic did not improve accuracy, balanced accuracy, or Brier over base rate; macro-F1 was below trailing-momentum hard labels at all horizons. No objective trend ground truth exists. | **Not ready**. |
| Momentum intelligence | Direction, future path persistence, and deterioration evaluated separately in expanding walk-forward folds (2023–2026), compared with prevalence and simple causal baselines. | Causal multi-window descriptors, target alignment, and reproducible forecasts are demonstrated. 7d direction logistic pooled balanced accuracy was 0.534 versus 0.500 for base rate. | Its paired block intervals include no improvement against base rate and matched-window momentum. Persistence logistic did not robustly beat trailing efficiency; deterioration logistic matched prevalence balanced accuracy. Macro-F1 gains can coexist with near-base-rate balanced accuracy under class imbalance. | **Not ready**. |
| Multi-signal complementarity | M, V, and S families compared alone, pairwise, and full, with training-only strongest-single selection and paired block bootstrap/Holm correction. | All family combinations, ablations, and causal condition groups were evaluated. The largest apparent result was M+V over M for 7d persistence: BA delta +0.039, raw 95% block CI [+0.004,+0.073]. | Holm-adjusted p=0.078 and corrected interval includes zero. Combined models do not consistently beat the training-selected single family. Some small apparent metric gains differ by horizon; no robust cross-horizon complementarity. | **Not ready**. |

The scores above are **not directly rankable across areas**. Regime and trend use different state/target constructs and splits; volatility predicts variance with QLIKE while momentum/multi-signal classify binary operational outcomes. Their sample sizes and uncertainty procedures differ. A single “best model” comparison would be misleading.

## What is demonstrated, and what is not

### Demonstrated facts

- The official BTCUSDT USD-M perpetual 15-minute development file used across recent experiments is pinned at 233,760 rows, from 2020-01-01 00:00 UTC through 2026-08-31 23:45 UTC, SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`.
- Components can construct trailing return, realized-volatility, range/structure, and persistence measurements from completed candles with explicit availability timestamps. Tests cover determinism, input continuity, and future-candle mutation for newer components.
- Point estimates can differ by horizon and target. For example, 7d direction is more favorable than 1d/3d in the momentum study, while volatility candidate ordering changes from EWMA at shorter horizons to HAR-RV at longer horizons in the prior split.
- Increasing feature-family count has not produced stable incremental value. The multi-signal ablations show that more features or a larger model do not reliably improve results.

### Inconclusive findings

- The 7d HAR-RV result and 7d momentum direction result are promising historical point estimates, but neither establishes independent robustness. The former lacks eligible independent validation; the latter's block uncertainty includes no improvement.
- Some multi-signal condition rows show different scores, but descriptive strata are not ground truth and groups below 100 are under-supported. High-volatility sample scarcity is especially severe in the previous 70/30 volatility validation (14 origins).
- A feature can be numerically meaningful or descriptive without adding predictive information. Existing reports generally measure feature families jointly in models; none establishes a stable, isolated causal effect that generalizes to a new period.

### Unsupported assumptions to avoid

- A label emitted by a detector is not objective market truth.
- Better macro-F1 alone does not imply better class-balanced discrimination; a base-rate classifier can have macro-F1 near one third and balanced accuracy 0.5.
- Lower forecast error or better calibration is not trading profitability.
- A descriptive “high volatility,” “range,” “bull,” or “bear” stratum is not an Athena detector state unless explicitly generated by that detector.
- Reusing a prior validation period in another split, candidate, or report does not create independent evidence.

## Recurrent methodological limitations

1. **Shared data exposure.** The 2020–2026 development tape has been examined repeatedly. Walk-forward folds simulate chronological fitting but do not supply a fresh independent research population. The post-August extension was reserved for volatility validation and remains outside this synthesis.
2. **Target construct validity.** Future direction is a sign, path persistence is a median-threshold efficiency label, deterioration is a rule relative to current momentum, and trend labels use chosen thresholds. These answer distinct questions; none is externally adjudicated ground truth.
3. **Overlapping targets.** Daily origins with multi-day outcomes share future returns. Block bootstrap is appropriate as a dependence-aware approximation, but its intervals are not independent-sample tests. The experiments also use different block lengths and replicate counts, which precludes direct uncertainty comparison.
4. **Sample support.** High-volatility and rare detector-state samples are small or empty. Subgroup conclusions are not defensible when support is below the study's stated minimum.
5. **Calibration.** Some probabilistic candidate outputs report Brier/log loss/ECE, but the prior work does not establish stable calibration on independent data. Hard-label baselines have no probability calibration score.
6. **Multiple comparisons and model exposure.** The multi-signal study corrected its three preregistered primary comparisons by Holm within task/horizon/metric. Earlier studies tested several candidates and metrics on the same broad tape; across-study hypothesis exposure cannot be erased by each study's within-experiment correction.
7. **Market coverage.** The verified series is one perpetual market at one timeframe. Funding and reference-price series were excluded where timestamp semantics or continuity were uncertain. The data does not by itself identify external drivers or independent market regimes.

## Feature-level capability assessment

| Measurement / family | Evidence-based status | What can safely be said |
|---|---|---|
| Trailing returns and normalized momentum | Causally measurable; predictive value not robust | Horizon-specific point estimates exist, but the strongest direction comparison has block intervals including no improvement. Do not select lookbacks from pooled test results. |
| Directional efficiency / persistence | Causally measurable; weak operational target evidence | Trailing efficiency is a simple persistence baseline; logistic momentum did not consistently improve it. Future path-efficiency labels are operational, not ground truth. |
| Realized volatility and EWMA | Reliable descriptive calculations; forecast research-only | They summarize recent return scale and can contextualize outcomes. EWMA/HAR-RV relative performance is horizon-dependent and lacks independent confirmation. |
| Market structure (range location, displacement, breakouts) | Causal feature implementation exists; incremental value unestablished | Full and ablated models do not show robust incremental gains. Do not infer standalone breakout predictive value from pooled model metrics. |
| Regime state outputs | Existing detector rejected; alternatives research-only | State frequencies, durations, and sensitivity diagnose mechanics, not predictive usefulness. |
| Combined M/V/S | Not ready | Holm-adjusted results do not support robust complementarity over individual families. |

No measurement receives strategy-selection eligibility from this synthesis.

## Dataset and target adequacy

The dataset is adequate for reproducible historical feature engineering and exploratory chronological research. It is not adequate for another claimed independent confirmation today: the eligible development series ends in August 2026, previously examined validation reaches the endpoint, and the later extension is reserved for its frozen volatility protocol. The older BTC candle tape has unknown market identity and is not a valid substitute.

Current operational targets are useful for controlled method comparisons but insufficient to answer whether detected “trend,” “range,” or “deterioration” is a stable market construct. Before new prediction work, define the decision-relevant construct and obtain either (a) an independently adjudicated event definition that is measurable without future leakage, or (b) a predeclared construct-validity protocol whose criteria are not based on balanced class frequencies. Keep direction, persistence, volatility, and deterioration distinct.

## Unresolved questions

- Does the frozen HAR-RV advantage persist on an eligible, nonrestricted independent BTCUSDT perpetual interval with enough high-volatility origins?
- Can a volatility forecast be calibrated across calendar periods, particularly during sudden volatility expansion, rather than only reduce average QLIKE on one split?
- Do regime labels correspond to repeatable, externally interpretable market structure, or are their states mainly threshold partitions?
- Does momentum help after controlling for base rate and horizon-matched return persistence on a future untouched period?
- Does structure add anything beyond return and volatility features when comparison intervals account for overlapping targets and all tested hypotheses?
- Which missing market data would resolve a concrete ambiguity? Funding/mark/reference data should remain excluded until event time, availability, gaps, and exchange contract identity are verified.
- How should independent-validation findings be separated from later development and model selection so a once-only test period remains protected?

## Prioritized research roadmap

| Priority | Research investment | Expected information value | Feasibility | Methodological risk | Recommendation |
|---:|---|---|---|---|---|
| 1 | Preserve and execute the already-frozen independent volatility protocol only when its explicit 12-month and high-volatility sample gate can be met on authorized, nonrestricted data | High: resolves the most promising existing forecast claim without retuning | Medium; depends on eligible finalized data and sample support | Medium: one-shot independent period can be contaminated by exploratory access | Keep data access gated. Do not use any reserved data in this synthesis or for other components. |
| 2 | Define an independent market-structure reference protocol for trend/regime description, with blinded or rule-governed adjudication and inter-rater/construct reliability before model scoring | High: tests whether states mean anything, not whether counts look balanced | Medium | High: labels can encode reviewer bias and future knowledge | Specify label availability and adjudication first; freeze before candidates. |
| 3 | Design an untouched, nonrestricted multi-signal validation plan after source/market provenance and data split are formally established | High: directly tests complementarity and transfer | Low-to-medium until new eligible data exists | High: prior exposure and multiple-testing history | Do not tune on the reserved volatility extension; acquire/authorize a separate period for multi-signal work. |
| 4 | Improve feature audit only where it resolves a predeclared question (e.g., verified event-time funding or mark-price semantics) | Medium | Medium | High if series are gappy or misaligned | No broad feature collection; first prove point-in-time availability and comparable market identity. |
| 5 | Develop another model family or expand parameter searches on existing history | Low | High | Very high | Defer. Current evidence does not justify more model complexity. |

## Proposed next milestone

### BTC Intelligence Independent Evidence and Construct Gate

This should be a data-and-method gate, not another model-build cycle.

**Phase A — Access and provenance gate:** inventory only authorized, nonrestricted candidate data. Do not open the reserved volatility extension except under its separately frozen protocol and authorization. For any proposed new multi-signal period, require official USD-M BTCUSDT perpetual 15-minute provenance, publisher checksums, normalized source hash, complete gap diagnostics, exact UTC coverage, and written classification as ordinary research data. Set aside a chronological segment untouched by prior feature selection and model comparison.

**Phase B — Freeze target constructs:** separately specify future return direction, future path persistence, and any trend/regime event target. Define origin, availability time, target-end time, gap policy, minimum class/condition support, and whether labels are externally adjudicated. Do not define constructs by desired state balance. Record an explicit label-reliability/construct-validity criterion before candidate scoring.

**Phase C — Frozen candidate comparison:** retain simple base-rate and horizon-matched persistence baselines; compare only the already researched M, V, S, and a small set of preregistered combinations. Freeze feature family definitions, scalers, thresholds, optimizer, split/purge rules, metrics, block size, bootstrap replicates, and multiple-testing family before opening outcome data. No family addition based on validation results.

**Statistical acceptance criteria:** (1) every candidate beats the base-rate and appropriate simple baseline on at least two horizons in balanced accuracy or the target-appropriate primary metric; (2) paired dependence-aware 95% intervals exclude zero after the predeclared multiplicity correction; (3) effect is consistent in at least two chronological subperiods and does not rely on one condition with fewer than 100 examples; (4) no material class-specific collapse; (5) probability models improve or preserve Brier/log loss and show acceptable calibration on the untouched interval; (6) all target windows are complete, post-origin, and non-crossing gaps; (7) artifacts reproduce exactly from recorded source and code hashes. A failure at any criterion means research-only/not-ready, not post-hoc retuning.

**Acceptance tests:** source identity and coverage gate; timestamp/availability alignment; target starts after origin and ends as declared; training targets purge before test; mutation of future candles leaves all past features unchanged; no reserved-path acceptance; deterministic candidate/fold outputs; explicit empty/under-supported conditions; bootstrap/Holm reproduction; complete source/config/code/output checksum validation.

**Decision:** proceed only when eligible independent data and a valid target protocol exist. If neither exists, the milestone's successful outcome is to report the blocked gate and the exact missing data/authorization; do not substitute another split of the same exposed tape.

## Provenance inventory

The research evidence is preserved in these committed packages and documents:

| Area | Method / report | Primary evidence artifacts | Source identity / caveat |
|---|---|---|---|
| Regime | `btc_regime_research_report.md` | `btc_regime_research_20261213/regime_candidates_daily.csv`, `regime_diagnostics.json` | Official development SHA above; existing detector and transparent alternatives have descriptive outputs only. |
| Volatility | `btc_volatility_research_report.md` | `btc_volatility_research_20261214/forecasts.csv`, `manifest.json` | One chronological 70/30 split; independent gate is separately blocked in `btc_volatility_independent_validation_report.md` and `btc_volatility_independent_validation_20261214/{manifest,candidate_configurations,data_gate}.json`. |
| Trend | `btc_trend_research_methodology.md`, `btc_trend_intelligence_research_delivery.md` | `btc_trend_research_20261222/{manifest,predictions,yearly_metrics,condition_metrics,uncertainty,threshold_sensitivity,descriptive_diagnostics}.csv/json` | 70/30 chronological split; prior validation has prior exposure. |
| Momentum | `btc_momentum_research_methodology.md`, `btc_momentum_research_report.md` | `btc_momentum_research_artifacts/{manifest,forecasts,metrics,fold_configurations,calibration_bins,paired_block_bootstrap,sha256}.json/csv` | Expanding folds 2023–2026 within exposed history; source hash pinned. |
| Multi-signal | `btc_multisignal_research_methodology.md`, `btc_multisignal_research_report.md` | `btc_multisignal_research_artifacts/{manifest,forecasts,metrics,fold_configurations,calibration_observations,paired_block_bootstrap,checksums}.json/csv` | Expanding folds 2023–2026; source, method, runner, extractor, and output hashes are recorded. |

The five studies share the same source hash but not the same target, split, or uncertainty contract. Their within-study manifests are authoritative for exact candidate configurations. A machine-readable SHA-256 inventory of 44 prior reports, methods, manifests, and result files is in [`btc_intelligence_research_provenance.json`](btc_intelligence_research_provenance.json); it records the shared dataset commitment and explicitly records that the reserved extension was not accessed. Earlier reports and artifacts remain unchanged by this synthesis. A report-only synthesis does not alter production code or frozen evaluation protocols.
