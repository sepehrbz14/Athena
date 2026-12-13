# BTC intelligence foundation validation — generated report

Input SHA-256: `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`; 233,760 15m candles. Output hashes are recorded in `manifest.json`.

Chronological split: candle 163,632 (70% development); first validation origin 163,680. Origins daily after 672 bars. Forecast `available_at` is candle open + 15m; targets are next returns after that instant. Horizons: 60, 240, 1440, 10080 minutes.

Funding and mark/index/premium inputs are excluded. Funding `calc_time` is unverified; references contain documented gaps. No holdout or portfolio outcome was used.

## Regime diagnostics

Detector states: `{"down_trend": 0, "high_volatility": 114, "low_volatility": 0, "range": 0, "transition": 2287, "up_trend": 20}`; transition share 94.5%; daily detector-label changes 164; agreement with the separate causal statistical baseline 5.4% (not accuracy). There is no independent ground truth, so classification quality and calibration are not established.

### Condition labels are independent of detector states

Condition-stratified volatility rows do NOT group on the Athena detector output. They use a separate descriptive function over candles available at each forecast origin: high volatility if trailing 1-day per-bar RMS return is at least 0.004; otherwise range if trailing 7-day directional efficiency is below 0.15; otherwise bull if trailing 7-day return exceeds 4% and trailing 1-day return is positive; bear if it is below -4% and the 1-day return is negative; transition otherwise. These rules are causal and could technically be computed at decision time from completed candles, but are used only as retrospective research strata here—not as Athena's production regime state or strategy input. Thus 674 range condition observations do not conflict with zero detector `range` labels. They are separate classifications and neither is ground truth.

### Confidence threshold sensitivity

| Confidence threshold | Transition origins | Fraction |
|---:|---:|---:|
| 0.25 | 1390 | 57.4% |
| 0.35 | 2222 | 91.8% |
| 0.45 | 2287 | 94.5% |
| 0.60 | 2341 | 96.7% |
| 0.75 | 2367 | 97.8% |

### State durations

| State | Episodes | Median daily origins |
|---|---:|---:|
| up_trend | 20 | 1 |
| down_trend | 0 | n/a |
| range | 0 | n/a |
| high_volatility | 63 | 1 |
| low_volatility | 0 | n/a |
| transition | 82 | 14 |

## Validation volatility scores

Variance RMSE, MAE, QLIKE (lower is better). Exact values plus bootstrap intervals are in the manifest.

| Horizon min | Estimator | n | RMSE variance | MAE variance | QLIKE |
|---:|---|---:|---:|---:|---:|
| 60 | ewma | 723 | 0.00012245819 | 2.5906541e-05 | 0.762605 |
| 60 | rolling_1d | 723 | 0.00012377779 | 2.6976542e-05 | 0.982361 |
| 60 | naive_last_horizon | 723 | 0.00011935776 | 2.4203972e-05 | 2.048181 |
| 240 | ewma | 723 | 0.0001975984 | 7.5732899e-05 | 0.466023 |
| 240 | rolling_1d | 723 | 0.00018887475 | 7.5836631e-05 | 0.595124 |
| 240 | naive_last_horizon | 723 | 0.00023294706 | 7.9727141e-05 | 0.601718 |
| 1440 | ewma | 723 | 0.00081129755 | 0.00037177646 | 0.449995 |
| 1440 | rolling_1d | 723 | 0.00064199261 | 0.00036279248 | 0.467887 |
| 1440 | naive_last_horizon | 723 | 0.00064199261 | 0.00036279248 | 0.467887 |
| 10080 | ewma | 723 | 0.0058343423 | 0.0027260372 | 0.813582 |
| 10080 | rolling_1d | 723 | 0.0040683805 | 0.0023928292 | 0.675797 |
| 10080 | naive_last_horizon | 723 | 0.0031478882 | 0.0019926956 | 0.198309 |

## Condition-stratified results

The condition column uses the independent descriptive origin-time labels defined above, not detector predictions. Intervals use deterministic 7-origin circular moving-block bootstrap (300 draws); fewer than 14 observations yields unavailable uncertainty. Overlapping forecast windows remain dependent.

| Horizon | Condition | Estimator | n | RMSE | MAE | QLIKE | QLIKE 95% CI |
|---:|---|---|---:|---:|---:|---:|---|
| 60 | bull | ewma | 5 | 2.601239e-05 | 2.313453e-05 | 0.7815496 | n/a |
| 60 | bull | rolling_1d | 5 | 2.278426e-05 | 1.924992e-05 | 0.6768333 | n/a |
| 60 | bull | naive_last_horizon | 5 | 1.552197e-05 | 1.265381e-05 | 1.034373 | n/a |
| 60 | bear | ewma | 0 | n/a | n/a | n/a | n/a |
| 60 | bear | rolling_1d | 0 | n/a | n/a | n/a | n/a |
| 60 | bear | naive_last_horizon | 0 | n/a | n/a | n/a | n/a |
| 60 | range | ewma | 674 | 6.46314e-05 | 1.866955e-05 | 0.7579801 | [0.6203, 0.9707] |
| 60 | range | rolling_1d | 674 | 6.599497e-05 | 1.964999e-05 | 0.9814637 | [0.7887, 1.2231] |
| 60 | range | naive_last_horizon | 674 | 7.099865e-05 | 1.944319e-05 | 2.124741 | [1.6574, 2.6829] |
| 60 | high_volatility | ewma | 43 | 0.0004319577 | 0.00014015 | 0.8448458 | [0.5538, 1.1828] |
| 60 | high_volatility | rolling_1d | 43 | 0.0004350519 | 0.0001429188 | 1.034452 | [0.6655, 1.4862] |
| 60 | high_volatility | naive_last_horizon | 43 | 0.0004006199 | 0.0001006739 | 0.9990517 | [0.5150, 1.6485] |
| 60 | transition | ewma | 1 | 5.027565e-06 | 5.027565e-06 | 0.2484743 | n/a |
| 60 | transition | rolling_1d | 1 | 1.818757e-05 | 1.818757e-05 | 0.8747461 | n/a |
| 60 | transition | naive_last_horizon | 1 | 2.515472e-06 | 2.515472e-06 | 0.6283554 | n/a |
| 240 | bull | ewma | 5 | 0.0001059384 | 9.904573e-05 | 1.576904 | n/a |
| 240 | bull | rolling_1d | 5 | 8.53244e-05 | 8.350728e-05 | 1.398941 | n/a |
| 240 | bull | naive_last_horizon | 5 | 9.900326e-05 | 8.21672e-05 | 1.565892 | n/a |
| 240 | bear | ewma | 0 | n/a | n/a | n/a | n/a |
| 240 | bear | rolling_1d | 0 | n/a | n/a | n/a | n/a |
| 240 | bear | naive_last_horizon | 0 | n/a | n/a | n/a | n/a |
| 240 | range | ewma | 674 | 0.0001322049 | 5.888691e-05 | 0.4606476 | [0.3807, 0.5431] |
| 240 | range | rolling_1d | 674 | 0.000134562 | 5.97343e-05 | 0.5942245 | [0.5008, 0.6986] |
| 240 | range | naive_last_horizon | 674 | 0.0001351718 | 5.927678e-05 | 0.6008058 | [0.4869, 0.7209] |
| 240 | high_volatility | ewma | 43 | 0.0006174411 | 0.0003385082 | 0.4296157 | [0.3417, 0.5471] |
| 240 | high_volatility | rolling_1d | 43 | 0.0005612931 | 0.0003275526 | 0.5149798 | [0.4114, 0.6353] |
| 240 | high_volatility | naive_last_horizon | 43 | 0.0007904788 | 0.0004014205 | 0.5144983 | [0.3900, 0.6795] |
| 240 | transition | ewma | 1 | 1.403058e-05 | 1.403058e-05 | 0.1003255 | n/a |
| 240 | transition | rolling_1d | 1 | 6.667061e-05 | 6.667061e-05 | 0.6284844 | n/a |
| 240 | transition | naive_last_horizon | 1 | 1.825495e-05 | 1.825495e-05 | 0.1458275 | n/a |
| 1440 | bull | ewma | 5 | 0.0006845863 | 0.0005422532 | 1.022493 | n/a |
| 1440 | bull | rolling_1d | 5 | 0.0005068243 | 0.0004490224 | 0.7592695 | n/a |
| 1440 | bull | naive_last_horizon | 5 | 0.0005068243 | 0.0004490224 | 0.7592695 | n/a |
| 1440 | bear | ewma | 0 | n/a | n/a | n/a | n/a |
| 1440 | bear | rolling_1d | 0 | n/a | n/a | n/a | n/a |
| 1440 | bear | naive_last_horizon | 0 | n/a | n/a | n/a | n/a |
| 1440 | range | ewma | 674 | 0.0004905098 | 0.0003010464 | 0.454972 | [0.3971, 0.5153] |
| 1440 | range | rolling_1d | 674 | 0.0005030375 | 0.0003016336 | 0.475783 | [0.4183, 0.5371] |
| 1440 | range | naive_last_horizon | 674 | 0.0005030375 | 0.0003016336 | 0.475783 | [0.4183, 0.5371] |
| 1440 | high_volatility | ewma | 43 | 0.002690836 | 0.001465366 | 0.3113337 | [0.1889, 0.4479] |
| 1440 | high_volatility | rolling_1d | 43 | 0.00171266 | 0.001316373 | 0.3200051 | [0.2424, 0.4003] |
| 1440 | high_volatility | naive_last_horizon | 43 | 0.00171266 | 0.001316373 | 0.3200051 | [0.2424, 0.4003] |
| 1440 | transition | ewma | 1 | 0.0001671209 | 0.0001671209 | 0.1954351 | n/a |
| 1440 | transition | rolling_1d | 1 | 0.0001487193 | 0.0001487193 | 0.04767531 | n/a |
| 1440 | transition | naive_last_horizon | 1 | 0.0001487193 | 0.0001487193 | 0.04767531 | n/a |
| 10080 | bull | ewma | 5 | 0.00301687 | 0.002502945 | 1.774471 | n/a |
| 10080 | bull | rolling_1d | 5 | 0.002963822 | 0.002445908 | 1.765031 | n/a |
| 10080 | bull | naive_last_horizon | 5 | 0.003407942 | 0.003282098 | 0.8234442 | n/a |
| 10080 | bear | ewma | 0 | n/a | n/a | n/a | n/a |
| 10080 | bear | rolling_1d | 0 | n/a | n/a | n/a | n/a |
| 10080 | bear | naive_last_horizon | 0 | n/a | n/a | n/a | n/a |
| 10080 | range | ewma | 674 | 0.003250542 | 0.002133849 | 0.8346488 | [0.6244, 1.1163] |
| 10080 | range | rolling_1d | 674 | 0.002734061 | 0.001902151 | 0.6894593 | [0.5114, 0.9192] |
| 10080 | range | naive_last_horizon | 674 | 0.002948529 | 0.001842536 | 0.1941367 | [0.1366, 0.2697] |
| 10080 | high_volatility | ewma | 43 | 0.02013907 | 0.01205371 | 0.380628 | [0.2288, 0.5467] |
| 10080 | high_volatility | rolling_1d | 43 | 0.01265339 | 0.01012586 | 0.3506178 | [0.2637, 0.4392] |
| 10080 | high_volatility | naive_last_horizon | 43 | 0.005380216 | 0.004210407 | 0.1944186 | [0.1111, 0.2844] |
| 10080 | transition | ewma | 1 | 0.00188672 | 0.00188672 | 0.4271814 | n/a |
| 10080 | transition | rolling_1d | 1 | 0.0003241608 | 0.0003241608 | 0.003973815 | n/a |
| 10080 | transition | naive_last_horizon | 1 | 0.00139142 | 0.00139142 | 0.05209975 | n/a |

Regime readiness: **not ready for strategy selection**. The transition-heavy distribution and 5.37% agreement indicate the current thresholds/definitions need study, not automatic tuning. Baseline agreement is not predictive validity. Volatility readiness: baseline forecast skill is mixed by horizon and condition; use only as research context pending independent-sample inference and additional chronological periods.

Reproduce with `python tools/run_intelligence_validation.py --input <official-candle-csv> --output <new-output-directory>`. This report is emitted by that script from the same manifest and artifacts.
