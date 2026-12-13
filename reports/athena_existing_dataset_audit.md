# Athena existing BTC dataset audit

**Audited checkout:** `7b365315d02f2788d471540262e207a4b7bdfa70` on the dedicated discovery branch. **Method:** streamed both named frozen CSVs as UTF-8/CSV, validated row-level fields and temporal sequence, independently checked every signal's candle index/open timestamp/availability time against `combined.csv`, and calculated raw SHA-256. No frozen file was changed, rewritten, or regenerated.

## Verified dataset inventory

| File | Rows | SHA-256 (raw bytes) | Exact timestamp coverage (UTC) |
|---|---:|---|---|
| `tests/tests/combined.csv` | 232,608 candles | `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d` | `2019-12-31T00:00:00Z` through `2026-08-19T23:45:00Z` candle opens |
| `reports/independent_signal_research_gap_parity_2026-11-05/signals.csv` | 51,292 signal rows | `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7` | `2019-12-31T14:30:00Z` through `2026-08-19T21:30:00Z` signal candle opens |

Both files are UTF-8, headered CSV with CRLF line endings. Hashes above apply to exact repository bytes, including CRLF. Do not normalize these files in place.

## Candle file findings

Actual header: `timestamp,open,high,low,close,volume`. `timestamp` contains integer-valued Unix epoch **milliseconds** serialized with a `.0` suffix (for example `1577750400000.0`); rows are UTC 15-minute candle **open** times. Athena's loader accepts numeric seconds/milliseconds or ISO timestamps and constructs UTC datetimes; `Candle` and README define open-time labeling.

Verified counts: 232,608 rows; first open `2019-12-31T00:00:00Z`; last open `2026-08-19T23:45:00Z`; 0 duplicate timestamps; 0 out-of-order timestamps; 0 invalid timestamp/OHLCV/alignment records under the checks described below. Exactly one interval gap occurs: previous candle open `2025-08-13T23:45:00Z`, next open `2025-08-15T00:00:00Z`, **96 missing 15-minute intervals**. No other gaps were found. No bars were synthesized across it.

All observed timestamps are on 15-minute UTC boundaries. Every row has positive finite OHLC, nonnegative finite volume, and high/low bounds that contain open, close, and low/high respectively. Dataset contains no close time, quote volume, trade count, taker-buy volume, funding, mark, or instrument metadata columns.

## Market identity: unknown from this repository evidence

**Verified:** filename/path says BTCUSDT; format and time alignment are compatible with Binance-style kline data. Repository README says a bundled `BTCUSDT-15m-2020-01-01.zip` archive has matching timestamps and a close-time 14m59.999s after open. The test that asserts this behavior only verifies timestamp alignment. `combined.csv` itself contains no venue, market type, contract type, settlement/margin asset, endpoint, or download provenance. The signals README also only names `combined.csv` as input. The original source archive may share a generic `BTCUSDT-15m-YYYY-MM-DD.zip` filename and the audit does not establish whether it came from `/api/v3/klines`, `/fapi/v1/klines`, or another vendor.

**Conclusion:** neither spot nor USD-M futures can be verified; do not label this dataset futures because its symbol is BTCUSDT, and do not assume the timestamp-only archive test establishes market type. Treat both existing files as **market-unidentified research data** pending external provenance. They can support code/data-pipeline experiments and reproduce the recorded signal-capture run, but are not an acceptable market-identified target dataset for financial conclusions or market-specific model training.

## Signal file findings

There are 51,292 unique sequential signal IDs and four families: mean reversion 27,969; breakout 16,288; momentum 4,809; trend following 2,226. `ensemble_selected=True` for 28,757 rows and `False` for 22,535. Multiple strategies may emit on one candle; 17,565 repeated candle timestamps are therefore not duplicate signal records. All three embedded JSON fields (`features`, `forward_outcomes`, `feature_readiness`) parse in every row.

Actual columns and meaning:

| Column(s) | Meaning / use |
|---|---|
| `signal_id` | Unique row ID; not a market event ID. |
| `candle_index`, `timestamp` | Zero-based row index and candle **open** timestamp in `combined.csv`; every row matched both exactly. |
| `available_at` | Signal availability time; every row is exactly 15 minutes after its candle open (the source bar close). |
| `strategy`, `direction`, `confidence` | One of four strategy outputs, side and captured score. |
| `regime`, `regime_allowed`, `ensemble_selected` | Captured regime/gating/ensemble decisions. |
| `reference_price`, `stop_price`, `take_profit` | Captured price references; every reference price equals the source candle close. |
| `features` | JSON object of captured strategy features, including price/volume-derived indicators. |
| `forward_outcomes` | JSON future-horizon outcomes, MFE/MAE and censoring status. **Label-only; direct leakage if used as input features.** |
| `gap_before_signal`, `gap_id`, gap endpoints/count, warm-up progress | Gap and post-gap readiness metadata. |
| `feature_readiness` | JSON readiness flags for ATR, 1h trend and regime. |

The recorded signal README documents the capture as research-only, with signals available at bar close, and horizons 1/4/16/96 contiguous bars. It says gap handling resets market-derived feature history and censors outcomes at a gap while preserving portfolio state. The signal file marks 7,897 post-gap signals with gap ID `1` and `96` missing intervals; 4,315 of those are ensemble-selected. `gap_before_signal` is false on the post-gap emitted signals; consumers should use the gap ID/endpoints rather than interpreting that Boolean alone.

## Suitability and missing information

The files are internally consistent and sufficient to reproduce the historical 15m research signal capture. They are **not sufficient for the first market-specific AI data handoff** because market identity and raw source provenance are absent; the candle series lacks quote/taker/trade-count fields; and there are no actual funding settlements, mark/index/premium or open-interest observations. Without these, a model cannot distinguish spot/perpetual context, see realized carry/derivatives positioning, or learn whether trade-price bars reflect executable/valuation prices. Existing funding defaults and continuous accrual are simulator approximations, not recovered exchange records.

Use the existing signals only as frozen research evidence with their original hashes. Exclude `forward_outcomes` and any future-derived fields from predictors; use those outcomes only as explicitly defined labels, with time-based splits purged across the maximum 96-bar lookahead. Do not train or score a deployed market model against unverified market type or treat the four strategies' outputs as ground-truth market labels.

## Reproducibility notes

Previous inventory claims were verified: 232,608 candles; 51,292 signals; four strategy families; one 96-interval gap from August 13 to August 15, 2025. Strategy family counts match `reports/independent_signal_research_gap_parity_2026-11-05/README.md` and `run_metadata.json`, but were also recounted directly from `signals.csv`. The exact hashes above are the baseline for preserving these files.

The next handoff contract, source recommendations, validation policy and acquisition date bounds are in [athena_ai_data_specification.md](athena_ai_data_specification.md), with JSON Schema and manifest templates in `reports/athena_ai_data_schemas/`.
