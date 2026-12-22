# BTC Volatility Forecasting Research and Calibration

Input candles: `233,760` Binance USD-M BTCUSDT 15m; SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`. All artifact hashes and exact configuration are in `manifest.json`.

Chronological 70/30 split: index 163,632, validation starts 2024-08-31T12:00:00+00:00; 723 daily validation origins. Each feature is available at the completed candle close (`available_at`). The forecast target begins with the next 15m close-to-close return and spans the stated horizon. Development targets ending across the split are purged.

Models: EWMA (lambda .94), sensitivity EWMA (.90/.97), rolling 1d variance, naive same-horizon historical variance, and direct HAR-RV OLS per horizon fitted on development only. No detector states, funding, mark/index/premium data, holdout, simulator, or profitability outcomes are used.

## Overall validation scores

QLIKE and variance RMSE/MAE: lower is better. Forecast/realized variance ratio near 1 indicates average calibration.

| Horizon min | Estimator | n | QLIKE (95% block CI) | RMSE variance | MAE variance | Forecast/realized |
|---:|---|---:|---:|---:|---:|---:|
| 60 | ewma | 723 | 0.763 [0.601, 0.945] | 0.0001224582 | 2.590654e-05 | 2.906 |
| 60 | ewma_090 | 723 | 0.749 [0.595, 0.926] | 0.0001234091 | 2.489357e-05 | 2.445 |
| 60 | ewma_097 | 723 | 0.822 [0.657, 1.001] | 0.0001222392 | 2.690741e-05 | 3.333 |
| 60 | rolling_1d | 723 | 0.982 [0.796, 1.209] | 0.0001237778 | 2.697654e-05 | 3.250 |
| 60 | naive_same_horizon | 723 | 2.048 [1.591, 2.625] | 0.0001193578 | 2.420397e-05 | 1.698 |
| 60 | har_rv | 723 | 1.104 [0.891, 1.345] | 0.0001263605 | 2.295661e-05 | 2.221 |
| 240 | ewma | 723 | 0.466 [0.390, 0.553] | 0.0001975984 | 7.57329e-05 | 1.831 |
| 240 | ewma_090 | 723 | 0.480 [0.404, 0.566] | 0.0002110422 | 7.338853e-05 | 1.565 |
| 240 | ewma_097 | 723 | 0.490 [0.410, 0.580] | 0.0001864468 | 7.701121e-05 | 2.059 |
| 240 | rolling_1d | 723 | 0.595 [0.494, 0.717] | 0.0001888748 | 7.583663e-05 | 1.999 |
| 240 | naive_same_horizon | 723 | 0.602 [0.496, 0.720] | 0.0002329471 | 7.972714e-05 | 1.508 |
| 240 | har_rv | 723 | 0.601 [0.502, 0.711] | 0.000192754 | 6.103758e-05 | 1.379 |
| 1440 | ewma | 723 | 0.450 [0.397, 0.506] | 0.0008112976 | 0.0003717765 | 1.459 |
| 1440 | ewma_090 | 723 | 0.556 [0.482, 0.643] | 0.0009346141 | 0.0003816357 | 1.255 |
| 1440 | ewma_097 | 723 | 0.380 [0.339, 0.423] | 0.0006756249 | 0.0003643236 | 1.617 |
| 1440 | rolling_1d | 723 | 0.468 [0.414, 0.530] | 0.0006419926 | 0.0003627925 | 1.562 |
| 1440 | naive_same_horizon | 723 | 0.468 [0.414, 0.530] | 0.0006419926 | 0.0003627925 | 1.562 |
| 1440 | har_rv | 723 | 0.291 [0.252, 0.328] | 0.0005459128 | 0.0002991997 | 1.455 |
| 10080 | ewma | 723 | 0.814 [0.612, 1.076] | 0.005834342 | 0.002726037 | 1.133 |
| 10080 | ewma_090 | 723 | 1.060 [0.804, 1.388] | 0.006766921 | 0.002912995 | 1.043 |
| 10080 | ewma_097 | 723 | 0.553 [0.412, 0.731] | 0.004667626 | 0.00251804 | 1.172 |
| 10080 | rolling_1d | 723 | 0.676 [0.497, 0.892] | 0.004068381 | 0.002392829 | 1.090 |
| 10080 | naive_same_horizon | 723 | 0.198 [0.135, 0.266] | 0.003147888 | 0.001992696 | 1.160 |
| 10080 | har_rv | 723 | 0.143 [0.109, 0.175] | 0.002569013 | 0.001786006 | 1.317 |

## Condition stratification

Condition is a descriptive label from trailing 1-day RV compared with development q10/q90, known at origin; it is not ground truth or a detector output. High condition has only 14 validation origins at each horizon, so intervals are unavailable for it under the minimum-sample rule. Full metrics and empty groups are present in manifest.

| Horizon min | Condition | Estimator | n | QLIKE | Forecast/realized |
|---:|---|---|---:|---:|---:|
| 60 | low | ewma | 116 | 1.370 | 1.807 |
| 60 | low | ewma_090 | 116 | 1.403 | 1.681 |
| 60 | low | ewma_097 | 116 | 1.366 | 2.250 |
| 60 | low | rolling_1d | 116 | 1.617 | 1.985 |
| 60 | low | naive_same_horizon | 116 | 3.401 | 1.550 |
| 60 | low | har_rv | 116 | 1.602 | 2.080 |
| 60 | normal | ewma | 593 | 0.634 | 3.056 |
| 60 | normal | ewma_090 | 593 | 0.613 | 2.516 |
| 60 | normal | ewma_097 | 593 | 0.705 | 3.503 |
| 60 | normal | rolling_1d | 593 | 0.846 | 3.458 |
| 60 | normal | naive_same_horizon | 593 | 1.812 | 1.677 |
| 60 | normal | har_rv | 593 | 0.977 | 2.247 |
| 60 | high | ewma | 14 | 1.179 | 5.676 |
| 60 | high | ewma_090 | 14 | 1.104 | 5.766 |
| 60 | high | ewma_097 | 14 | 1.273 | 5.105 |
| 60 | high | rolling_1d | 14 | 1.481 | 4.927 |
| 60 | high | naive_same_horizon | 14 | 0.862 | 3.807 |
| 60 | high | har_rv | 14 | 2.370 | 2.286 |
| 240 | low | ewma | 116 | 0.964 | 1.070 |
| 240 | low | ewma_090 | 116 | 0.978 | 1.014 |
| 240 | low | ewma_097 | 116 | 0.982 | 1.282 |
| 240 | low | rolling_1d | 116 | 1.350 | 1.140 |
| 240 | low | naive_same_horizon | 116 | 1.047 | 1.033 |
| 240 | low | har_rv | 116 | 1.145 | 1.327 |
| 240 | normal | ewma | 593 | 0.367 | 1.941 |
| 240 | normal | ewma_090 | 593 | 0.382 | 1.631 |
| 240 | normal | ewma_097 | 593 | 0.391 | 2.181 |
| 240 | normal | rolling_1d | 593 | 0.446 | 2.135 |
| 240 | normal | naive_same_horizon | 593 | 0.514 | 1.554 |
| 240 | normal | har_rv | 593 | 0.488 | 1.388 |
| 240 | high | ewma | 14 | 0.550 | 3.473 |
| 240 | high | ewma_090 | 14 | 0.500 | 3.351 |
| 240 | high | ewma_097 | 14 | 0.593 | 3.342 |
| 240 | high | rolling_1d | 14 | 0.675 | 3.364 |
| 240 | high | naive_same_horizon | 14 | 0.636 | 3.510 |
| 240 | high | har_rv | 14 | 0.854 | 1.417 |
| 1440 | low | ewma | 116 | 1.021 | 0.601 |
| 1440 | low | ewma_090 | 116 | 1.201 | 0.576 |
| 1440 | low | ewma_097 | 116 | 0.760 | 0.697 |
| 1440 | low | rolling_1d | 116 | 1.142 | 0.629 |
| 1440 | low | naive_same_horizon | 116 | 1.142 | 0.629 |
| 1440 | low | har_rv | 116 | 0.306 | 1.210 |
| 1440 | normal | ewma | 593 | 0.337 | 1.563 |
| 1440 | normal | ewma_090 | 593 | 0.431 | 1.319 |
| 1440 | normal | ewma_097 | 593 | 0.302 | 1.744 |
| 1440 | normal | rolling_1d | 593 | 0.334 | 1.692 |
| 1440 | normal | naive_same_horizon | 593 | 0.334 | 1.692 |
| 1440 | normal | har_rv | 593 | 0.289 | 1.497 |
| 1440 | high | ewma | 14 | 0.521 | 4.177 |
| 1440 | high | ewma_090 | 14 | 0.485 | 4.184 |
| 1440 | high | ewma_097 | 14 | 0.538 | 3.876 |
| 1440 | high | rolling_1d | 14 | 0.553 | 3.795 |
| 1440 | high | naive_same_horizon | 14 | 0.553 | 3.795 |
| 1440 | high | har_rv | 14 | 0.256 | 1.704 |
| 10080 | low | ewma | 116 | 3.466 | 0.346 |
| 10080 | low | ewma_090 | 116 | 4.154 | 0.358 |
| 10080 | low | ewma_097 | 116 | 2.275 | 0.353 |
| 10080 | low | rolling_1d | 116 | 2.999 | 0.298 |
| 10080 | low | naive_same_horizon | 116 | 0.298 | 1.030 |
| 10080 | low | har_rv | 116 | 0.197 | 1.052 |
| 10080 | normal | ewma | 593 | 0.300 | 1.206 |
| 10080 | normal | ewma_090 | 593 | 0.467 | 1.091 |
| 10080 | normal | ewma_097 | 593 | 0.216 | 1.264 |
| 10080 | normal | rolling_1d | 593 | 0.225 | 1.186 |
| 10080 | normal | naive_same_horizon | 593 | 0.181 | 1.179 |
| 10080 | normal | har_rv | 593 | 0.133 | 1.368 |
| 10080 | high | ewma | 14 | 0.573 | 4.573 |
| 10080 | high | ewma_090 | 14 | 0.586 | 4.697 |
| 10080 | high | ewma_097 | 14 | 0.557 | 4.057 |
| 10080 | high | rolling_1d | 14 | 0.519 | 3.595 |
| 10080 | high | naive_same_horizon | 14 | 0.102 | 1.425 |
| 10080 | high | har_rv | 14 | 0.099 | 1.378 |

## Interpretation and readiness

EWMA performs best on QLIKE at 1h/4h; HAR-RV is best at 1d/7d on this single chronological split. The 7d HAR result is promising but cannot establish robustness: model selection and threshold/feature choices have not been independently replicated, validation windows overlap, and only 14 high-volatility origins limit condition-specific inference. Average calibration ratios show overforecasting at short/medium horizons (see table), despite relative error improvements. Sensitivity EWMA and by-year metrics are in the manifest.

Readiness: **research-only**. Do not feed forecasts into strategy selection yet. Require a second untouched chronological period, adequately sampled high-volatility evaluation, calibrated predictive intervals, and predeclared model selection before a controlled downstream experiment. Forecast performance does not imply trading profitability.

Reproduce with `python tools/run_btc_volatility_research.py --input <official-candle-csv> --output <new-directory>`. `forecasts.csv` and `manifest.json` are the source evidence; this report is generated from that manifest.
