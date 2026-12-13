# Athena 2.0 BTC market data specification

**Status:** discovery contract; no model, strategy, or dataset implementation is authorized by this document. **Compatibility baseline:** completed 15-minute bars, UTC open-time labels, long/short linear USDT accounting.

## Decision: instrument to collect

**Recommended target:** Binance USDⓈ-M BTCUSDT perpetual futures, contract symbol `BTCUSDT`, linear USDT-margined perpetual (not BTC-margined COIN-M and not spot). The symbol alone does not identify the market. Require the source market path and contract metadata as provenance for every delivery. This target fits Athena’s existing long/short simulator: quantities are in BTC, notional/P&L/collateral are modeled in USDT, and the engine already models leverage, short positions, fees, slippage, and funding. This is a compatibility recommendation, not a finding about the market represented by existing CSVs.

The engine currently uses candle closes for marks and a continuous elapsed-time funding approximation; the Portfolio Simulator and Phase 9 replay do not reproduce the exact historical mark used for each exchange funding debit. Actual settlement events and mark series are required before any claim of exchange-faithful historical economics. The simulator’s contract should be extended only after the handoff data is validated; this milestone does not change it.

## Mandatory data contract

### Primary tape

Collect `BTCUSDT` **USDⓈ-M perpetual 15m trade-price klines**, beginning `2019-12-31T00:00:00Z` (the first timestamp in the existing research tape) through `2026-12-01T00:00:00Z` exclusive, or the latest complete UTC month available if newer at download time. Record the actual first and last rows and do not claim unavailable data. Preserve every monthly source archive and companion checksum.

Official source: Binance Public Data, path family `data/futures/um/monthly/klines/BTCUSDT/15m/`; exact archive name `BTCUSDT-15m-YYYY-MM.zip`, companion `BTCUSDT-15m-YYYY-MM.zip.CHECKSUM`. Daily files can be used for the open/current month. These archives are from the USD-M `/fapi/v1/klines` family; Binance documents that spot files have a separate `/api/v3/klines` source and that spot timestamps changed to microseconds in 2025, while USD-M futures examples use milliseconds. See [Binance Public Data format and paths](https://github.com/binance/binance-public-data#data-information) and [USDⓈ-M Futures market-data API](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Kline-Candlestick-Data).

Raw source kline columns, in source order: `open_time, open, high, low, close, volume, close_time, quote_volume, trade_count, taker_buy_base_volume, taker_buy_quote_volume, ignore`. Keep raw files immutable. Canonical normalized columns are specified in `reports/athena_ai_data_schemas/athena2_btc_15m_candle.v1.schema.json` (JSON Schema, one record per candle); at minimum retain all source columns except `ignore`, which is preserved as raw-only metadata. Units: timestamps are Unix milliseconds in source; normalized timestamps are ISO-8601 UTC strings ending `Z`; prices and quote volume are USDT; base volume and taker-buy base volume are BTC; counts are integers. The bar is trade-derived, with OHLC over trades in `[open_time, close_time]`; open-time labels are UTC, and expected interval is 900,000 ms. Do not shift close times into labels.

### Perpetual funding settlements

**Mandatory for a perpetual-market financial dataset:** realized `BTCUSDT` USD-M funding records from contract inception through the same end bound as candles. Use Binance Public Data monthly `fundingRate` archives when available and reconcile coverage/records against the official [`GET /fapi/v1/fundingRate`](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-History) endpoint. Keep event-time milliseconds, symbol, realized rate, any source-provided mark price/type, source response/archive, and distinguish actual payable settlements from estimates. Do not convert an 8-hour rate into invented 15m events. Funding schedules can vary; preserve the observed settlement times. If the official retained history cannot satisfy the interval, report the exact uncovered range; never interpolate it.

### Date and revision handoff rules

Use the dates above as UTC half-open coverage `[2019-12-31T00:00:00Z, 2026-12-01T00:00:00Z)`. At delivery, replace the end with the actual latest complete source interval/month and list missing months. Binance states archive files can be updated and publishes `.CHECKSUM` sidecars; record retrieval UTC and the exact archive checksum rather than treating an archive as immutable forever. [Source archive checksums and update notes](https://github.com/binance/binance-public-data#checksum).

## Additional data priorities

| Data | Priority | Exact request | Why / boundary |
|---|---|---|---|
| Funding rates | **Essential** | USD-M `BTCUSDT` realized funding events, full available history | Required to model perpetual carry. Keep settlement event records; no fixed 8h assumption. |
| Trade volume and taker-buy volume | **Essential** | In primary 15m klines: base/quote volume, trade count, taker-buy base/quote volume | Basic activity and directional flow features; already supplied by official kline rows. Do not separately collect trades for milestone 1. |
| Mark price | **Recommended** | USD-M `BTCUSDT` mark-price klines, preferably 1m; same overlap and end as primary data | Perpetual risk/liquidation reference; distinguishes trade price from mark. Not currently consumed by the simulator. Source family `/fapi/v1/markPriceKlines`; archive category `markPriceKlines`. |
| Open interest | **Recommended, conditional on coverage validation** | USD-M `BTCUSDT` daily `metrics` archives at native 5m resolution where present; preserve original cadence and create-time semantics | Useful positioning context, but official REST open-interest statistics history is limited to the latest 30 days. Archive coverage, units, gaps, and timestamp semantics must be validated; never forward-fill to 15m as if observed. |
| Index price | **Recommended** | USD-M `BTCUSDT` index-price klines, preferably 1m | Context for basis and mark construction; optional model feature until validated. Source family `/fapi/v1/indexPriceKlines`. |
| Premium index | **Recommended** | USD-M `BTCUSDT` premium-index klines, preferably 1m | Basis/funding context; avoid leakage from values not available at signal time. Source family `/fapi/v1/premiumIndexKlines`. |
| Order book | **Optional, defer** | No first-milestone download | High volume, changing schema, and snapshot/delta reconstruction complexity. OHLCV already supports baseline experiments. Revisit only for a stated microstructure question. |
| Liquidations | **Unnecessary for first milestone** | Do not collect | Not required for first AI data baseline; public historical coverage/completeness is not assumed. It is not a substitute for mark prices or actual executions. |

Official USD-M market-data documentation lists mark, index, premium-index klines, funding history, and open-interest endpoints; historical availability is not uniform across endpoints. The open-interest-statistics endpoint states only the latest month is available. Check each monthly/daily archive and official endpoint for the requested period at acquisition time. Binance’s archive scripts identify the separate mark-price kline archive family, while open-interest metrics archives have known timestamp/coverage anomalies; treat source presence as candidate evidence, not completeness. [USDⓈ-M market-data API catalog](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api), [official Binance public-data archive scripts](https://github.com/binance/binance-public-data/tree/master/python), [official USD-M metrics timestamp issue](https://github.com/binance/binance-public-data/issues/491), [official archive metrics issue index](https://github.com/binance/binance-public-data/labels/Futures).

## Handoff layout and machine-readable files

Use one immutable delivery root per retrieval, with no silent overwrites:

```text
data/handoff/binance_usdm_btcusdt_YYYYMMDD/
  manifest.json
  raw/futures/um/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-YYYY-MM.zip
  raw/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-YYYY-MM.zip
  raw/futures/um/monthly/markPriceKlines/BTCUSDT/1m/...
  raw/futures/um/monthly/indexPriceKlines/BTCUSDT/1m/...
  raw/futures/um/monthly/premiumIndexKlines/BTCUSDT/1m/...
  raw/futures/um/daily/metrics/BTCUSDT/...
  normalized/candles_15m.csv
  normalized/funding_events.csv
  normalized/mark_1m.csv                 # if supplied
  normalized/index_1m.csv                 # if supplied
  normalized/premium_index_1m.csv         # if supplied
  normalized/open_interest_native.csv    # if supplied
  checksums.sha256
```

Use UTF-8 CSV with a header, decimal values as finite base-10 strings, UTC timestamps, LF or CRLF accepted, no locale separators, no NaN/Infinity, and no inferred rows. Keep original ZIPs and checksums so normalized data can be reproduced. `reports/athena_ai_data_schemas/athena2_market_data_manifest.v1.schema.json` validates provenance/coverage and `reports/athena_ai_data_schemas/athena2_market_data_manifest.template.json` is the handoff template. Candle schema is `reports/athena_ai_data_schemas/athena2_btc_15m_candle.v1.schema.json`.

The manifest must record venue, market type, contract name/type, symbol, settlement/margin asset, endpoint/archive category, source URLs, retrieval UTC, source archive names and publisher checksums, local raw and normalized SHA-256, schema/version, timestamp unit and interval, inclusive/exclusive UTC coverage, row counts, gaps/duplicates/rejects, completeness status, and known caveats. Source provenance cannot be inferred later from filename or `BTCUSDT` alone.

## Validation and fail-closed quality rules

1. **Market identity:** require `venue=binance`, `market_type=usdm_perpetual`, `symbol=BTCUSDT`, `contract_type=perpetual`, `margin_asset=USDT`, and `quantity_unit=BTC`. Reject spot, COIN-M, quarterly contracts, unknown market, mixed instruments, or absent metadata.
2. **Checksums/provenance:** verify publisher `.CHECKSUM` on every raw archive and record independent SHA-256. Reject checksum mismatch. Keep original bytes; normalization must not overwrite raw evidence.
3. **Timestamp:** require finite integer milliseconds in raw source (or ISO UTC in canonical); enforce UTC 15m open boundary (`timestamp_ms % 900000 == 0`) and the source close-time convention. Do not guess seconds/milliseconds/microseconds; compare to the manifest and reject ambiguous units. Sort only after preserving original order and reporting disorder; do not silently repair.
4. **Duplicates:** identical duplicate records are still a data defect; report their timestamps and reject pending explicit source reconciliation. Conflicting duplicates are fatal. Never silently keep-first/last.
5. **Missing bars:** expected timestamps are previous open + 15 minutes. Emit every missing interval/range and reject a purported continuous dataset unless an explicit gap is documented and accepted. Do not forward-fill, interpolate, synthesize candles, or let indicators cross an undocumented gap.
6. **Incomplete candle:** include only finalized candles ending no later than the declared as-of UTC time. Record the acquisition cutoff; reject current/in-progress bars from historical training files.
7. **OHLCV:** finite positive OHLC; `high >= max(open,low,close)`; `low <= min(open,high,close)`; volumes nonnegative; quote volume nonnegative; trade count a nonnegative integer; taker-buy volume between zero and total volume within documented precision. Reject invalid rows, do not clip.
8. **Series alignment:** keep each source’s native cadence and event semantics. Join features only using observations available at/before decision time. Funding becomes known/realized at its settlement event; do not leak a future realized rate into earlier rows. For lower-frequency metrics, include both observation time and publication/availability time; no backward-fill. Keep feature time separate from label horizons.
9. **Signals:** signal candle open must map to exactly one source candle; `available_at` must be at/after source candle close. Forward outcomes and post-signal fields are labels/audit only, never features. Purge overlapping future horizons across train/validation boundaries.
10. **Gaps/invalids:** record exact rejected row number, timestamp and reason; acceptance is fail-closed. No silent fill, repair, market substitution, or regenerated historical signals.

## Prioritized download checklist

1. **Obtain first:** Binance USD-M BTCUSDT perpetual monthly 15m klines, `2019-12-31` through `2026-11-30` inclusive (monthly archives from `2019-12` through `2026-11`; include only intervals in requested bounds). Verify all `.CHECKSUM` sidecars and retain raw ZIPs.
2. **Obtain with the candles:** realized USD-M BTCUSDT monthly funding-rate event archives for all available periods beginning at contract inception / earliest official archive through `2026-11-30`. Cross-check `fundingTime` and `fundingRate` records with paginated official `/fapi/v1/fundingRate`; log any availability or schema mismatch.
3. **Recommended next:** USD-M BTCUSDT 1m mark-price klines for the same candle coverage where source archives exist; list exact missing files/ranges.
4. **Recommended next:** USD-M BTCUSDT index-price and premium-index 1m klines for the same coverage where available.
5. **Recommended after history check:** USD-M BTCUSDT native-resolution open-interest/metrics files. Preserve source observation and publication semantics; first determine exact available range and missing days before transfer.
6. Do not obtain order-book, liquidation, individual trades, spot, or COIN-M datasets for this first handoff.
7. Place the files in the layout above, fill the manifest template, include raw checksums, and deliver the package for validation. No dataset is to be used for AI experiments until the market identity, source hashes, coverage and gaps pass validation.
