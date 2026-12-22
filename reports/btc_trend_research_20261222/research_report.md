# BTC Trend Intelligence Research and Calibration

## Scope and reproducibility

Source: 233,760 official Binance USD-M BTCUSDT 15m candles, SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`, ending 2026-08-31 23:45 UTC. No September 2026 onward data was accessed. The source remains separate and unchanged. The 70/30 chronological candle split uses row index `163632` at `2024-08-31T12:00:00+00:00`. There are 1674 development and 731 validation daily origins; first validation origin is `2024-08-31T23:45:00+00:00` and its features are available at `2024-09-01T00:00:00+00:00`. Development examples whose targets touch validation were purged.

The report tables are generated from the adjacent CSV artifacts; `manifest.json` hashes every output and records the exact source, configuration, and code hashes.

## Prediction results

Targets are future bull/bear/sideways operational labels from horizon return divided by future quadratic variation (cutoffs +/-0.5). These labels are not objective ground truth. At an origin, features use completed candles through 23:45 UTC and become available at midnight; target returns begin after that close. The validation metrics below are classification scores, not trading results. The trailing-momentum comparator is a hard-label baseline; its Brier, log loss, and ECE are unavailable because no development-fitted probability calibration was specified.

| Horizon | Model | n | Accuracy | Balanced accuracy | Macro-F1 | Brier | Log loss | ECE |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1d | base_rate | 730 | 0.403 | 0.333 | 0.191 | 0.6602 | 1.0892 | 0.017 |
| 1d | trailing_momentum | 730 | 0.336 | 0.327 | 0.327 | n/a | n/a | n/a |
| 1d | multinomial_logistic | 730 | 0.403 | 0.333 | 0.191 | 0.6617 | 1.0914 | 0.043 |
| 3d | base_rate | 728 | 0.393 | 0.333 | 0.188 | 0.6610 | 1.0903 | 0.004 |
| 3d | trailing_momentum | 728 | 0.305 | 0.299 | 0.299 | n/a | n/a | n/a |
| 3d | multinomial_logistic | 728 | 0.382 | 0.330 | 0.224 | 0.6634 | 1.0939 | 0.021 |
| 7d | base_rate | 724 | 0.413 | 0.333 | 0.195 | 0.6571 | 1.0847 | 0.004 |
| 7d | trailing_momentum | 724 | 0.340 | 0.327 | 0.327 | n/a | n/a | n/a |
| 7d | multinomial_logistic | 724 | 0.370 | 0.316 | 0.254 | 0.6570 | 1.0832 | 0.030 |

## Descriptive candidates

Current detector validation state counts: bull=0 (0.0%), bear=0 (0.0%), sideways=80 (10.9%), transition=651 (89.1%). At the frozen thresholds, transition is 89.1%; there are no bull or bear outputs. Its deterioration/reversal sample is therefore empty at all three horizons.

Threshold sensitivity (validation, 731 origins): scale 0.8 gives bull/bear/sideways/transition = 6/0/56/669; scale 1.0 gives 0/0/80/651; scale 1.2 gives 0/0/104/627. These are sensitivity diagnostics, not grounds for recalibration. Full state durations and candidate frequencies are in `descriptive_diagnostics.csv`; all daily outputs are in `descriptive_states.csv`.

`condition_metrics.csv` stratifies forecasts by a separate trailing 30-day descriptive label (normalized return plus efficiency), and by development-fitted 1-day realized-volatility cutoffs. The labels are available at the forecast origin and are not Athena detector outputs, future labels, or ground truth. Empty bull/bear condition groups are explicit with n=0 and unavailable metrics. High-volatility validation counts are small and should not be interpreted as reliable subgroup evidence. Yearly results and subgroup counts are in `yearly_metrics.csv` and `condition_metrics.csv`.

## Interpretation

The existing multi-horizon rule detector does not establish useful trend description in this sample: it emits no bull/bear validation states and about nine-tenths transition. Its rule-state frequencies, persistence, and transitions are diagnostics only; there are no objective contemporaneous trend labels to score. The moving-average descriptive rule provides broader states, but these operational partitions are also not ground truth.

For predictive labels, comparisons are mixed rather than a consistent win. Versus the base-rate baseline, logistic macro-F1 improves at 3d and 7d, but its Brier differences are near zero and all paired 14-origin block-bootstrap intervals include zero: 1d [-0.0016, 0.0048]; 3d [-0.0058, 0.0094]; 7d [-0.0132, 0.0135]. But logistic accuracy is not better than base rate at any horizon, and its balanced accuracy is unchanged at 1d then lower at 3d and 7d. Logistic vs base-rate macro-F1 block-bootstrap intervals are positive at 3d and 7d, so this narrower improvement is reported rather than dismissed. Versus trailing momentum, logistic macro-F1 is lower at all horizons; paired balanced-accuracy intervals include zero. Logistic predicts sideways for 730/730, 661/728, and 584/724 predictions at 1d/3d/7d. The momentum comparator is hard-label only; no probability-score comparison is valid. These are one chronological split results, with overlapping targets and approximate 14-origin/500-replicate circular moving-block bootstrap intervals; high-volatility condition samples are too small for strong conclusions. No universal trend ground truth exists, and all operational labels depend on declared choices.

## Readiness decision

**Not ready.** The current component fails descriptive coverage (zero directional validation states, approximately 89% transition at frozen thresholds). The logistic model shows a limited macro-F1 improvement over base rate at 3d/7d, but not accuracy, balanced accuracy, or Brier; versus the trailing-momentum comparator its macro-F1 is worse at every horizon and balanced-accuracy comparisons are inconclusive. It therefore fails the predeclared requirement for consistent improvement over both transparent baselines. The alternative descriptive rules remain research candidates only. Threshold balancing is not justified by these data. Further work should first define external, independently adjudicated trend-event references or test whether the existing operational labels answer a decision-relevant research question, then validate across an authorized independent period. This is not a trading-performance conclusion.

## Reproduction

From the repository root, run: `python -m tools.run_btc_trend_research --input "G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv" --output reports/btc_trend_research_20261222`. The runner rejects any source whose hash, row count, or last candle differs from the frozen development file, rejects non-contiguous/invalid candles, and refuses to overwrite an existing output package. `manifest.json` records config, source and code hashes, output SHA-256 hashes, split, and the explicit reserved-data boundary.

No classification or predictive score is evidence of profitability. The component has no strategy-selection, simulator, or execution authority.
