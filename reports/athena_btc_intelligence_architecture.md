# BTC intelligence architecture review

**Status:** architecture and implementation contract; no model fitting or historical trading evaluation was performed.

## Findings

`crypto_bot/regimes.py` is a deterministic heuristic, not a learned classifier. It assigns mutually exclusive labels using absolute ATR/close cutoffs, EMA spread divided by ATR, momentum, and a one-bar shock proxy. The fixed volatility cutoffs are not calibrated to BTC's changing distribution; precedence makes high/low volatility hide trend direction; there is no persistence or uncertainty output. Keep it only as a legacy baseline for comparison, not as the new component contract. `realized_volatility` computes sample-window close-to-close simple-return standard deviation. It is unannualized, single-horizon, non-clustering-aware, and does not validate timestamps or gaps. Retain as a baseline, not the production estimate.

The acquired primary series is Binance USDⓈ-M BTCUSDT 15-minute trade OHLCV, with UTC candle-open labels and source close times. Mark, index, and premium are distinct 1-minute series with documented gaps. The handoff candle schema defines base volume in BTC and quote volume in USDT; derivative schema distinguishes observation time from availability time. Funding archive `calc_time` was not verified as settlement time, so funding is excluded from first-pass features. Do not combine the market-identity-unknown frozen tape with these data.

## Component contracts

Both components consume only finalized observations. A 15-minute candle labeled `t` is usable no earlier than its source `close_time`; output `as_of` is that close instant, and `available_at` must not precede it. Reject unordered, duplicate, non-UTC, or gapped input windows; do not impute. A future strategy selector may consume outputs as context, but these outputs are descriptive forecasts, not orders or risk limits.

### Regime detection

Expose `RegimeDetector.predict(candles) -> RegimeOutput`. The output contains `as_of`, `available_at`, the class probabilities for `up_trend`, `down_trend`, `range`, `high_volatility`, `low_volatility`, and `transition`, a discrete `primary` label, and an uncertainty score. Probabilities sum to one; `primary` is the maximum only when confidence clears a configurable threshold, otherwise `transition`. Transition confidence should also reflect disagreement between recent and slower feature windows, and regime persistence should be represented as a posterior/rolling transition statistic rather than forced minimum-duration smoothing.

Inputs/features: log returns over 1h/4h/1d windows; rolling realized volatility at 1d/7d; range-based volatility from high/low; normalized EMA slope/spread; directional efficiency (net displacement divided by sum of absolute returns); and volatility-change ratio. All windows are causal and computed from completed bars. Candidate progression: establish fixed, documented heuristic baseline; then compare multinomial logistic regression and a Gaussian hidden Markov model using chronological train/validation only. Logistic regression is interpretable; HMM explicitly models persistence but can be unstable and label-switch. Calibrate posterior probabilities on a later chronological calibration segment. Avoid claiming “news” attribution from price-only inputs.

### Volatility estimation

Expose `VolatilityEstimator.predict(candles, horizons) -> VolatilityForecast`. Emit current close-to-close realized volatility and forward forecasts for 1h, 4h, 1d, and 7d, each as return standard deviation and variance, with units, `as_of`, `available_at`, and optional interval bounds. Forecast targets are future realized variance over `[as_of, as_of+horizon)` and are never included in same-time features.

Inputs/features: causal log-return RV at multiple windows, EWMA variance (clustering-aware baseline), high/low range estimator, and lagged absolute-return/variance changes for sudden shifts. Candidate models: EWMA as a simple baseline; HAR-RV regression for interpretable multi-horizon persistence; optionally GARCH(1,1) as a comparator. Fit/calibrate only on earlier contiguous windows; roll forward chronologically with a purge at least as long as each target horizon. Test sudden-change behavior separately with synthetic shock fixtures.

## Validation, leakage, and consumption

Use walk-forward folds with immutable chronological ordering; do not random-shuffle. At every fold, fit scalers, thresholds, model parameters, and probability calibration on training data only. Ensure features at time `t` use bars whose `close_time <= t`; join derivative observations only when `available_at <= t`; do not use realized funding fields absent verified settlement semantics. Gaps terminate feature windows. Evaluate regime macro-F1/balanced accuracy against a declared labeling protocol, Brier score/log loss and calibration error for probabilities, and transition delay/persistence diagnostics. Regime labels are not objectively observable, so report results against both simple rule baselines and a carefully specified unsupervised stability analysis. Evaluate volatility with QLIKE, MAE/RMSE on variance, and interval coverage versus rolling RV and EWMA baselines, by horizon and volatility bucket. These are forecasting metrics, not trading or profitability results.

The strategy-selection layer may use probabilities, uncertainty, persistence, and volatility forecasts to rank or abstain among strategies. It must not use these outputs to override portfolio simulator hard controls. Position sizing, leverage, drawdown stops, kill switches, and order constraints remain in the simulator/risk-control layer; intelligence outputs are advisory features only.

## Proposed interfaces and implementation status

The first implementation is in `crypto_bot/intelligence/regime.py` and `crypto_bot/intelligence/volatility.py`, with common timestamp/gap validation in `_validation.py`. Both components are independent and import no simulator code. The regime baseline emits normalized heuristic probabilities, entropy uncertainty, a transition fallback, and directional persistence proxy; its thresholds are configurable and explicitly uncalibrated. The volatility baseline emits rolling realized volatility plus EWMA forecast standard deviations at requested horizons. Synthetic tests cover causal timestamps, probability normalization, horizon scaling, and rejection of gaps, duplicates, naive timestamps, and invalid horizons. These baseline outputs are not trained models.

Next add a versioned training-data/feature manifest and reproducible walk-forward trainer behind an explicit command/authorization gate. Only after separate approval add chronological forecasting experiments; historical portfolio evaluation remains separately gated and is not part of component validation.

No model training, historical trading evaluation, frozen-data modification, holdout access, or profitability assessment was performed for this review.
