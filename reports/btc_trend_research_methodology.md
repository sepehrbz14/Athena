# BTC Trend Intelligence Research Methodology

## Status

This document freezes the research questions, data boundary, labels, features, candidate set, split, and metrics before new candidates are implemented. The implementation and results will be reported separately and must conform to this plan. No model or threshold will be selected to balance state counts.

## Research questions

1. Can transparent causal rules describe bullish, bearish, sideways, and transitional price structure with useful persistence and stable transition behavior?
2. Do causal trend measurements improve prediction of a separately defined future directional-persistence label over a base-rate forecast and a simple trailing-momentum baseline?
3. Do point-in-time trend-strength and deterioration measurements distinguish future continuation, neutral movement, and reversal?

Description and prediction are evaluated separately. A descriptive state is not a forecast and is not ground truth. The future target is an operational reference label, not an objective market regime.

## Data boundary and provenance

Use only `G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv`, the official Binance USD-M BTCUSDT perpetual trade-candle development file. It has 233,760 rows, Unix-millisecond UTC candle-open timestamps, and ends at 2026-08-31 23:45 UTC. Expected source SHA-256: `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`.

The September 2026 onward extension is excluded from discovery, feature calculation, fitting, threshold estimation, scoring, and artifact inputs. Funding, mark, index, premium, frozen signals, and portfolio/simulator outputs are also excluded. The source file and all previously frozen artifacts remain read-only.

## Origin and availability convention

An origin is the close of a complete 15-minute candle, sampled once per UTC day at the 23:45 candle open timestamp. Its information is available at 2026-09-01 00:00 UTC for the last development candle (and, generally, at candle-open timestamp plus 15 minutes). Features use the origin candle and earlier completed candles only. Future target returns begin with the next 15-minute close-to-close return after availability. No feature uses a candle at or after the origin’s next bar.

Use a 30-day warm-up (2,880 return intervals, requiring 2,881 close observations). Split chronologically at `floor(0.70 * row_count)` using the existing intelligence research convention. All learned thresholds, scalers, and model coefficients use development origins only. Purge development examples whose forward target window touches or crosses the first validation origin. Validation is used once for the frozen comparison and is not used to select hyperparameters or thresholds.

## Causal feature set

At every origin compute from the trailing 15-minute candles:

- Log close-to-close cumulative returns over 1, 7, and 30 days.
- Realized RMS log return over 1, 7, and 30 days, kept as a scale feature rather than a forecast.
- Directional efficiency over 7 and 30 days: absolute cumulative log return divided by the sum of absolute bar returns.
- Volatility-normalized directional scores over 7 and 30 days: cumulative log return divided by the square root of the sum of squared returns in that trailing window.
- Log-price moving-average spread (7-day versus 30-day), normalized by trailing 30-day realized scale.
- Directional persistence: fraction of trailing bar returns aligned with the sign of the corresponding cumulative return.

All windows are trailing and closed at the origin. Any feature standardization is fitted on development rows only and then frozen. Invalid, non-finite, incomplete, duplicate, unordered, non-UTC, or discontinuous candle inputs are rejected; observations are never filled.

## Descriptive candidates

These candidates characterize current structure; their state labels are compared through coverage, persistence, and sensitivity, not classification accuracy against one another.

1. **Trailing-momentum baseline:** sign of the trailing 7-day return; no claim that its two states constitute a full trend taxonomy.
2. **Moving-average structure:** compare 7-day and 30-day log-price means and the trailing 30-day slope. Emit bull/bear only when spread and slope agree; emit sideways only when both spread and normalized slope are small; otherwise transition.
3. **Volatility-normalized multi-horizon structure:** require aligned 7-day and 30-day normalized return direction, nontrivial directional efficiency, and persistence for bull/bear; use a separately declared low-score/low-efficiency condition for sideways; all remaining cases are transition.
4. **Existing Athena regime detector:** retain its prior frozen code/config as an audit baseline only. Its `transition` output and volatility states are not relabeled as trend truth.

Thresholds for the descriptive candidates are specified before validation and frozen. The sensitivity grid multiplies all directional, sideways, and efficiency cutoffs by 0.8, 1.0, and 1.2 (persistence cutoffs are clipped to `[0, 1]`); no setting is selected to maximize class balance, validation agreement, or future scores. Report state frequency, episode-duration distribution, transition rate, abstention/transition coverage, and pairwise agreement only as descriptive stability diagnostics.

## Predictive target and candidates

For each origin and horizon (1, 3, and 7 calendar days), calculate the future cumulative log return `R` and future quadratic variation `Q = sum(r_i^2)` over the next 96, 288, or 672 15-minute returns. Define the operational future directional score as `R / sqrt(Q)` when `Q > 0`, otherwise zero. The target is `future_bull` at score `>= +0.5`, `future_bear` at score `<= -0.5`, and `future_sideways` between those cutoffs. This target definition is fixed in advance and uses future data only as a label. It is not ground truth and is not available at decision time.

Compare, per horizon:

- **Base-rate baseline:** development class frequencies, used as probabilities for all validation origins.
- **Trailing-momentum baseline:** map trailing 7-day normalized score to bull/bear/sideways with the fixed target cutoffs; report both hard-label results and probability results only if its probability mapping is fitted on development data.
- **Regularized multinomial logistic model:** fit the frozen causal feature set and preprocessing on development rows only. Standardize with development means and population standard deviations; use zero-initialized full-batch softmax gradient descent, learning rate `0.05`, L2 coefficient `0.1` on non-intercept weights, at most `2,000` iterations, and stop at maximum absolute weight update below `1e-8`. Use no validation tuning. If numerical convergence or minimum-class support fails, report the model as unavailable rather than changing the method after looking at validation.

For current directional states, define a reversal event as a future label opposite to the current bull/bear direction; a sideways future label is non-continuation, not a reversal. Report reversal-event counts and the point-in-time deterioration score’s ROC-AUC/precision-recall only where both classes meet the predeclared minimum sample threshold. An unavailable metric is preferable to an unstable estimate.

## Evaluation and uncertainty

Classification: accuracy, balanced accuracy, macro-F1, per-class precision/recall, and confusion matrix. Probability quality: multiclass Brier score, clipped log loss, top-label expected calibration error, reliability bins, and sample counts. Trend description: state frequencies, state-duration quantiles, transitions per 100 origins, and threshold sensitivity. Prediction strata: calendar year and a separate point-in-time descriptive condition label based only on trailing 30-day return/efficiency; the condition label is not a detector output or ground truth. Always show subgroup counts.

Use paired moving-block bootstrap intervals with a 14-origin block length, 500 replicates, and fixed seed for differences versus each baseline; the block exceeds the largest seven-day target overlap. Report 95% percentile intervals and bootstrap repeat count. Treat them as approximate dependence-aware uncertainty, not an independent-sample test. Require at least 100 examples per reported class/condition for interpretive claims; below this, retain counts and mark the comparison inconclusive. Apply no random shuffling.

Robustness: show year-by-year validation metrics, predeclared threshold perturbations for descriptive rules, and coefficient/score stability across chronological development subperiods. No holdout period is available within this authorization; all validation findings remain development-era research evidence.

## Readiness criteria

No candidate is eligible for strategy selection under this milestone. A candidate may be called **research-ready** only if it has reproducible causal outputs, materially improves over both transparent prediction baselines on at least two horizons under the predeclared metrics, has uncertainty intervals that do not support a trivial/no-skill explanation, maintains usable class coverage and calibration across multiple validation periods, and passes threshold/parameter sensitivity without frequency balancing. Otherwise classify it as **not ready** or **conditionally ready** with the limiting conditions stated. These are forecasting/classification criteria, never profitability evidence.

## Literature context

The use of explicit computational definitions follows the methodological emphasis on objective, reproducible technical-pattern recognition in [Lo, Mamaysky, and Wang (2000)](https://www.nber.org/system/files/working_papers/w7613/w7613.pdf). The fact that trend labels themselves affect classifier performance motivates treating the future label as an operational definition rather than ground truth ([Optimal Trend Labeling in Financial Time Series](https://ieeexplore.ieee.org/abstract/document/10210534/)). Multi-horizon measurements are motivated as candidate descriptors, not as evidence of BTC predictive or trading value, by the broad trend-following literature ([Hurst, Ooi, and Pedersen (2017)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2993026)).
