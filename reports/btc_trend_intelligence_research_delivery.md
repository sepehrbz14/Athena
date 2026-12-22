# BTC Trend Intelligence Research and Calibration

## Decision

**Readiness: Not ready.** The current detector produced no bull or bear outputs in the chronological validation sample and labeled 89.1% of origins as transition. A transparent predictive baseline comparison produced mixed results: the logistic candidate improved macro-F1 over the base-rate comparator at 3-day and 7-day horizons, but not accuracy, balanced accuracy, or Brier score; its macro-F1 remained below the trailing-momentum hard-label baseline at every horizon. The evidence does not meet the predeclared requirement for consistent improvement over both baselines.

No state balancing or post-validation threshold recalibration was performed. The moving-average descriptive candidate emits broader states, but no objective contemporaneous ground truth exists to establish that those states are correct. Alternative rules remain research candidates only. No classification result is a profitability claim.

## Data and method

Research used only the official Binance USD-M BTCUSDT perpetual 15-minute development candles, 233,760 rows from 2020-01-01 00:00 UTC through 2026-08-31 23:45 UTC. Source SHA-256: `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`. September 2026 onward was not accessed or used. Existing source files and frozen research artifacts were not modified.

The 70/30 chronological candle boundary is row 163,632, at 2024-08-31 12:00 UTC. There are 1,674 development and 731 validation daily origins; the first validation origin is 2024-08-31 23:45 UTC and features are available at 2024-09-01 00:00 UTC. Features use completed candles at or before each origin. Targets begin with the next return after the origin close. Development targets touching validation were purged.

The [preregistered methodology](btc_trend_research_methodology.md) separates trend description from future directional-persistence prediction. It specifies trailing multi-horizon returns, realized scale, efficiency, normalized direction, moving-average spread, persistence, fixed operational target labels at 1d/3d/7d, transparent baselines, and paired 14-origin circular block bootstrap uncertainty. Operational labels are not objective market truth.

## Results

Validation classification metrics (future labels are defined by cumulative return divided by future quadratic variation; cutoffs are ±0.5):

| Horizon | Comparator | n | Accuracy | Balanced accuracy | Macro-F1 | Brier | Log loss | ECE |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1d | Base-rate | 730 | 0.403 | 0.333 | 0.191 | 0.6602 | 1.0892 | 0.017 |
| 1d | Trailing momentum | 730 | 0.336 | 0.327 | 0.327 | n/a | n/a | n/a |
| 1d | Logistic | 730 | 0.403 | 0.333 | 0.191 | 0.6617 | 1.0914 | 0.043 |
| 3d | Base-rate | 728 | 0.393 | 0.333 | 0.188 | 0.6610 | 1.0903 | 0.004 |
| 3d | Trailing momentum | 728 | 0.305 | 0.299 | 0.299 | n/a | n/a | n/a |
| 3d | Logistic | 728 | 0.382 | 0.330 | 0.224 | 0.6634 | 1.0939 | 0.021 |
| 7d | Base-rate | 724 | 0.413 | 0.333 | 0.195 | 0.6571 | 1.0847 | 0.004 |
| 7d | Trailing momentum | 724 | 0.340 | 0.327 | 0.327 | n/a | n/a | n/a |
| 7d | Logistic | 724 | 0.370 | 0.316 | 0.254 | 0.6570 | 1.0832 | 0.030 |

The momentum comparator is a hard-label baseline and was not calibrated into probabilities; probability metrics are therefore unavailable for it. Logistic-minus-base-rate Brier differences and 95% block-bootstrap intervals were: 1d `+0.0016 [-0.0016, 0.0048]`, 3d `+0.0024 [-0.0058, 0.0094]`, 7d `-0.0000 [-0.0132, 0.0135]`. Each interval includes zero. Logistic macro-F1 gains over base rate at 3d and 7d had positive paired intervals, but those narrower gains coexist with lower accuracy/balanced accuracy and no consistent Brier improvement. Against trailing momentum, logistic macro-F1 was lower at every horizon; balanced-accuracy differences were inconclusive.

The current detector’s validation outputs were bull 0, bear 0, sideways 80, transition 651 (731 origins total). At threshold scales 0.8, 1.0, and 1.2, bull/bear/sideways/transition counts were respectively `6/0/56/669`, `0/0/80/651`, and `0/0/104/627`. The deterioration sample was empty because there were no directional detector states. These sensitivity diagnostics do not justify selecting a new threshold.

Condition analysis uses a separate causal descriptive label built from trailing 30-day normalized return and efficiency; it is not the Athena detector output or ground truth. Volatility conditions use development-fitted trailing 1-day RMS quantiles. Both are available at forecast origin. `condition_metrics.csv` includes explicit zero-count groups; high-volatility validation subsets are small and inconclusive.

## Component and limitations

The implemented [`TrendDetector`](../crypto_bot/intelligence/trend.py) is an interpretable, deterministic, stateless point-in-time descriptor. It reports bull, bear, sideways, or transition plus trend-strength, persistence, deterioration, and explicitly heuristic (uncalibrated) uncertainty. It rejects insufficient, invalid, non-UTC, unordered, duplicate, or discontinuous candle input. It has no connection to strategy selection, allocation, portfolio simulation, or execution.

The reported experiment is one validation period from the development dataset, not independent validation. Future labels are operational definitions. Trend descriptions have no adjudicated ground truth. Overlapping future horizons make uncertainty intervals approximate; the 14-origin/500-replicate circular moving-block bootstrap is dependence-aware but not an independent-sample test. High-volatility groups are too small for strong conclusions. The results establish neither broad generalization nor trading value.

## Reproducibility and artifacts

- [Generated research report](btc_trend_research_20261222/research_report.md)
- [Source/configuration/output manifest](btc_trend_research_20261222/manifest.json)
- [Daily causal states and features](btc_trend_research_20261222/descriptive_states.csv)
- [State frequencies, persistence, and transitions](btc_trend_research_20261222/descriptive_diagnostics.csv)
- [Threshold sensitivity](btc_trend_research_20261222/threshold_sensitivity.csv)
- [Daily validation forecasts](btc_trend_research_20261222/predictions.csv)
- [Overall, year, and condition metrics](btc_trend_research_20261222/prediction_metrics.csv), [yearly_metrics.csv](btc_trend_research_20261222/yearly_metrics.csv), and [condition_metrics.csv](btc_trend_research_20261222/condition_metrics.csv)
- [Paired uncertainty intervals](btc_trend_research_20261222/uncertainty.csv)
- [Deterioration/reversal support](btc_trend_research_20261222/deterioration_metrics.csv)

Reproduce from the repository root with:

```powershell
python -m tools.run_btc_trend_research --input "G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv" --output reports/btc_trend_research_20261222
```

The runner accepts only the pinned source hash and row count, validates candle continuity and OHLCV, refuses to overwrite an existing output package, and records source, code, configuration, split, and output hashes. Output text files use explicit LF serialization so commitments are stable on Ubuntu and Windows.

## Verification

- Focused BTC trend suite: **11 passed**.
- Full local suite: **228 passed** using `python -m unittest discover -s tests -v` on Python 3.13. Local execution used a same-volume temporary directory and removed only the malformed inherited `GIT_CONFIG_*` override group from the test process; production subprocess behavior was not changed.
- Hosted GitHub Actions run [#148](https://github.com/sepehrbz14/Athena/actions/runs/51130878376), commit `48d55ddfe7efff525d80ddbc15d40db89cb5f118`: Ubuntu Python 3.13 **passed**; Windows Python 3.13 **passed**. Both completed the full test suite and synthetic acceptance artifact upload.
- Hosted GitHub Actions run [#149](https://github.com/sepehrbz14/Athena/actions/runs/51131575095), delivery commit `b1fa8cd2777b0bd5856999786f098b52355b53c9`: Ubuntu Python 3.13 **passed**; Windows Python 3.13 **passed**. The report-only delivery commit also ran the complete suite and artifact upload on both platforms.

The first hosted run found platform newline conversion invalidating manifest hashes. Explicit LF output and `.gitattributes` fixed that reporting issue; the regression test now checks both LF serialization and every artifact hash across platforms.

## Boundaries

No reserved September 2026 onward validation data, prospective holdout, frozen volatility experiment, M0–M4 protocol, strategy evaluation, portfolio profitability evaluation, exchange connection, paper trading, or live execution was used or changed.
