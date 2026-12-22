# BTC Momentum Research and Calibration — Run Results

## Scope and reproducibility

- Source SHA-256: `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397` (233,760 candles; last open 2026-08-31T23:45:00+00:00).
- Methodology SHA-256: `7a1afc784789273eefb5dc509d69392ce296284bdf8928cfadd6241d682c76c3`; runner SHA-256: `f4d2ccd6d0eea505385fd58a50faa5a358dcd72fa03ac431bddb8215b7efbf48`.
- Forecast rows: 75,194. Folds: train <= 2022; test 2023; train <= 2023; test 2024; train <= 2024; test 2025; train <= 2025; test 2026.
- Origins are daily completed 23:45 UTC candle closes; features are available at 00:00 UTC. Future returns begin after the origin close.
- The run reads only the pinned development CSV ending 2026-08-31. It does not read the reserved September 2026 onward extension.
- This is prequential historical validation within previously examined development history, not independent/untouched evidence.

## Pooled out-of-fold results

Metrics below are computed from the exact rows in `forecasts.csv`; per-fold and condition rows are in `metrics.csv`.

| Task | Horizon | Candidate | N | Accuracy | Balanced accuracy | Macro-F1 | Brier | Log loss | ECE | AUC* |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| deterioration | 1d | base_rate | 789 | 0.7326 | 0.5000 | 0.4228 | 0.1961 | 0.5812 | 0.0048 | — |
| deterioration | 1d | short_long_disagreement | 789 | 0.4183 | 0.4931 | 0.4155 | — | — | — | — |
| deterioration | 1d | logistic_momentum | 789 | 0.7326 | 0.5000 | 0.4228 | 0.1939 | 0.5763 | 0.0185 | — |
| deterioration | 3d | base_rate | 789 | 0.7288 | 0.5000 | 0.4216 | 0.1980 | 0.5854 | 0.0044 | — |
| deterioration | 3d | short_long_disagreement | 789 | 0.4170 | 0.4900 | 0.4145 | — | — | — | — |
| deterioration | 3d | logistic_momentum | 789 | 0.7288 | 0.5000 | 0.4216 | 0.1963 | 0.5813 | 0.0185 | — |
| deterioration | 7d | base_rate | 786 | 0.7468 | 0.5000 | 0.4275 | 0.1896 | 0.5672 | 0.0089 | — |
| deterioration | 7d | short_long_disagreement | 786 | 0.4262 | 0.5096 | 0.4223 | — | — | — | — |
| deterioration | 7d | logistic_momentum | 786 | 0.7468 | 0.5000 | 0.4275 | 0.1875 | 0.5618 | 0.0141 | — |
| direction | 1d | base_rate | 1338 | 0.5075 | 0.5000 | 0.3366 | 0.2500 | 0.6932 | 0.0055 | — |
| direction | 1d | matched_window_momentum | 1338 | 0.4828 | 0.4827 | 0.4827 | — | — | — | — |
| direction | 1d | fixed_multitimeframe_consensus | 1338 | 0.4798 | 0.4792 | 0.4786 | — | — | — | — |
| direction | 1d | lookback_14d_normalized_momentum_sign | 1338 | 0.5157 | 0.5148 | 0.5135 | — | — | — | — |
| direction | 1d | lookback_14d_sign_momentum | 1338 | 0.5157 | 0.5148 | 0.5135 | — | — | — | — |
| direction | 1d | lookback_1d_normalized_momentum_sign | 1338 | 0.4828 | 0.4827 | 0.4827 | — | — | — | — |
| direction | 1d | lookback_1d_sign_momentum | 1338 | 0.4828 | 0.4827 | 0.4827 | — | — | — | — |
| direction | 1d | lookback_30d_normalized_momentum_sign | 1338 | 0.5075 | 0.5063 | 0.5039 | — | — | — | — |
| direction | 1d | lookback_30d_sign_momentum | 1338 | 0.5075 | 0.5063 | 0.5039 | — | — | — | — |
| direction | 1d | lookback_3d_normalized_momentum_sign | 1338 | 0.4836 | 0.4830 | 0.4824 | — | — | — | — |
| direction | 1d | lookback_3d_sign_momentum | 1338 | 0.4836 | 0.4830 | 0.4824 | — | — | — | — |
| direction | 1d | lookback_7d_normalized_momentum_sign | 1338 | 0.4783 | 0.4777 | 0.4771 | — | — | — | — |
| direction | 1d | lookback_7d_sign_momentum | 1338 | 0.4783 | 0.4777 | 0.4771 | — | — | — | — |
| direction | 1d | logistic_momentum | 1338 | 0.5052 | 0.5033 | 0.4955 | 0.2507 | 0.6946 | 0.0269 | — |
| direction | 3d | base_rate | 1336 | 0.5397 | 0.5000 | 0.3505 | 0.2485 | 0.6902 | 0.0033 | — |
| direction | 3d | matched_window_momentum | 1336 | 0.4888 | 0.4855 | 0.4855 | — | — | — | — |
| direction | 3d | fixed_multitimeframe_consensus | 1336 | 0.4843 | 0.4810 | 0.4810 | — | — | — | — |
| direction | 3d | lookback_14d_normalized_momentum_sign | 1336 | 0.4955 | 0.4908 | 0.4905 | — | — | — | — |
| direction | 3d | lookback_14d_sign_momentum | 1336 | 0.4955 | 0.4908 | 0.4905 | — | — | — | — |
| direction | 3d | lookback_1d_normalized_momentum_sign | 1336 | 0.4768 | 0.4761 | 0.4756 | — | — | — | — |
| direction | 3d | lookback_1d_sign_momentum | 1336 | 0.4768 | 0.4761 | 0.4756 | — | — | — | — |
| direction | 3d | lookback_30d_normalized_momentum_sign | 1336 | 0.4963 | 0.4901 | 0.4894 | — | — | — | — |
| direction | 3d | lookback_30d_sign_momentum | 1336 | 0.4963 | 0.4901 | 0.4894 | — | — | — | — |
| direction | 3d | lookback_3d_normalized_momentum_sign | 1336 | 0.4888 | 0.4855 | 0.4855 | — | — | — | — |
| direction | 3d | lookback_3d_sign_momentum | 1336 | 0.4888 | 0.4855 | 0.4855 | — | — | — | — |
| direction | 3d | lookback_7d_normalized_momentum_sign | 1336 | 0.4843 | 0.4810 | 0.4810 | — | — | — | — |
| direction | 3d | lookback_7d_sign_momentum | 1336 | 0.4843 | 0.4810 | 0.4810 | — | — | — | — |
| direction | 3d | logistic_momentum | 1336 | 0.5329 | 0.5037 | 0.4393 | 0.2481 | 0.6893 | 0.0086 | — |
| direction | 7d | base_rate | 1332 | 0.5398 | 0.5000 | 0.3506 | 0.2488 | 0.6908 | 0.0062 | — |
| direction | 7d | matched_window_momentum | 1332 | 0.4895 | 0.4862 | 0.4862 | — | — | — | — |
| direction | 7d | fixed_multitimeframe_consensus | 1332 | 0.4790 | 0.4757 | 0.4757 | — | — | — | — |
| direction | 7d | lookback_14d_normalized_momentum_sign | 1332 | 0.5075 | 0.5029 | 0.5028 | — | — | — | — |
| direction | 7d | lookback_14d_sign_momentum | 1332 | 0.5075 | 0.5029 | 0.5028 | — | — | — | — |
| direction | 7d | lookback_1d_normalized_momentum_sign | 1332 | 0.4752 | 0.4745 | 0.4740 | — | — | — | — |
| direction | 7d | lookback_1d_sign_momentum | 1332 | 0.4752 | 0.4745 | 0.4740 | — | — | — | — |
| direction | 7d | lookback_30d_normalized_momentum_sign | 1332 | 0.5143 | 0.5083 | 0.5078 | — | — | — | — |
| direction | 7d | lookback_30d_sign_momentum | 1332 | 0.5143 | 0.5083 | 0.5078 | — | — | — | — |
| direction | 7d | lookback_3d_normalized_momentum_sign | 1332 | 0.4910 | 0.4877 | 0.4877 | — | — | — | — |
| direction | 7d | lookback_3d_sign_momentum | 1332 | 0.4910 | 0.4877 | 0.4877 | — | — | — | — |
| direction | 7d | lookback_7d_normalized_momentum_sign | 1332 | 0.4895 | 0.4862 | 0.4862 | — | — | — | — |
| direction | 7d | lookback_7d_sign_momentum | 1332 | 0.4895 | 0.4862 | 0.4862 | — | — | — | — |
| direction | 7d | logistic_momentum | 1332 | 0.5533 | 0.5337 | 0.5126 | 0.2470 | 0.6871 | 0.0067 | — |
| persistence | 1d | base_rate | 1338 | 0.4963 | 0.5000 | 0.3317 | 0.2500 | 0.6931 | 0.0039 | — |
| persistence | 1d | trailing_efficiency | 1338 | 0.4895 | 0.4895 | 0.4895 | — | — | — | — |
| persistence | 1d | logistic_momentum | 1338 | 0.4970 | 0.4973 | 0.4962 | 0.2500 | 0.6931 | 0.0256 | — |
| persistence | 3d | base_rate | 1336 | 0.4768 | 0.5000 | 0.3229 | 0.2500 | 0.6932 | 0.0234 | — |
| persistence | 3d | trailing_efficiency | 1336 | 0.5037 | 0.5026 | 0.5026 | — | — | — | — |
| persistence | 3d | logistic_momentum | 1336 | 0.5030 | 0.5070 | 0.5010 | 0.2506 | 0.6944 | 0.0317 | — |
| persistence | 7d | base_rate | 1332 | 0.4925 | 0.5000 | 0.3300 | 0.2500 | 0.6932 | 0.0077 | — |
| persistence | 7d | trailing_efficiency | 1332 | 0.5105 | 0.5104 | 0.5104 | — | — | — | — |
| persistence | 7d | logistic_momentum | 1332 | 0.4745 | 0.4750 | 0.4740 | 0.2520 | 0.6972 | 0.0459 | — |

*AUC is unavailable unless each class has at least 100 examples. Pooled cross-fold AUC is deliberately unavailable because scores from separately fitted folds are not assumed comparable. Probability metrics are shown only for models with probabilities; hard-label baselines have no calibration score.

Macro-F1 can rise while balanced accuracy barely changes: the fold base-rate classifier predicts its training-majority class, leaving the other class's F1 at zero. Momentum classifiers sometimes predict both classes and improve macro-F1, but their class-conditional recalls remain close to the 0.5 base-rate balanced accuracy. This is why macro-F1 alone is not evidence of direction information.

## Chronological fold diagnostics

| Task | Horizon | Test year | Model | N | Class 0 / 1 | Coverage | Balanced accuracy | Macro-F1 | Brier |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| deterioration | 1d | 2023 | base_rate | 205 | 48 / 157 | 1.0000 | 0.5000 | 0.4337 | 0.1814 |
| deterioration | 1d | 2023 | logistic_momentum | 205 | 48 / 157 | 1.0000 | 0.5000 | 0.4337 | 0.1863 |
| deterioration | 1d | 2023 | short_long_disagreement | 205 | 48 / 157 | 1.0000 | 0.5157 | 0.4183 | — |
| deterioration | 1d | 2024 | base_rate | 225 | 62 / 163 | 1.0000 | 0.5000 | 0.4201 | 0.1997 |
| deterioration | 1d | 2024 | logistic_momentum | 225 | 62 / 163 | 1.0000 | 0.5000 | 0.4201 | 0.1932 |
| deterioration | 1d | 2024 | short_long_disagreement | 225 | 62 / 163 | 1.0000 | 0.4398 | 0.3863 | — |
| deterioration | 1d | 2025 | base_rate | 205 | 56 / 149 | 1.0000 | 0.5000 | 0.4209 | 0.1986 |
| deterioration | 1d | 2025 | logistic_momentum | 205 | 56 / 149 | 1.0000 | 0.5000 | 0.4209 | 0.1892 |
| deterioration | 1d | 2025 | short_long_disagreement | 205 | 56 / 149 | 1.0000 | 0.4847 | 0.4037 | — |
| deterioration | 1d | 2026 | base_rate | 154 | 45 / 109 | 1.0000 | 0.5000 | 0.4144 | 0.2073 |
| deterioration | 1d | 2026 | logistic_momentum | 154 | 45 / 109 | 1.0000 | 0.5000 | 0.4144 | 0.2114 |
| deterioration | 1d | 2026 | short_long_disagreement | 154 | 45 / 109 | 1.0000 | 0.5521 | 0.4672 | — |
| deterioration | 3d | 2023 | base_rate | 205 | 51 / 154 | 1.0000 | 0.5000 | 0.4290 | 0.1879 |
| deterioration | 3d | 2023 | logistic_momentum | 205 | 51 / 154 | 1.0000 | 0.5000 | 0.4290 | 0.1895 |
| deterioration | 3d | 2023 | short_long_disagreement | 205 | 51 / 154 | 1.0000 | 0.5413 | 0.4445 | — |
| deterioration | 3d | 2024 | base_rate | 225 | 68 / 157 | 1.0000 | 0.5000 | 0.4110 | 0.2117 |
| deterioration | 3d | 2024 | logistic_momentum | 225 | 68 / 157 | 1.0000 | 0.5000 | 0.4110 | 0.2072 |
| deterioration | 3d | 2024 | short_long_disagreement | 225 | 68 / 157 | 1.0000 | 0.4977 | 0.4423 | — |
| deterioration | 3d | 2025 | base_rate | 205 | 45 / 160 | 1.0000 | 0.5000 | 0.4384 | 0.1748 |
| deterioration | 3d | 2025 | logistic_momentum | 205 | 45 / 160 | 1.0000 | 0.5000 | 0.4384 | 0.1697 |
| deterioration | 3d | 2025 | short_long_disagreement | 205 | 45 / 160 | 1.0000 | 0.4469 | 0.3548 | — |
| deterioration | 3d | 2026 | base_rate | 154 | 50 / 104 | 1.0000 | 0.5000 | 0.4031 | 0.2224 |
| deterioration | 3d | 2026 | logistic_momentum | 154 | 50 / 104 | 1.0000 | 0.5000 | 0.4031 | 0.2247 |
| deterioration | 3d | 2026 | short_long_disagreement | 154 | 50 / 104 | 1.0000 | 0.4690 | 0.4091 | — |
| deterioration | 7d | 2023 | base_rate | 205 | 47 / 158 | 1.0000 | 0.5000 | 0.4353 | 0.1785 |
| deterioration | 7d | 2023 | logistic_momentum | 205 | 47 / 158 | 1.0000 | 0.5000 | 0.4353 | 0.1749 |
| deterioration | 7d | 2023 | short_long_disagreement | 205 | 47 / 158 | 1.0000 | 0.6217 | 0.4917 | — |
| deterioration | 7d | 2024 | base_rate | 225 | 60 / 165 | 1.0000 | 0.5000 | 0.4231 | 0.1956 |
| deterioration | 7d | 2024 | logistic_momentum | 225 | 60 / 165 | 1.0000 | 0.5000 | 0.4231 | 0.1943 |
| deterioration | 7d | 2024 | short_long_disagreement | 225 | 60 / 165 | 1.0000 | 0.4530 | 0.3942 | — |
| deterioration | 7d | 2025 | base_rate | 205 | 42 / 163 | 1.0000 | 0.5000 | 0.4429 | 0.1661 |
| deterioration | 7d | 2025 | logistic_momentum | 205 | 42 / 163 | 1.0000 | 0.5000 | 0.4429 | 0.1592 |
| deterioration | 7d | 2025 | short_long_disagreement | 205 | 42 / 163 | 1.0000 | 0.5047 | 0.3874 | — |
| deterioration | 7d | 2026 | base_rate | 151 | 50 / 101 | 1.0000 | 0.5000 | 0.4008 | 0.2277 |
| deterioration | 7d | 2026 | logistic_momentum | 151 | 50 / 101 | 1.0000 | 0.5000 | 0.4008 | 0.2330 |
| deterioration | 7d | 2026 | short_long_disagreement | 151 | 50 / 101 | 1.0000 | 0.4685 | 0.4105 | — |
| direction | 1d | 2023 | base_rate | 365 | 182 / 183 | 1.0000 | 0.5000 | 0.3339 | 0.2502 |
| direction | 1d | 2023 | fixed_multitimeframe_consensus | 365 | 182 / 183 | 1.0000 | 0.4300 | 0.4282 | — |
| direction | 1d | 2023 | logistic_momentum | 365 | 182 / 183 | 1.0000 | 0.5256 | 0.5154 | 0.2497 |
| direction | 1d | 2023 | matched_window_momentum | 365 | 182 / 183 | 1.0000 | 0.4521 | 0.4521 | — |
| direction | 1d | 2024 | base_rate | 366 | 171 / 195 | 1.0000 | 0.5000 | 0.3476 | 0.2494 |
| direction | 1d | 2024 | fixed_multitimeframe_consensus | 366 | 171 / 195 | 1.0000 | 0.4830 | 0.4829 | — |
| direction | 1d | 2024 | logistic_momentum | 366 | 171 / 195 | 1.0000 | 0.5215 | 0.5201 | 0.2493 |
| direction | 1d | 2024 | matched_window_momentum | 366 | 171 / 195 | 1.0000 | 0.4677 | 0.4677 | — |
| direction | 1d | 2025 | base_rate | 365 | 182 / 183 | 1.0000 | 0.5000 | 0.3339 | 0.2502 |
| direction | 1d | 2025 | fixed_multitimeframe_consensus | 365 | 182 / 183 | 1.0000 | 0.4985 | 0.4977 | — |
| direction | 1d | 2025 | logistic_momentum | 365 | 182 / 183 | 1.0000 | 0.4927 | 0.4809 | 0.2509 |
| direction | 1d | 2025 | matched_window_momentum | 365 | 182 / 183 | 1.0000 | 0.4904 | 0.4904 | — |
| direction | 1d | 2026 | base_rate | 242 | 124 / 118 | 1.0000 | 0.5000 | 0.3278 | 0.2505 |
| direction | 1d | 2026 | fixed_multitimeframe_consensus | 242 | 124 / 118 | 1.0000 | 0.5165 | 0.5165 | — |
| direction | 1d | 2026 | logistic_momentum | 242 | 124 / 118 | 1.0000 | 0.4621 | 0.4496 | 0.2540 |
| direction | 1d | 2026 | matched_window_momentum | 242 | 124 / 118 | 1.0000 | 0.5369 | 0.5369 | — |
| direction | 3d | 2023 | base_rate | 365 | 161 / 204 | 1.0000 | 0.5000 | 0.3585 | 0.2473 |
| direction | 3d | 2023 | fixed_multitimeframe_consensus | 365 | 161 / 204 | 1.0000 | 0.4863 | 0.4863 | — |
| direction | 3d | 2023 | logistic_momentum | 365 | 161 / 204 | 1.0000 | 0.5126 | 0.4554 | 0.2466 |
| direction | 3d | 2023 | matched_window_momentum | 365 | 161 / 204 | 1.0000 | 0.4919 | 0.4919 | — |
| direction | 3d | 2024 | base_rate | 366 | 166 / 200 | 1.0000 | 0.5000 | 0.3534 | 0.2479 |
| direction | 3d | 2024 | fixed_multitimeframe_consensus | 366 | 166 / 200 | 1.0000 | 0.4899 | 0.4899 | — |
| direction | 3d | 2024 | logistic_momentum | 366 | 166 / 200 | 1.0000 | 0.5177 | 0.4445 | 0.2456 |
| direction | 3d | 2024 | matched_window_momentum | 366 | 166 / 200 | 1.0000 | 0.4984 | 0.4984 | — |
| direction | 3d | 2025 | base_rate | 365 | 171 / 194 | 1.0000 | 0.5000 | 0.3470 | 0.2491 |
| direction | 3d | 2025 | fixed_multitimeframe_consensus | 365 | 171 / 194 | 1.0000 | 0.4547 | 0.4545 | — |
| direction | 3d | 2025 | logistic_momentum | 365 | 171 / 194 | 1.0000 | 0.4961 | 0.4387 | 0.2478 |
| direction | 3d | 2025 | matched_window_momentum | 365 | 171 / 194 | 1.0000 | 0.4609 | 0.4609 | — |
| direction | 3d | 2026 | base_rate | 240 | 117 / 123 | 1.0000 | 0.5000 | 0.3388 | 0.2505 |
| direction | 3d | 2026 | fixed_multitimeframe_consensus | 240 | 117 / 123 | 1.0000 | 0.4958 | 0.4958 | — |
| direction | 3d | 2026 | logistic_momentum | 240 | 117 / 123 | 1.0000 | 0.4785 | 0.4058 | 0.2544 |
| direction | 3d | 2026 | matched_window_momentum | 240 | 117 / 123 | 1.0000 | 0.4911 | 0.4911 | — |
| direction | 7d | 2023 | base_rate | 365 | 157 / 208 | 1.0000 | 0.5000 | 0.3630 | 0.2473 |
| direction | 7d | 2023 | fixed_multitimeframe_consensus | 365 | 157 / 208 | 1.0000 | 0.4738 | 0.4738 | — |
| direction | 7d | 2023 | logistic_momentum | 365 | 157 / 208 | 1.0000 | 0.5297 | 0.5051 | 0.2441 |
| direction | 7d | 2023 | matched_window_momentum | 365 | 157 / 208 | 1.0000 | 0.4755 | 0.4755 | — |
| direction | 7d | 2024 | base_rate | 366 | 158 / 208 | 1.0000 | 0.5000 | 0.3624 | 0.2465 |
| direction | 7d | 2024 | fixed_multitimeframe_consensus | 366 | 158 / 208 | 1.0000 | 0.4653 | 0.4653 | — |
| direction | 7d | 2024 | logistic_momentum | 366 | 158 / 208 | 1.0000 | 0.5147 | 0.4815 | 0.2431 |
| direction | 7d | 2024 | matched_window_momentum | 366 | 158 / 208 | 1.0000 | 0.4710 | 0.4710 | — |
| direction | 7d | 2025 | base_rate | 365 | 176 / 189 | 1.0000 | 0.5000 | 0.3412 | 0.2502 |
| direction | 7d | 2025 | fixed_multitimeframe_consensus | 365 | 176 / 189 | 1.0000 | 0.4752 | 0.4748 | — |
| direction | 7d | 2025 | logistic_momentum | 365 | 176 / 189 | 1.0000 | 0.5526 | 0.5410 | 0.2485 |
| direction | 7d | 2025 | matched_window_momentum | 365 | 176 / 189 | 1.0000 | 0.4652 | 0.4652 | — |
| direction | 7d | 2026 | base_rate | 236 | 122 / 114 | 1.0000 | 0.5000 | 0.3257 | 0.2526 |
| direction | 7d | 2026 | fixed_multitimeframe_consensus | 236 | 122 / 114 | 1.0000 | 0.4871 | 0.4871 | — |
| direction | 7d | 2026 | logistic_momentum | 236 | 122 / 114 | 1.0000 | 0.5192 | 0.4975 | 0.2552 |
| direction | 7d | 2026 | matched_window_momentum | 236 | 122 / 114 | 1.0000 | 0.5465 | 0.5464 | — |
| persistence | 1d | 2023 | base_rate | 365 | 194 / 171 | 1.0000 | 0.5000 | 0.3190 | 0.2500 |
| persistence | 1d | 2023 | logistic_momentum | 365 | 194 / 171 | 1.0000 | 0.4967 | 0.4957 | 0.2487 |
| persistence | 1d | 2023 | trailing_efficiency | 365 | 194 / 171 | 1.0000 | 0.5324 | 0.5324 | — |
| persistence | 1d | 2024 | base_rate | 366 | 183 / 183 | 1.0000 | 0.5000 | 0.3333 | 0.2500 |
| persistence | 1d | 2024 | logistic_momentum | 366 | 183 / 183 | 1.0000 | 0.5164 | 0.5160 | 0.2498 |
| persistence | 1d | 2024 | trailing_efficiency | 366 | 183 / 183 | 1.0000 | 0.4508 | 0.4508 | — |
| persistence | 1d | 2025 | base_rate | 365 | 183 / 182 | 1.0000 | 0.5000 | 0.3327 | 0.2500 |
| persistence | 1d | 2025 | logistic_momentum | 365 | 183 / 182 | 1.0000 | 0.4687 | 0.4667 | 0.2517 |
| persistence | 1d | 2025 | trailing_efficiency | 365 | 183 / 182 | 1.0000 | 0.4931 | 0.4931 | — |
| persistence | 1d | 2026 | base_rate | 242 | 114 / 128 | 1.0000 | 0.5000 | 0.3459 | 0.2500 |
| persistence | 1d | 2026 | logistic_momentum | 242 | 114 / 128 | 1.0000 | 0.5074 | 0.5058 | 0.2494 |
| persistence | 1d | 2026 | trailing_efficiency | 242 | 114 / 128 | 1.0000 | 0.4732 | 0.4732 | — |
| persistence | 3d | 2023 | base_rate | 365 | 206 / 159 | 1.0000 | 0.5000 | 0.3034 | 0.2500 |
| persistence | 3d | 2023 | logistic_momentum | 365 | 206 / 159 | 1.0000 | 0.4532 | 0.4404 | 0.2557 |
| persistence | 3d | 2023 | trailing_efficiency | 365 | 206 / 159 | 1.0000 | 0.5034 | 0.5034 | — |
| persistence | 3d | 2024 | base_rate | 366 | 179 / 187 | 1.0000 | 0.5000 | 0.3382 | 0.2500 |
| persistence | 3d | 2024 | logistic_momentum | 366 | 179 / 187 | 1.0000 | 0.5229 | 0.5209 | 0.2497 |
| persistence | 3d | 2024 | trailing_efficiency | 366 | 179 / 187 | 1.0000 | 0.5134 | 0.5134 | — |
| persistence | 3d | 2025 | base_rate | 365 | 199 / 166 | 1.0000 | 0.5000 | 0.3126 | 0.2500 |
| persistence | 3d | 2025 | logistic_momentum | 365 | 199 / 166 | 1.0000 | 0.5273 | 0.5162 | 0.2492 |
| persistence | 3d | 2025 | trailing_efficiency | 365 | 199 / 166 | 1.0000 | 0.5053 | 0.5053 | — |
| persistence | 3d | 2026 | base_rate | 240 | 115 / 125 | 1.0000 | 0.5000 | 0.3425 | 0.2500 |
| persistence | 3d | 2026 | logistic_momentum | 240 | 115 / 125 | 1.0000 | 0.5395 | 0.5391 | 0.2463 |
| persistence | 3d | 2026 | trailing_efficiency | 240 | 115 / 125 | 1.0000 | 0.4654 | 0.4653 | — |
| persistence | 7d | 2023 | base_rate | 365 | 188 / 177 | 1.0000 | 0.5000 | 0.3266 | 0.2500 |
| persistence | 7d | 2023 | logistic_momentum | 365 | 188 / 177 | 1.0000 | 0.4449 | 0.4436 | 0.2569 |
| persistence | 7d | 2023 | trailing_efficiency | 365 | 188 / 177 | 1.0000 | 0.5724 | 0.5723 | — |
| persistence | 7d | 2024 | base_rate | 366 | 177 / 189 | 1.0000 | 0.5000 | 0.3405 | 0.2500 |
| persistence | 7d | 2024 | logistic_momentum | 366 | 177 / 189 | 1.0000 | 0.4630 | 0.4625 | 0.2506 |
| persistence | 7d | 2024 | trailing_efficiency | 366 | 177 / 189 | 1.0000 | 0.4971 | 0.4970 | — |
| persistence | 7d | 2025 | base_rate | 365 | 196 / 169 | 1.0000 | 0.5000 | 0.3165 | 0.2500 |
| persistence | 7d | 2025 | logistic_momentum | 365 | 196 / 169 | 1.0000 | 0.5344 | 0.5315 | 0.2488 |
| persistence | 7d | 2025 | trailing_efficiency | 365 | 196 / 169 | 1.0000 | 0.4571 | 0.4571 | — |
| persistence | 7d | 2026 | base_rate | 236 | 115 / 121 | 1.0000 | 0.5000 | 0.3389 | 0.2500 |
| persistence | 7d | 2026 | logistic_momentum | 236 | 115 / 121 | 1.0000 | 0.4486 | 0.4485 | 0.2514 |
| persistence | 7d | 2026 | trailing_efficiency | 236 | 115 / 121 | 1.0000 | 0.5121 | 0.5120 | — |

## Retrospective condition diagnostics

Condition labels are assigned from data available at the origin. Entries with fewer than 100 examples are inconclusive under the preregistered support rule; zero-sample groups are printed with unavailable metrics.

### Descriptive trailing 30-day conditions

| Task | Horizon | Condition | Model | N | Balanced accuracy | Macro-F1 |
|---|---:|---|---|---:|---:|---:|
| deterioration | 1d | bear | base_rate | 0 | — | — |
| deterioration | 1d | bear | logistic_momentum | 0 | — | — |
| deterioration | 1d | bear | short_long_disagreement | 0 | — | — |
| deterioration | 1d | bull | base_rate | 0 | — | — |
| deterioration | 1d | bull | logistic_momentum | 0 | — | — |
| deterioration | 1d | bull | short_long_disagreement | 0 | — | — |
| deterioration | 1d | mixed | base_rate | 472 | 0.5000 | 0.4244 |
| deterioration | 1d | mixed | logistic_momentum | 472 | 0.5000 | 0.4244 |
| deterioration | 1d | mixed | short_long_disagreement | 472 | 0.4956 | 0.4109 |
| deterioration | 1d | range | base_rate | 317 | 0.5000 | 0.4205 |
| deterioration | 1d | range | logistic_momentum | 317 | 0.5000 | 0.4205 |
| deterioration | 1d | range | short_long_disagreement | 317 | 0.4900 | 0.4223 |
| deterioration | 3d | bear | base_rate | 0 | — | — |
| deterioration | 3d | bear | logistic_momentum | 0 | — | — |
| deterioration | 3d | bear | short_long_disagreement | 0 | — | — |
| deterioration | 3d | bull | base_rate | 0 | — | — |
| deterioration | 3d | bull | logistic_momentum | 0 | — | — |
| deterioration | 3d | bull | short_long_disagreement | 0 | — | — |
| deterioration | 3d | mixed | base_rate | 472 | 0.5000 | 0.4313 |
| deterioration | 3d | mixed | logistic_momentum | 472 | 0.5000 | 0.4313 |
| deterioration | 3d | mixed | short_long_disagreement | 472 | 0.5055 | 0.4091 |
| deterioration | 3d | range | base_rate | 317 | 0.5000 | 0.4064 |
| deterioration | 3d | range | logistic_momentum | 317 | 0.5000 | 0.4064 |
| deterioration | 3d | range | short_long_disagreement | 317 | 0.4732 | 0.4219 |
| deterioration | 7d | bear | base_rate | 0 | — | — |
| deterioration | 7d | bear | logistic_momentum | 0 | — | — |
| deterioration | 7d | bear | short_long_disagreement | 0 | — | — |
| deterioration | 7d | bull | base_rate | 0 | — | — |
| deterioration | 7d | bull | logistic_momentum | 0 | — | — |
| deterioration | 7d | bull | short_long_disagreement | 0 | — | — |
| deterioration | 7d | mixed | base_rate | 469 | 0.5000 | 0.4383 |
| deterioration | 7d | mixed | logistic_momentum | 469 | 0.5000 | 0.4383 |
| deterioration | 7d | mixed | short_long_disagreement | 469 | 0.5024 | 0.3964 |
| deterioration | 7d | range | base_rate | 317 | 0.5000 | 0.4108 |
| deterioration | 7d | range | logistic_momentum | 317 | 0.5000 | 0.4108 |
| deterioration | 7d | range | short_long_disagreement | 317 | 0.5218 | 0.4592 |
| direction | 1d | bear | base_rate | 0 | — | — |
| direction | 1d | bear | fixed_multitimeframe_consensus | 0 | — | — |
| direction | 1d | bear | logistic_momentum | 0 | — | — |
| direction | 1d | bear | matched_window_momentum | 0 | — | — |
| direction | 1d | bull | base_rate | 0 | — | — |
| direction | 1d | bull | fixed_multitimeframe_consensus | 0 | — | — |
| direction | 1d | bull | logistic_momentum | 0 | — | — |
| direction | 1d | bull | matched_window_momentum | 0 | — | — |
| direction | 1d | mixed | base_rate | 787 | 0.5000 | 0.3274 |
| direction | 1d | mixed | fixed_multitimeframe_consensus | 787 | 0.4665 | 0.4642 |
| direction | 1d | mixed | logistic_momentum | 787 | 0.5161 | 0.5025 |
| direction | 1d | mixed | matched_window_momentum | 787 | 0.4766 | 0.4765 |
| direction | 1d | range | base_rate | 551 | 0.5000 | 0.3495 |
| direction | 1d | range | fixed_multitimeframe_consensus | 551 | 0.4994 | 0.4992 |
| direction | 1d | range | logistic_momentum | 551 | 0.4878 | 0.4854 |
| direction | 1d | range | matched_window_momentum | 551 | 0.4909 | 0.4906 |
| direction | 3d | bear | base_rate | 0 | — | — |
| direction | 3d | bear | fixed_multitimeframe_consensus | 0 | — | — |
| direction | 3d | bear | logistic_momentum | 0 | — | — |
| direction | 3d | bear | matched_window_momentum | 0 | — | — |
| direction | 3d | bull | base_rate | 0 | — | — |
| direction | 3d | bull | fixed_multitimeframe_consensus | 0 | — | — |
| direction | 3d | bull | logistic_momentum | 0 | — | — |
| direction | 3d | bull | matched_window_momentum | 0 | — | — |
| direction | 3d | mixed | base_rate | 785 | 0.5000 | 0.3491 |
| direction | 3d | mixed | fixed_multitimeframe_consensus | 785 | 0.4660 | 0.4657 |
| direction | 3d | mixed | logistic_momentum | 785 | 0.5050 | 0.4351 |
| direction | 3d | mixed | matched_window_momentum | 785 | 0.4752 | 0.4750 |
| direction | 3d | range | base_rate | 551 | 0.5000 | 0.3525 |
| direction | 3d | range | fixed_multitimeframe_consensus | 551 | 0.5027 | 0.5024 |
| direction | 3d | range | logistic_momentum | 551 | 0.5020 | 0.4451 |
| direction | 3d | range | matched_window_momentum | 551 | 0.5004 | 0.5002 |
| direction | 7d | bear | base_rate | 0 | — | — |
| direction | 7d | bear | fixed_multitimeframe_consensus | 0 | — | — |
| direction | 7d | bear | logistic_momentum | 0 | — | — |
| direction | 7d | bear | matched_window_momentum | 0 | — | — |
| direction | 7d | bull | base_rate | 0 | — | — |
| direction | 7d | bull | fixed_multitimeframe_consensus | 0 | — | — |
| direction | 7d | bull | logistic_momentum | 0 | — | — |
| direction | 7d | bull | matched_window_momentum | 0 | — | — |
| direction | 7d | mixed | base_rate | 781 | 0.5000 | 0.3540 |
| direction | 7d | mixed | fixed_multitimeframe_consensus | 781 | 0.4619 | 0.4618 |
| direction | 7d | mixed | logistic_momentum | 781 | 0.5462 | 0.5186 |
| direction | 7d | mixed | matched_window_momentum | 781 | 0.4698 | 0.4691 |
| direction | 7d | range | base_rate | 551 | 0.5000 | 0.3456 |
| direction | 7d | range | fixed_multitimeframe_consensus | 551 | 0.4943 | 0.4942 |
| direction | 7d | range | logistic_momentum | 551 | 0.5138 | 0.5004 |
| direction | 7d | range | matched_window_momentum | 551 | 0.5072 | 0.5063 |
| persistence | 1d | bear | base_rate | 0 | — | — |
| persistence | 1d | bear | logistic_momentum | 0 | — | — |
| persistence | 1d | bear | trailing_efficiency | 0 | — | — |
| persistence | 1d | bull | base_rate | 0 | — | — |
| persistence | 1d | bull | logistic_momentum | 0 | — | — |
| persistence | 1d | bull | trailing_efficiency | 0 | — | — |
| persistence | 1d | mixed | base_rate | 787 | 0.5000 | 0.3308 |
| persistence | 1d | mixed | logistic_momentum | 787 | 0.4969 | 0.4968 |
| persistence | 1d | mixed | trailing_efficiency | 787 | 0.4956 | 0.4955 |
| persistence | 1d | range | base_rate | 551 | 0.5000 | 0.3329 |
| persistence | 1d | range | logistic_momentum | 551 | 0.4974 | 0.4931 |
| persistence | 1d | range | trailing_efficiency | 551 | 0.4809 | 0.4809 |
| persistence | 3d | bear | base_rate | 0 | — | — |
| persistence | 3d | bear | logistic_momentum | 0 | — | — |
| persistence | 3d | bear | trailing_efficiency | 0 | — | — |
| persistence | 3d | bull | base_rate | 0 | — | — |
| persistence | 3d | bull | logistic_momentum | 0 | — | — |
| persistence | 3d | bull | trailing_efficiency | 0 | — | — |
| persistence | 3d | mixed | base_rate | 785 | 0.5000 | 0.3090 |
| persistence | 3d | mixed | logistic_momentum | 785 | 0.5089 | 0.5003 |
| persistence | 3d | mixed | trailing_efficiency | 785 | 0.5261 | 0.5259 |
| persistence | 3d | range | base_rate | 551 | 0.5000 | 0.3417 |
| persistence | 3d | range | logistic_momentum | 551 | 0.5026 | 0.4994 |
| persistence | 3d | range | trailing_efficiency | 551 | 0.4665 | 0.4663 |
| persistence | 7d | bear | base_rate | 0 | — | — |
| persistence | 7d | bear | logistic_momentum | 0 | — | — |
| persistence | 7d | bear | trailing_efficiency | 0 | — | — |
| persistence | 7d | bull | base_rate | 0 | — | — |
| persistence | 7d | bull | logistic_momentum | 0 | — | — |
| persistence | 7d | bull | trailing_efficiency | 0 | — | — |
| persistence | 7d | mixed | base_rate | 781 | 0.5000 | 0.3209 |
| persistence | 7d | mixed | logistic_momentum | 781 | 0.4628 | 0.4591 |
| persistence | 7d | mixed | trailing_efficiency | 781 | 0.5111 | 0.5106 |
| persistence | 7d | range | base_rate | 551 | 0.5000 | 0.3425 |
| persistence | 7d | range | logistic_momentum | 551 | 0.4953 | 0.4952 |
| persistence | 7d | range | trailing_efficiency | 551 | 0.5109 | 0.5100 |

### Training-fold-cutoff trailing volatility strata

| Task | Horizon | Volatility condition | Model | N | Balanced accuracy | Macro-F1 |
|---|---:|---|---|---:|---:|---:|
| deterioration | 1d | high | base_rate | 19 | 0.5000 | 0.3871 |
| deterioration | 1d | high | logistic_momentum | 19 | 0.5000 | 0.3871 |
| deterioration | 1d | high | short_long_disagreement | 19 | 0.3988 | 0.2841 |
| deterioration | 1d | low | base_rate | 129 | 0.5000 | 0.4215 |
| deterioration | 1d | low | logistic_momentum | 129 | 0.5000 | 0.4215 |
| deterioration | 1d | low | short_long_disagreement | 129 | 0.5965 | 0.5314 |
| deterioration | 1d | normal | base_rate | 641 | 0.5000 | 0.4241 |
| deterioration | 1d | normal | logistic_momentum | 641 | 0.5000 | 0.4241 |
| deterioration | 1d | normal | short_long_disagreement | 641 | 0.4742 | 0.3941 |
| deterioration | 3d | high | base_rate | 19 | 0.5000 | 0.4571 |
| deterioration | 3d | high | logistic_momentum | 19 | 0.5000 | 0.4571 |
| deterioration | 3d | high | short_long_disagreement | 19 | 0.1979 | 0.1053 |
| deterioration | 3d | low | base_rate | 134 | 0.5000 | 0.4148 |
| deterioration | 3d | low | logistic_momentum | 134 | 0.5000 | 0.4148 |
| deterioration | 3d | low | short_long_disagreement | 134 | 0.5235 | 0.4767 |
| deterioration | 3d | normal | base_rate | 636 | 0.5000 | 0.4218 |
| deterioration | 3d | normal | logistic_momentum | 636 | 0.5000 | 0.4218 |
| deterioration | 3d | normal | short_long_disagreement | 636 | 0.4909 | 0.4103 |
| deterioration | 7d | high | base_rate | 19 | 0.5000 | 0.4412 |
| deterioration | 7d | high | logistic_momentum | 19 | 0.5000 | 0.4412 |
| deterioration | 7d | high | short_long_disagreement | 19 | 0.4417 | 0.2611 |
| deterioration | 7d | low | base_rate | 134 | 0.5000 | 0.4274 |
| deterioration | 7d | low | logistic_momentum | 134 | 0.5000 | 0.4274 |
| deterioration | 7d | low | short_long_disagreement | 134 | 0.6076 | 0.5310 |
| deterioration | 7d | normal | base_rate | 633 | 0.5000 | 0.4271 |
| deterioration | 7d | normal | logistic_momentum | 633 | 0.5000 | 0.4271 |
| deterioration | 7d | normal | short_long_disagreement | 633 | 0.4912 | 0.4032 |
| direction | 1d | high | base_rate | 31 | 0.5000 | 0.3111 |
| direction | 1d | high | fixed_multitimeframe_consensus | 31 | 0.5735 | 0.5735 |
| direction | 1d | high | logistic_momentum | 31 | 0.6282 | 0.6092 |
| direction | 1d | high | matched_window_momentum | 31 | 0.3782 | 0.3767 |
| direction | 1d | low | base_rate | 272 | 0.5000 | 0.3284 |
| direction | 1d | low | fixed_multitimeframe_consensus | 272 | 0.4898 | 0.4886 |
| direction | 1d | low | logistic_momentum | 272 | 0.4767 | 0.4690 |
| direction | 1d | low | matched_window_momentum | 272 | 0.5295 | 0.5294 |
| direction | 1d | normal | base_rate | 1035 | 0.5000 | 0.3395 |
| direction | 1d | normal | fixed_multitimeframe_consensus | 1035 | 0.4731 | 0.4726 |
| direction | 1d | normal | logistic_momentum | 1035 | 0.5063 | 0.4988 |
| direction | 1d | normal | matched_window_momentum | 1035 | 0.4731 | 0.4731 |
| direction | 3d | high | base_rate | 31 | 0.5000 | 0.3673 |
| direction | 3d | high | fixed_multitimeframe_consensus | 31 | 0.5299 | 0.5161 |
| direction | 3d | high | logistic_momentum | 31 | 0.5491 | 0.4946 |
| direction | 3d | high | matched_window_momentum | 31 | 0.5577 | 0.5479 |
| direction | 3d | low | base_rate | 277 | 0.5000 | 0.3558 |
| direction | 3d | low | fixed_multitimeframe_consensus | 277 | 0.5343 | 0.5341 |
| direction | 3d | low | logistic_momentum | 277 | 0.5014 | 0.4495 |
| direction | 3d | low | matched_window_momentum | 277 | 0.5205 | 0.5202 |
| direction | 3d | normal | base_rate | 1028 | 0.5000 | 0.3485 |
| direction | 3d | normal | fixed_multitimeframe_consensus | 1028 | 0.4656 | 0.4655 |
| direction | 3d | normal | logistic_momentum | 1028 | 0.5030 | 0.4348 |
| direction | 3d | normal | matched_window_momentum | 1028 | 0.4743 | 0.4742 |
| direction | 7d | high | base_rate | 31 | 0.5000 | 0.3542 |
| direction | 7d | high | fixed_multitimeframe_consensus | 31 | 0.4916 | 0.4833 |
| direction | 7d | high | logistic_momentum | 31 | 0.6555 | 0.6477 |
| direction | 7d | high | matched_window_momentum | 31 | 0.5630 | 0.5441 |
| direction | 7d | low | base_rate | 278 | 0.5000 | 0.3412 |
| direction | 7d | low | fixed_multitimeframe_consensus | 278 | 0.4808 | 0.4807 |
| direction | 7d | low | logistic_momentum | 278 | 0.5432 | 0.5276 |
| direction | 7d | low | matched_window_momentum | 278 | 0.4557 | 0.4556 |
| direction | 7d | normal | base_rate | 1023 | 0.5000 | 0.3529 |
| direction | 7d | normal | fixed_multitimeframe_consensus | 1023 | 0.4737 | 0.4737 |
| direction | 7d | normal | logistic_momentum | 1023 | 0.5267 | 0.5032 |
| direction | 7d | normal | matched_window_momentum | 1023 | 0.4921 | 0.4921 |
| persistence | 1d | high | base_rate | 31 | 0.5000 | 0.3800 |
| persistence | 1d | high | logistic_momentum | 31 | 0.5285 | 0.5141 |
| persistence | 1d | high | trailing_efficiency | 31 | 0.4145 | 0.4125 |
| persistence | 1d | low | base_rate | 272 | 0.5000 | 0.3333 |
| persistence | 1d | low | logistic_momentum | 272 | 0.4816 | 0.4718 |
| persistence | 1d | low | trailing_efficiency | 272 | 0.5147 | 0.4977 |
| persistence | 1d | normal | base_rate | 1035 | 0.5000 | 0.3297 |
| persistence | 1d | normal | logistic_momentum | 1035 | 0.5008 | 0.5004 |
| persistence | 1d | normal | trailing_efficiency | 1035 | 0.4847 | 0.4835 |
| persistence | 3d | high | base_rate | 31 | 0.5000 | 0.2619 |
| persistence | 3d | high | logistic_momentum | 31 | 0.6432 | 0.6314 |
| persistence | 3d | high | trailing_efficiency | 31 | 0.4727 | 0.4493 |
| persistence | 3d | low | base_rate | 277 | 0.5000 | 0.3211 |
| persistence | 3d | low | logistic_momentum | 277 | 0.4975 | 0.4865 |
| persistence | 3d | low | trailing_efficiency | 277 | 0.5082 | 0.5006 |
| persistence | 3d | normal | base_rate | 1028 | 0.5000 | 0.3250 |
| persistence | 3d | normal | logistic_momentum | 1028 | 0.5049 | 0.5000 |
| persistence | 3d | normal | trailing_efficiency | 1028 | 0.5022 | 0.5019 |
| persistence | 7d | high | base_rate | 31 | 0.5000 | 0.3261 |
| persistence | 7d | high | logistic_momentum | 31 | 0.6104 | 0.6092 |
| persistence | 7d | high | trailing_efficiency | 31 | 0.4542 | 0.4493 |
| persistence | 7d | low | base_rate | 278 | 0.5000 | 0.3365 |
| persistence | 7d | low | logistic_momentum | 278 | 0.4917 | 0.4893 |
| persistence | 7d | low | trailing_efficiency | 278 | 0.5234 | 0.5147 |
| persistence | 7d | normal | base_rate | 1023 | 0.5000 | 0.3283 |
| persistence | 7d | normal | logistic_momentum | 1023 | 0.4659 | 0.4651 |
| persistence | 7d | normal | trailing_efficiency | 1023 | 0.5098 | 0.5092 |

### Direction lookback sensitivity

Raw cumulative-return sign and volatility-normalized Z sign are algebraically identical for positive realized scale; both are included as a reproducibility check, not independent candidate evidence.

| Horizon | Lookback model | N | Balanced accuracy | Macro-F1 |
|---:|---|---:|---:|---:|
| 1d | lookback_14d_normalized_momentum_sign | 1338 | 0.5148 | 0.5135 |
| 1d | lookback_14d_sign_momentum | 1338 | 0.5148 | 0.5135 |
| 1d | lookback_1d_normalized_momentum_sign | 1338 | 0.4827 | 0.4827 |
| 1d | lookback_1d_sign_momentum | 1338 | 0.4827 | 0.4827 |
| 1d | lookback_30d_normalized_momentum_sign | 1338 | 0.5063 | 0.5039 |
| 1d | lookback_30d_sign_momentum | 1338 | 0.5063 | 0.5039 |
| 1d | lookback_3d_normalized_momentum_sign | 1338 | 0.4830 | 0.4824 |
| 1d | lookback_3d_sign_momentum | 1338 | 0.4830 | 0.4824 |
| 1d | lookback_7d_normalized_momentum_sign | 1338 | 0.4777 | 0.4771 |
| 1d | lookback_7d_sign_momentum | 1338 | 0.4777 | 0.4771 |
| 3d | lookback_14d_normalized_momentum_sign | 1336 | 0.4908 | 0.4905 |
| 3d | lookback_14d_sign_momentum | 1336 | 0.4908 | 0.4905 |
| 3d | lookback_1d_normalized_momentum_sign | 1336 | 0.4761 | 0.4756 |
| 3d | lookback_1d_sign_momentum | 1336 | 0.4761 | 0.4756 |
| 3d | lookback_30d_normalized_momentum_sign | 1336 | 0.4901 | 0.4894 |
| 3d | lookback_30d_sign_momentum | 1336 | 0.4901 | 0.4894 |
| 3d | lookback_3d_normalized_momentum_sign | 1336 | 0.4855 | 0.4855 |
| 3d | lookback_3d_sign_momentum | 1336 | 0.4855 | 0.4855 |
| 3d | lookback_7d_normalized_momentum_sign | 1336 | 0.4810 | 0.4810 |
| 3d | lookback_7d_sign_momentum | 1336 | 0.4810 | 0.4810 |
| 7d | lookback_14d_normalized_momentum_sign | 1332 | 0.5029 | 0.5028 |
| 7d | lookback_14d_sign_momentum | 1332 | 0.5029 | 0.5028 |
| 7d | lookback_1d_normalized_momentum_sign | 1332 | 0.4745 | 0.4740 |
| 7d | lookback_1d_sign_momentum | 1332 | 0.4745 | 0.4740 |
| 7d | lookback_30d_normalized_momentum_sign | 1332 | 0.5083 | 0.5078 |
| 7d | lookback_30d_sign_momentum | 1332 | 0.5083 | 0.5078 |
| 7d | lookback_3d_normalized_momentum_sign | 1332 | 0.4877 | 0.4877 |
| 7d | lookback_3d_sign_momentum | 1332 | 0.4877 | 0.4877 |
| 7d | lookback_7d_normalized_momentum_sign | 1332 | 0.4862 | 0.4862 |
| 7d | lookback_7d_sign_momentum | 1332 | 0.4862 | 0.4862 |

## Paired block-bootstrap comparison

| Task | Horizon | Candidate | Baseline | Metric | Skill delta | 95% block CI |
|---|---:|---|---|---|---:|---:|
| direction | 1d | logistic_momentum | base_rate | macro_f1 | 0.1588 | [0.1313, 0.1864] |
| direction | 1d | logistic_momentum | base_rate | balanced_accuracy | 0.0033 | [-0.0226, 0.0301] |
| direction | 1d | logistic_momentum | base_rate | brier | -0.0007 | [-0.0028, 0.0016] |
| direction | 1d | logistic_momentum | matched_window_momentum | macro_f1 | 0.0128 | [-0.0345, 0.0586] |
| direction | 1d | logistic_momentum | matched_window_momentum | balanced_accuracy | 0.0206 | [-0.0266, 0.0669] |
| direction | 1d | logistic_momentum | matched_window_momentum | brier | — | [—, —] |
| direction | 3d | logistic_momentum | base_rate | macro_f1 | 0.0888 | [0.0558, 0.1196] |
| direction | 3d | logistic_momentum | base_rate | balanced_accuracy | 0.0037 | [-0.0185, 0.0244] |
| direction | 3d | logistic_momentum | base_rate | brier | 0.0005 | [-0.0018, 0.0026] |
| direction | 3d | logistic_momentum | matched_window_momentum | macro_f1 | -0.0462 | [-0.0907, -0.0019] |
| direction | 3d | logistic_momentum | matched_window_momentum | balanced_accuracy | 0.0182 | [-0.0201, 0.0559] |
| direction | 3d | logistic_momentum | matched_window_momentum | brier | — | [—, —] |
| direction | 7d | logistic_momentum | base_rate | macro_f1 | 0.1620 | [0.1140, 0.2063] |
| direction | 7d | logistic_momentum | base_rate | balanced_accuracy | 0.0337 | [-0.0041, 0.0719] |
| direction | 7d | logistic_momentum | base_rate | brier | 0.0018 | [-0.0029, 0.0068] |
| direction | 7d | logistic_momentum | matched_window_momentum | macro_f1 | 0.0263 | [-0.0314, 0.0881] |
| direction | 7d | logistic_momentum | matched_window_momentum | balanced_accuracy | 0.0474 | [-0.0024, 0.1040] |
| direction | 7d | logistic_momentum | matched_window_momentum | brier | — | [—, —] |
| persistence | 1d | logistic_momentum | base_rate | macro_f1 | 0.1646 | [0.1330, 0.1927] |
| persistence | 1d | logistic_momentum | base_rate | balanced_accuracy | -0.0027 | [-0.0336, 0.0257] |
| persistence | 1d | logistic_momentum | base_rate | brier | 0.0000 | [-0.0015, 0.0016] |
| persistence | 1d | logistic_momentum | trailing_efficiency | macro_f1 | 0.0067 | [-0.0388, 0.0465] |
| persistence | 1d | logistic_momentum | trailing_efficiency | balanced_accuracy | 0.0078 | [-0.0383, 0.0480] |
| persistence | 1d | logistic_momentum | trailing_efficiency | brier | — | [—, —] |
| persistence | 3d | logistic_momentum | base_rate | macro_f1 | 0.1782 | [0.1476, 0.2093] |
| persistence | 3d | logistic_momentum | base_rate | balanced_accuracy | 0.0070 | [-0.0210, 0.0364] |
| persistence | 3d | logistic_momentum | base_rate | brier | -0.0006 | [-0.0037, 0.0022] |
| persistence | 3d | logistic_momentum | trailing_efficiency | macro_f1 | -0.0016 | [-0.0430, 0.0403] |
| persistence | 3d | logistic_momentum | trailing_efficiency | balanced_accuracy | 0.0044 | [-0.0360, 0.0469] |
| persistence | 3d | logistic_momentum | trailing_efficiency | brier | — | [—, —] |
| persistence | 7d | logistic_momentum | base_rate | macro_f1 | 0.1441 | [0.1083, 0.1813] |
| persistence | 7d | logistic_momentum | base_rate | balanced_accuracy | -0.0250 | [-0.0582, 0.0099] |
| persistence | 7d | logistic_momentum | base_rate | brier | -0.0020 | [-0.0042, 0.0002] |
| persistence | 7d | logistic_momentum | trailing_efficiency | macro_f1 | -0.0364 | [-0.0974, 0.0238] |
| persistence | 7d | logistic_momentum | trailing_efficiency | balanced_accuracy | -0.0354 | [-0.0967, 0.0250] |
| persistence | 7d | logistic_momentum | trailing_efficiency | brier | — | [—, —] |
| deterioration | 1d | logistic_momentum | base_rate | macro_f1 | 0.0000 | [0.0000, 0.0000] |
| deterioration | 1d | logistic_momentum | base_rate | balanced_accuracy | 0.0000 | [0.0000, 0.0000] |
| deterioration | 1d | logistic_momentum | base_rate | brier | 0.0022 | [-0.0017, 0.0056] |
| deterioration | 1d | logistic_momentum | short_long_disagreement | macro_f1 | 0.0073 | [-0.0235, 0.0392] |
| deterioration | 1d | logistic_momentum | short_long_disagreement | balanced_accuracy | 0.0069 | [-0.0267, 0.0447] |
| deterioration | 1d | logistic_momentum | short_long_disagreement | brier | — | [—, —] |
| deterioration | 3d | logistic_momentum | base_rate | macro_f1 | 0.0000 | [0.0000, 0.0000] |
| deterioration | 3d | logistic_momentum | base_rate | balanced_accuracy | 0.0000 | [0.0000, 0.0000] |
| deterioration | 3d | logistic_momentum | base_rate | brier | 0.0018 | [-0.0026, 0.0062] |
| deterioration | 3d | logistic_momentum | short_long_disagreement | macro_f1 | 0.0070 | [-0.0313, 0.0437] |
| deterioration | 3d | logistic_momentum | short_long_disagreement | balanced_accuracy | 0.0100 | [-0.0232, 0.0455] |
| deterioration | 3d | logistic_momentum | short_long_disagreement | brier | — | [—, —] |
| deterioration | 7d | logistic_momentum | base_rate | macro_f1 | 0.0000 | [0.0000, 0.0000] |
| deterioration | 7d | logistic_momentum | base_rate | balanced_accuracy | 0.0000 | [0.0000, 0.0000] |
| deterioration | 7d | logistic_momentum | base_rate | brier | 0.0021 | [-0.0028, 0.0070] |
| deterioration | 7d | logistic_momentum | short_long_disagreement | macro_f1 | 0.0053 | [-0.0390, 0.0499] |
| deterioration | 7d | logistic_momentum | short_long_disagreement | balanced_accuracy | -0.0096 | [-0.0438, 0.0235] |
| deterioration | 7d | logistic_momentum | short_long_disagreement | brier | — | [—, —] |

Intervals are approximate and account for local overlap dependence; they are not independent-sample significance tests. Positive deltas favor the candidate (Brier is sign-reversed).
## Conditions, targets, and limits

The separate future-direction, future-path-persistence, and momentum-deterioration labels are operational definitions, not objective ground truth. Direction zero-return cases are omitted and counted in fold configurations. Persistence thresholds and volatility cutoffs are fit only on each fold's eligible training origins. Deterioration is scored only when the origin's seven-day momentum is nonzero and has |Z| ≥ 0.5.
Bull, bear, range, and mixed labels are descriptive origin-time strata from trailing 30-day Z and efficiency; low/normal/high are training-fold-cutoff trailing one-day RMS strata. They are not outputs of Athena's rejected regime detector and do not use future information. Under the frozen descriptive thresholds, bull and bear groups are empty for all three horizons; this is a property of the operational strata, not detector output or evidence those market conditions never occurred. The pooled high-volatility group has only 31 direction origins (19 deterioration origins) across folds, below the 100-example interpretive threshold. Empty strata are retained with n=0 in `metrics.csv`.

## Readiness decision

**Not ready for downstream strategy-selection experiments.** Direction balanced accuracy is close to base rate at 1d and 3d; at 7d its pooled point estimate is higher, but paired block-bootstrap intervals still include no improvement against both base rate and matched-window momentum. Future-persistence performance does not robustly beat the causal trailing-efficiency baseline, and deterioration logistic predictions do not improve balanced accuracy over the prevalence baseline. Results vary by horizon and condition, with small high-volatility subsets. No candidate satisfies the preregistered multi-horizon, uncertainty, and chronological-stability gate.

No result establishes trading profitability, independent validation, or eligibility for strategy selection. See `reports/btc_momentum_research_methodology.md` for the preregistered formulas, splits, metrics, and readiness gate.

## Reproduction

```powershell
python -m tools.run_btc_momentum_research --source "G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv" --output reports\btc_momentum_research_artifacts
```
