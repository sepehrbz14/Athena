# BTC Multi-Signal Information Research — Frozen Methodology

## Status and scope

Freeze this methodology before fitting or scoring any multi-family candidate. This is a market-information experiment, not a portfolio or trading evaluation. Existing regime, trend, volatility, and momentum results motivate the questions but are not independent validation evidence. The development history has already been examined; walk-forward scores below are prequential within previously exposed data, not an untouched holdout.

## Authorized data

Use only `G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv`, SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`, 233,760 rows, last candle open `2026-08-31T23:45:00Z`. Verify digest, row count, start/end timestamps, 15-minute continuity, aligned UTC, uniqueness/order, finite positive OHLC and valid high/low bounds. Never repair or fill. Do not open or otherwise inspect the September 2026 onward reserved extension. Exclude funding, mark/index/premium, frozen signals, and all simulator or portfolio outputs.

## Origins, targets, and folds

Use daily origins at the completed 23:45 UTC candle; features become available at 00:00 UTC. Future returns begin with the next close-to-close return. Evaluate horizons 1d, 3d, and 7d.

Primary target: future net-return direction `y_dir=1[F_H>0]`; `y_dir=0` when `F_H<0`; exact zero is excluded and counted. Secondary structural target: future path efficiency `FE_H=abs(F_H)/sum(abs(r_future))`, zero for a zero denominator. Fit a separate median cutoff from eligible training targets in each fold/horizon and classify `persistent` iff `FE_H >= median_train(FE_H)`. This is an operational path-consistency label, not ground truth.

Use the already established expanding folds: train origins 2020–2022, test 2023; train through 2023, test 2024; train through 2024, test 2025; train through 2025, test 2026 through the last target-complete origin. Training target windows must end strictly before the first test origin. Fit scalers, labels/cutoffs, and coefficients on training data only. No shuffling. Later folds may incorporate earlier observations as they become historically available.

## Causal feature families

All inputs below use completed 15-minute candles through the origin. Derive returns `r_t=ln(C_t/C_(t-1))`.

### Momentum (M)

Use existing `MomentumEstimator` measurements at 1d, 3d, 7d, 14d, and 30d: cumulative return `R_L`, volatility-normalized return `Z_L=R_L/sqrt(sum(r²))` (zero if scale is zero), directional efficiency `E_7`, directional persistence `P_7`, acceleration `A_(1d,7d)`, and multi-timeframe agreement against 7d. This fixed family reuses the established measurement definitions; no tuning.

### Volatility (V)

Use trailing RMS per return over 1d, 7d, and 30d; fixed EWMA variance with `lambda=.94` over all returns through origin; `log(RMS_1d/RMS_7d)` and `log(RMS_7d/RMS_30d)` expansion ratios (zero only when both numerator and denominator are zero; otherwise floor denominator at `1e-12`); and change `log(RMS_1d/RMS_7d) - log(RMS_7d/RMS_30d)`. EWMA is a causal context measurement, not an asserted validated forecast. Do not use any frozen volatility candidate score or validation result as a feature.

### Market structure (S)

For trailing 7d and 30d completed candles, calculate close location in the inclusive high-low range `(C_t-low_L)/(high_L-low_L)` (0.5 for zero range); signed displacement from trailing high and low divided by `C_t`; 1d range divided by trailing 7d average per-candle range; and close-to-close breakout indicators `C_t > high_(prior 7d)` and `C_t < low_(prior 7d)`, with the current candle excluded from those prior extremes. Also calculate failed-breakout indicators: the prior candle closed beyond the prior 7d extreme and the current close returned inside the current 7d range. All ratios use fixed `1e-12` denominator floors where needed. These are geometric descriptions, not labels of true breakouts.

## Frozen candidates

Use one binary logistic implementation for comparable model rows, with train-fold population standardization, zero initialization, learning rate 0.05, L2 0.1 excluding intercept, max 1,000 full-batch iterations, tolerance `1e-6`, threshold 0.5. Declare an unavailable fit if either training class has fewer than 50 examples. No hyperparameter search.

For each task and horizon compare:

1. Fold training prevalence probability and majority-class prediction.
2. Direction persistence: trailing `R_H` sign for direction; trailing `E_H` above training median for persistence.
3. M-only, V-only, and S-only logistic models.
4. Pairwise M+V, M+S, V+S logistic models.
5. Full M+V+S logistic model.

All feature columns within a family are included as listed above. The primary complementarity comparisons are M+V versus M-only, M+S versus M-only, and M+V+S versus the strongest single-family model, determined only from each fold’s training portion. Pairwise/full scores are not selected or retuned from test outcomes. Report ablations and coefficient/scaler provenance.

## Evaluation and uncertainty

Report per fold and pooled out-of-fold: support/prevalence, confusion matrix, accuracy, balanced accuracy, per-class precision/recall, macro-F1, Brier, log loss, 10-bin equal-width ECE, and fold-level ROC-AUC only when each class has at least 100 cases. Do not pool AUC across separately fitted folds. Keep abstentions explicit. Report probability bins and calibration; no calibration claim from hard-label baselines.

For each primary comparison, report paired differences in balanced accuracy, macro-F1, and Brier (orient Brier so positive means the candidate is better). Use circular moving-block bootstrap of paired daily origins, block length 14, 1,000 replicates, seed `20261224`, sampled separately within each chronological fold. Apply Holm correction within each horizon and metric across the three primary complementarity comparisons. Report raw and corrected intervals / p-values; these are approximate and dependence-aware, not independent-sample tests. Also report outcomes by descriptive trailing 30d conditions (bull/bear/range/mixed) and training-fold-cutoff one-day volatility strata (low/normal/high), with empty groups explicit and `n<100` marked inconclusive.

Descriptive conditions use origin-time `Z_30`, `E_30`: bull if `Z_30>=0.5 and E_30>=0.2`, bear if `Z_30<=-0.5 and E_30>=0.2`, range if `abs(Z_30)<=0.5 and E_30<=0.2`, otherwise mixed. Volatility cutoffs are training-fold q10/q90 of trailing 1d RMS. These are retrospective strata only; they are not Athena regime-detector outputs or future-informed labels.

## Leakage and reproducibility checks

Persist every forecast origin/availability, target-end timestamp, target, features, family/model, fold, training counts, fit parameters, and condition. Test that future-candle mutation cannot change origin features; targets begin at origin+1; the full target ends before test for training rows; no reserved file path is accepted; and repeated fitting/output is deterministic. Record source, method, runner, and output SHA-256 with canonical LF text hashing. Preserve previous experiment artifacts and frozen data untouched.

## Decision rule

Call the result **not ready** unless a predeclared multi-family candidate demonstrates meaningful incremental improvement over both base-rate and strongest individual/simple baselines on at least two horizons, with paired Holm-adjusted uncertainty excluding no meaningful gain, stable chronological fold behavior, no material class-specific collapse, and adequate condition support. A positive result would at most be **research-ready** because all eligible history has prior exposure. There is no production or strategy-selection authorization in this milestone.
