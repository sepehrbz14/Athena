# Athena 2.0 BTC data handoff: prioritized download checklist

Market selection is explicit: **Binance USDⓈ-M BTCUSDT perpetual**, not spot or COIN-M. Primary archive source is [Binance Public Data](https://data.binance.vision/) and its [official download scripts/format notes](https://github.com/binance/binance-public-data/tree/master/python). Keep all raw archives and publisher `.CHECKSUM` files; validate them before normalization.

## 1. Required: 15-minute trade klines

- Market: USDⓈ-M Futures (`um`), symbol `BTCUSDT`, interval `15m`, category `klines`.
- Coverage request: `2019-12-31T00:00:00Z` inclusive to `2026-12-01T00:00:00Z` exclusive. At handoff, extend through the latest complete UTC month available and write the actual range in `manifest.json`.
- Monthly objects: `data/futures/um/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-YYYY-MM.zip`, plus `.zip.CHECKSUM`. Daily files only for the most recent not-yet-complete month if necessary.
- Download every month from `2019-12` through `2026-11`, retain boundary rows and clip only in normalized outputs to requested half-open bounds.
- Raw source schema: 12 Binance kline columns (`open_time,open,high,low,close,volume,close_time,quote_volume,trade_count,taker_buy_base_volume,taker_buy_quote_volume,ignore`). Keep the raw archive unchanged; normalize to the candle schema in `reports/athena_ai_data_schemas/athena2_btc_15m_candle.v1.schema.json`.
- Store under `raw/futures/um/monthly/klines/BTCUSDT/15m/`; normalized file `normalized/candles_15m.csv`.

## 2. Required: realized funding events

- Market: USDⓈ-M Futures perpetual, `BTCUSDT`; category `fundingRate`.
- Coverage: earliest retained official funding event through `2026-11-30T23:59:59.999Z`; report any unavailable prefix or gaps.
- Obtain monthly archive files and publisher checksums from `data/futures/um/monthly/fundingRate/BTCUSDT/` where present; preserve exact archive naming as downloaded. Cross-check paginated [`GET /fapi/v1/fundingRate`](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-History) responses using `symbol=BTCUSDT`, explicit inclusive millisecond `startTime`/`endTime`, and a recorded limit. Save response bytes and retrieval times.
- Keep `funding_time` (UTC), `funding_rate`, symbol, optional source `mark_price` and `funding_rate_type`. Never synthesize 15-minute funding rows or assume an invariant 8-hour schedule.
- Store under `raw/futures/um/monthly/fundingRate/BTCUSDT/`; normalized file `normalized/funding_events.csv`, validated against `reports/athena_ai_data_schemas/athena2_funding_event.v1.schema.json`.

## 3. Recommended: mark/index/premium context

These are recommended for risk and basis context, not a blocker for initial OHLCV-only feature experiments. Do not mix them into price candles.

- Market: USDⓈ-M Futures, `BTCUSDT`, 1-minute intervals.
- Series: `markPriceKlines`, `indexPriceKlines`, `premiumIndexKlines`.
- Coverage request: same `[2019-12-31, 2026-12-01)` UTC window, but record source availability as actually returned. Binance’s official archive scripts use separate futures-only market families and daily/monthly archive paths; check each requested date and publisher checksum. Known source gaps are possible.
- Objects follow `data/futures/um/{monthly|daily}/{series}/BTCUSDT/1m/` and `BTCUSDT-1m-YYYY-MM.zip` for monthly; daily names include `YYYY-MM-DD`. Retain absent-file inventory.
- Store raw files under matching directories and normalized files as `mark_1m.csv`, `index_1m.csv`, `premium_index_1m.csv`. Preserve native open-time and close-time fields. Record observation and availability time; no backward-fill into earlier decisions.
- Validate normalized rows against `reports/athena_ai_data_schemas/athena2_derivative_observation.v1.schema.json`.

## 4. Recommended only if its history validates: open interest

- Market: USDⓈ-M Futures metrics, `BTCUSDT`, native 5-minute records where available. Request the same date window but do not assume complete coverage.
- Check daily `metrics` archives under `data/futures/um/daily/metrics/BTCUSDT/`; keep every archive/checksum and exact source header. The official open-interest statistics REST endpoint documents only the latest month of history, so it is not a full-history substitute. If archive coverage or timestamp/units cannot be established, mark OI unavailable and omit it; do not purchase a substitute without separately approving a provider.
- Preserve source-native `create_time`/timestamp, `sum_open_interest`, `sum_open_interest_value`, units, and any source availability evidence. Do not resample or forward-fill. Note known timestamp-label/duplicate-record issues in the official archive issue history and validate each day independently.
- Store normalized observations as `normalized/open_interest_native.csv`; preserve native availability and source file in every row.

## 5. Do not collect for this handoff

- No spot candles, COIN-M futures, quarterly contracts, individual trades, order-book data, or liquidation data.
- No extra symbols.
- No fabricated or filled observations.

## Delivery checks

1. Copy raw archives and source checksums into `data/handoff/binance_usdm_btcusdt_YYYYMMDD/raw/...`.
2. Fill `reports/athena_ai_data_schemas/athena2_market_data_manifest.template.json` once per package; include one `files[]` entry per archive and each normalized file, publisher checksum result, SHA-256, row count, coverage, and gaps.
3. Keep source market metadata proving USD-M perpetual identity; symbol text alone is insufficient.
4. Validate the manifest and normalized files against the schemas in `reports/athena_ai_data_schemas/`.
5. Record every absent source archive/date and every missing candle/funding interval. Deliver the package without modifying the existing frozen research files.

See [the full data contract](athena_ai_data_specification.md) for parsing, quality, availability-time and no-synthetic-fill rules.
