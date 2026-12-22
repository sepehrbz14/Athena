# BTC Volatility Forecasting — Independent Validation and Calibration

## Decision

**No independent forecast evaluation was run.** The data gate is blocked because no eligible BTCUSDT USD-M period exists after the previously used validation targets. The acquired official 15-minute data ends at candle open `2026-08-31T23:45:00Z`. Prior experiment forecast origins extend through `2026-08-24T00:00:00Z`, and its 7-day target reaches the acquired dataset end. Re-splitting those rows would reuse the prior validation period and would not be independent.

The older repository candle tape ends `2026-08-19T23:45:00Z`, has unknown market identity, and predates the end of the prior BTCUSDT validation. It is ineligible as an extension. The inventory and acquisition report designate no available later dataset as an independent, unrestricted validation period. Restricted prospective data was neither searched nor accessed; this report makes no claim about what it contains.

## Frozen candidate set

Configurations are frozen in `reports/btc_volatility_independent_validation_20261214/candidate_configurations.json`, linked to prior experiment commit `8624d151e7074266d87c93bc225a8390fbb18442`. Candidates remain EWMA lambda 0.90/0.94/0.97, rolling one-day variance, naive same-horizon historical variance, and direct HAR-RV OLS. Horizons remain 1h, 4h, 1d, and 7d. The HAR coefficients and training-origin count are recorded explicitly. No parameter will be selected or changed using independent validation outcomes.

## Validation protocol for a later eligible handoff

Use finalized Binance USD-M BTCUSDT 15m candles only, with publisher archive checksums, raw and normalized SHA-256, UTC coverage, and every gap listed. At origin, features end at the latest completed candle close. Forecast targets start with the next close-to-close return and cover exactly 4, 16, 96, or 672 bars. Exclude origins whose complete 7-day target is not present. Do not fill gaps; an origin or target window crossing a gap is omitted and counted. Funding and reference-price series remain excluded unless event time/availability and alignment are independently verified.

Primary comparison: QLIKE and paired QLIKE differences; complementary variance RMSE/MAE, mean forecast-to-realized variance ratio, and bias. Report all model/horizon combinations, year slices, and origin-time volatility strata. Strata use only trailing realized variance and development-frozen q10/q90 cutoffs; they are descriptive conditions, not labels or ground truth. Use paired circular moving-block bootstrap with 7-origin blocks and 2,000 fixed-seed replicates to retain dependence from overlapping targets. Publish 95% intervals for paired differences and calibration ratios. Do not interpret a stratum unless it has at least 100 origins overall and 100 in the high-volatility stratum; below threshold, mark results inconclusive. Keep candidate configuration frozen.

## Required independent data

The current package does not satisfy the gate. Obtain a new immutable official archive package beginning no earlier than `2026-09-01T00:00:00Z`. The handoff must contain at least 12 continuous months of finalized BTCUSDT USD-M perpetual 15m klines, raw monthly ZIPs and `.CHECKSUM` files, normalized candles, source and retrieval provenance, SHA-256 manifests, and a gap/duplicate/OHLC validation report. Coverage length alone does not guarantee the high-volatility minimum; if fewer than 100 high-volatility daily origins occur, that condition remains inconclusive. The package must be explicitly classified as ordinary research data, not restricted prospective holdout. A separate authorization is required before any restricted dataset can be used.

## Readiness and next step

Readiness remains **research-only**. Earlier results cannot establish independent robustness, and no new score is reported. The next research step is to obtain and validate the eligible post-2026-08-31 archive package, then execute the frozen protocol once without tuning. If the independent data is short or lacks enough high-volatility origins, retain the inconclusive classification. Forecast metrics do not imply trading profitability or authorize strategy selection.
