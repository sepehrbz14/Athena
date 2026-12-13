# BTC Regime Research and Calibration

## Scope and reproducibility

This is descriptive regime research, not classification truth or trading evaluation. Source is the official Binance USD-M BTCUSDT 15m candle file (233,760 bars; SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`). The research package `reports/btc_regime_research_20261213/` contains daily candidate outputs and `regime_diagnostics.json` with source hash, development-fitted volatility cutoffs, configuration, counts, duration statistics, and threshold sensitivity. Reproduce with:

```powershell
python tools/run_btc_regime_research.py --input "G:\Athena's Datasets\binance_usdm_btcusdt_20261213\normalized\candles_15m.csv" --output reports/btc_regime_research_20261213
```

Origins use 672 completed bars (7 days), sampled each 96 bars (daily). Features are available at the last observed candle close. The chronological split is the existing 70/30 split: validation origins begin 2024-09-06 23:45 UTC. Volatility cutoffs (per-bar RMS return q10=`0.0012787332`, q90=`0.0051204177`) are estimated on development origins only and frozen on validation. No future returns are used in candidate labels. No funding/reference series, frozen research data, holdout, simulator, or portfolio outcomes are used.

## Audit of the current detector

The detector combines 1-day (96-bar) absolute directional efficiency, per-15m-bar RMS return, hand-set thresholds, exponentiated scores, and a neutral `transition` prior. In this experiment its explicit config is trend efficiency `0.18`, high-vol threshold `0.004`, low-vol threshold `0.0004`, and confidence cutoff `0.45`. A class must both win the softmax and reach that cutoff; otherwise it becomes `transition`. The neutral prior plus weakly activated scores makes the cutoff the dominant gate. The original default vol thresholds were even less reachable (`0.04` and `0.008` per 15m bar). `range` is not a robustly defined latent state; it is merely a score when efficiency falls below the threshold, competing against the transition prior. There is no state-transition model or minimum persistence rule; reported persistence is directional sign consistency, not regime duration.

Validation outputs: 722/730 `transition` (98.9%), 6 high-volatility, 2 bull, and no bear/range/low-volatility. It changed labels 16 times; nine transition episodes had median 45 daily origins. Confidence sensitivity shows abrupt decision behavior: at cutoff .25 transition share was 62.9% with 225 range labels; at .35 it was 96.7%; at .45 98.9%; at .60 99.5%; at .75 100%. This demonstrates sensitivity, not grounds to select the most balanced cutoff.

## Transparent alternatives

| Candidate | Causal definition | Validation distribution (n=730) | Changes | Median episode duration | Disposition |
|---|---|---|---:|---|---|
| Existing scored detector | Prior method/config above | transition 722, high vol 6, bull 2; bear/range/low 0 | 16 | transition 45 days; rare classes 1 day | **Rejected** for downstream use: confidence gate dominates, class coverage absent, no state-transition model |
| Weekly return t-stat | 7d log-return t-stat; bull/bear at ±2; range if abs(t)<.5 and efficiency<.25; high/low volatility overrides from development q90/q10; otherwise transition | transition 339, range 233, low vol 120, high vol 14, bull 21, bear 3 | 328 | 1–2 days for most classes | **Research-only**: meaningful descriptive distinctions, but fragmented labels and rare bear episodes |
| Efficiency/return rules | Same dev-fitted vol tails; bull/bear if 7d efficiency≥.35 and return beyond ±2%; range if efficiency<.15; otherwise transition | range 586, low vol 120, high vol 14, transition 10; bull/bear 0 | 180 | range 5 days; vol states 1 day | **Research-only** as a descriptive partition; fails to identify directional states on validation and appears threshold-sensitive |

The alternatives are not compared to ground truth; their state counts, duration, and change rates describe structural behavior only. None establishes predictive value. The t-stat candidate produces both directions but its very short episodes question whether it captures persistent regimes. The efficiency candidate over-assigns range and misses directions. Balanced counts are not an acceptance target.

## Criteria for later eligibility

A candidate may be considered for a separately authorized strategy-selection experiment only after: (1) documented construct definitions and independent labeling or a predeclared unsupervised validity protocol; (2) causal feature availability and reproducible chronological walk-forward stability across multiple periods; (3) transition/duration and threshold-sensitivity bounds set before evaluation; (4) calibrated uncertainty and adequate samples per state; (5) robustness to reasonable threshold perturbations without optimizing state balance; and (6) separate approval before any strategy-selection or portfolio experiment. These criteria are not met here.

## Conclusion

The existing detector is **rejected** for downstream use. Both transparent alternatives remain **research-only**. The evidence supports a diagnosis—softmax/confidence gating and one-day hand thresholds produce an almost-all-transition output, while simple alternatives trade transition collapse for fragmentation or directional collapse. It does not show which regimes predict future behavior. Further work should define regime meaning and independent validation before calibration; do not connect labels to strategy selection yet.
