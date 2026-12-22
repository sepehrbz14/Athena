# BTC Momentum Research and Calibration Methodology

## Preregistration status

This document freezes the data boundary, questions, targets, fold schedule, feature definitions, candidate set, baselines, metrics, and uncertainty approach before implementing the BTC momentum component or evaluating these candidates. All choices are fixed across folds. No candidate or threshold will be selected by looking at validation scores. If a candidate does not improve over the declared baselines robustly, report that result without changing the definitions.

## Scope and prior exposure

This is a BTC market-information experiment, not a trading or portfolio evaluation. It asks whether causal momentum features help predict three distinct outcomes: future return direction, future path persistence, and deterioration relative to momentum known at origin. These targets are different and will have separate labels and metrics.

The previous trend experiment and volatility research have already examined portions of the same development history, especially 2024-08 through 2026-08. The walk-forward folds below are prequential out-of-sample simulations within each fold, but they are **not independent research evidence or an untouched holdout** because the same historical data has been examined in prior work. Do not describe the pooled results as independent validation.

## Authorized source and exact boundary

Use only `G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv`, the official Binance USD-M BTCUSDT perpetual trade-candle development file. It has 233,760 rows, Unix-millisecond UTC candle-open timestamps, and ends at `2026-08-31 23:45:00Z`. Its pinned SHA-256 is `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`.

September 2026 onward is reserved for the frozen independent-volatility experiment and is excluded from discovery, feature computation, fitting, labels, condition assignment, scoring, and artifact inputs. Funding, mark, index, premium, frozen signals, and portfolio/simulator outputs are excluded. The runner must refuse any file whose digest, row count, or final candle differs from the pinned development source. Validate the entire source for 15-minute continuity, aligned UTC timestamps, uniqueness, ordering, finite positive OHLC, and valid high/low bounds. Never repair or fill data.

## Forecast origins and chronological walk-forward

Use one daily origin at the completed 23:45 UTC candle close. The observation becomes available at 00:00 UTC. Trailing features include that completed candle and earlier completed candles only. Future returns begin with the next close-to-close return after the origin close.

Use an expanding chronological walk-forward with a minimum 3-calendar-year initial fit:

| Fold | Training origins | Test origins |
|---|---|---|
| 2023 | 2020 through 2022 | 2023 |
| 2024 | 2020 through 2023 | 2024 |
| 2025 | 2020 through 2024 | 2025 |
| 2026 partial | 2020 through 2025 | 2026-01-01 through the last eligible origin before 2026-08-31 23:45 UTC |

For horizon H, a training label is eligible only when its full future target ends before the fold's first test origin. Each fold fits scalers, persistence thresholds, volatility-condition cutoffs, and model coefficients from that fold's training origins only. Test folds are not used to tune any parameter. Later folds may use earlier fold outcomes because those outcomes would be known by the later historical origin; this is walk-forward training, not an untouched holdout. Exclude target-incomplete origins at the dataset end. Do not randomly shuffle.

## Causal momentum measurements

For 15-minute close-to-close log returns `r_t = ln(C_t/C_(t-1))`, calculate trailing windows of 1, 3, 7, 14, and 30 calendar days (96, 288, 672, 1,344, and 2,880 returns):

- Cumulative log return: `R_L = sum(r_t)`.
- Return rate: `R_L / L_days`.
- Realized quadratic scale: `Q_L = sum(r_t^2)`; RMS-per-bar is `sqrt(Q_L/N_L)`.
- Volatility-normalized momentum: `Z_L = R_L / sqrt(Q_L)` when `Q_L > 0`, otherwise zero.
- Directional efficiency: `E_L = abs(R_L) / sum(abs(r_t))`, with zero if the denominator is zero.
- Directional persistence `P_L`: fraction of returns whose sign matches `sign(R_L)`; use 0.5 when `R_L=0`.
- Momentum acceleration: for short window S and long window L, `A_(S,L) = (R_S - (S/L)R_L) / sqrt(Q_L)`, with zero if `Q_L=0`. This is the short-window excess over the long-window per-bar rate, on the long-window realized scale.
- Multi-timeframe agreement: fraction of the 1d, 3d, 7d, and 30d cumulative-return signs matching the 7d sign. Zero-return windows are excluded from the denominator; if the 7d reference is zero or all windows are neutral, agreement is zero.

All are point-in-time descriptors, not forecasts or calibrated probabilities. No feature uses funding or the uncertain reference series.

## Separate future targets

Score 1d, 3d, and 7d horizons, using 96, 288, or 672 future returns from the origin. Write every target formula and target-end timestamp into the forecast artifacts.

### A. Future return direction

Let `F_H = sum(r_(origin+1) ... r_(origin+H))`. Label `up` if `F_H > 0`, `down` if `F_H < 0`; exact zero is excluded and counted. This target asks only about the sign of the net future return. It does not assert that the path was persistent. Report the up/down prevalence by fold.

### B. Future directional persistence

Let future path efficiency be `FE_H = abs(F_H) / sum(abs(future returns))`, with zero for a zero denominator. For each fold and horizon, fit the median `FE_H` cutoff on eligible training targets only. Label `persistent` when `FE_H` is at or above that training median, else `nonpersistent`. Store each fold-specific cutoff. This is an operational target for path consistency, not market ground truth; prevalence and class support must be reported for each fold.

### C. Future momentum deterioration

Restrict origins to those with a nonzero current 7d momentum and `abs(Z_7d) >= 0.5`. Estimate origin scale per bar as `sigma_30 = sqrt(Q_30/N_30)`. Define current standardized 7d momentum on this common scale as `M_now = R_7d / (sigma_30 * sqrt(672))`. Define future-only horizon momentum `M_future_H = F_H / (sigma_30 * sqrt(H_bars))`. Label `deterioration` if the future score reverses the sign of `M_now`, or if it remains aligned but `abs(M_future_H) < 0.5 * abs(M_now)`; otherwise label `maintained`. The future score is a label only. Report how many directional origins were excluded because the current score failed the eligibility rule, target prevalence, and class support by fold/horizon. This target measures movement weakening relative to current momentum, not future direction alone.

## Candidate models and baselines

All feature transformations and any fitted thresholds are training-fold only.

### Direction task

1. **Base-rate probability:** training-fold up/down frequencies.
2. **Matched-window persistence:** predict the future sign from `R_H` trailing at origin, where the lookback equals the forecast horizon.
3. **Fixed multi-timeframe consensus:** predict the majority sign across trailing 1d, 3d, and 7d returns; ties abstain and are counted. The same consensus rule is used for all forecast horizons.
4. **Regularized logistic momentum model:** predict the binary target from `Z_1/3/7/14/30`, `E_7`, `P_7`, `A_(1d,7d)`, and multi-timeframe agreement. Standardize with training-fold population means/scales; zero-initialize binary logistic weights; full-batch gradient descent; learning rate 0.05; L2 0.1 on non-intercept weights; max 1,000 iterations; convergence when maximum absolute weight update is below 1e-6. No hyperparameter search.

### Persistence task

Compare training-fold prevalence, a causal trailing-efficiency baseline (persistent when current `E_H` is at/above the training-fold median of trailing efficiency), and the same fixed regularized logistic feature model fitted to future persistence labels. The future-efficiency label cutoff and trailing-efficiency predictor cutoff are each fitted separately on training data and both are stored.

### Deterioration task

Compare training-fold prevalence, a transparent short/long disagreement baseline (predict deterioration when 1d and 7d momentum signs disagree), and the same fixed regularized logistic feature model fitted only to eligible training origins. If a fold lacks 50 examples of either training class, report the logistic model as unavailable for that fold rather than altering the model.

### Lookback sensitivity

For the matched-window sign baseline, report each predeclared lookback in `{1, 3, 7, 14, 30}` days at each prediction horizon. For normalized momentum, report the same lookback grid. Do not choose a winning lookback on the combined test results. The fixed logistic feature set above is not changed in response to sensitivity outcomes.

## Market-condition stratification

Assign conditions at the forecast origin only. Use trailing 30d `Z_30` and `E_30`: `bull` when `Z_30 >= 0.5 and E_30 >= 0.2`; `bear` when `Z_30 <= -0.5 and E_30 >= 0.2`; `range` when `abs(Z_30) <= 0.5 and E_30 <= 0.2`; otherwise `mixed`. These are retrospective descriptive strata, not objective ground truth or outputs of the rejected Athena regime detector.

For volatility strata, use trailing 1d RMS at origin and training-fold 10th/90th percentile thresholds. Assign `low`, `normal`, or `high` using the respective fold's thresholds. Store each cutoff and all sample counts. Empty groups remain explicit with `n=0` and unavailable metrics. Small groups are inconclusive.

## Evaluation and uncertainty

Report per task, horizon, fold, and pooled out-of-fold predictions:

- Sample count, class prevalence, confusion matrix, accuracy, balanced accuracy, per-class precision/recall, macro-F1, and Brier/log loss/ECE for probability-producing models.
- ROC-AUC only when both classes have at least 100 examples; otherwise mark unavailable. Report AUC per fold only: fold-fitted probabilities are not assumed comparable across separate models, so pooled cross-fold AUC is unavailable. Probability calibration uses 10 equal-width confidence bins and reports bin counts; no calibrated score is claimed for deterministic hard-label baselines.
- For persistence/deterioration, report event prevalence and sensitivity/recall, precision, specificity, and balanced accuracy; don't infer validity from class balance.
- Report fold/year metrics, causal condition metrics, lookback sensitivity, and feature/state counts.

Compare candidate-minus-baseline metrics with paired circular moving-block bootstrap intervals, resampling each chronological fold separately and then pooling sampled paired origins. Freeze block length to 14 daily origins (larger than the maximum seven-day target overlap), 1,000 replicates, seed `20261223`; report 95% percentile intervals. Intervals are approximate and dependence-aware, not independent-sample tests. A candidate is not considered robust solely because one point estimate or one fold is favorable. Report all folds and thresholds, and flag classes/conditions with fewer than 100 test examples as inconclusive.

## Readiness rule

No model is eligible for strategy selection under this milestone. A candidate may be called research-ready only if a predeclared candidate meaningfully beats both base-rate and task-matched persistence/simple-momentum baselines on at least two horizons, with uncertainty that excludes trivial/no-skill improvement, no material class-specific collapse, stable positive results across multiple chronological folds, reasonable probability calibration where applicable, and no dependence on one lookback choice. This is a gate for further independent investigation, not trading deployment. Because all eligible historical periods have prior research exposure, even a positive result remains non-independent and cannot satisfy an independent validation requirement.

## Research context

Prior literature motivates testing time-series momentum, while its instruments and horizons do not establish that BTC 15-minute momentum predicts the targets defined here. Moskowitz, Ooi, and Pedersen describe persistence over one-to-twelve-month horizons across diverse futures ([Journal of Financial Economics article](https://www.sciencedirect.com/science/article/pii/S0304405X11002613.)). Jegadeesh and Titman report stock relative-strength persistence over 3-to-12-month holding periods ([Journal of Finance article](https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1540-6261.1993.tb04702.x)). Those horizons differ substantially from this BTC intraday/daily experiment. Overlapping future targets induce dependent errors, motivating block-based uncertainty rather than treating daily origins as independent ([discussion of overlapping momentum returns](https://www.mdpi.com/1911-8074/19/1/46)).
