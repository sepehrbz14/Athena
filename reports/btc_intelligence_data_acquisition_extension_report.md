# BTC Intelligence Data Acquisition — Post-August 2026 Extension

## Acquisition result and gate

Retrieved 2026-12-22 from the official Binance USD-M monthly archive. The extension has exactly three complete months: 2026-09, 2026-10, and 2026-11. The latest complete archive ends 2026-11-30 23:45 UTC. December was not included because the month is incomplete. The extension therefore **does not satisfy** the required 12 months. No volatility forecasts or validation scores were run, and the frozen independent-validation candidates/method were not changed.

Package: `G:\Athena's Datasets\binance_usdm_btcusdt_post_august_20261222`. It contains three original raw ZIPs and publisher `.CHECKSUM` sidecars, normalized 15m CSV, source inventory, market manifest, quality/coverage reports, SHA-256 manifest, and compatibility/gate reports. Each of the three publisher checksums verified. Package files are independently hashed in `checksums.sha256`.

## Coverage and integrity

- Market: Binance USD-M BTCUSDT perpetual, linear USDT margin; native 15m trade klines.
- Coverage: `[2026-09-01T00:00:00Z, 2026-12-01T00:00:00Z)`; 8,736 rows.
- Duplicates: 0. Out of order: 0. Missing 15m intervals: 0. Invalid OHLCV: 0.
- Existing package: 233,760 rows through 2026-08-31 23:45 UTC; source CSV SHA-256 `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`.
- Extension normalized CSV SHA-256: `91157c8fc5075ce4267db1eb495296206f305d231ec66c9ed9bf0088f8da48dc`.
- Boundary: extension begins exactly 900,000 ms after the prior last candle; no overlap and no boundary gap. The files remain separate.

Three archive SHA-256 values (identical to publisher checksums): September `e879fa6903fd905201bd1f59e456773638cdf8c13848da79331cee89b0046964`; October `4c146566bbff66b73f4058120be7d2188d7cef4d2fd7c0deab8308233de80b85`; November `d90179e3b841e91700c1ff755417895982d927784e40aee171a867f4d5e2bc1c`. Exact URLs and retrieval time are in external `reports/source_inventory.json`; normalized coverage diagnostics are in `reports/coverage_validation.json`.

## Reproduction

From the repository root:

```powershell
python tools/acquire_btc_market_data.py --output "G:\Athena's Datasets\binance_usdm_btcusdt_post_august_20261222" --start-month 2026-09 --end-month-exclusive 2026-12 --series klines
python tools/validate_btc_dataset_extension.py --existing "G:\Athena's Datasets\binance_usdm_btcusdt_20261213" --extension "G:\Athena's Datasets\binance_usdm_btcusdt_post_august_20261222"
```

The first command preserves archive bytes and checks each publisher checksum before normalization. The second verifies candle semantics, timestamp alignment, within-file continuity, full package hashes, and exact cross-package boundary; it writes compatibility and gate reports. It does not merge data or run forecasts.

## Provenance separation and recommendation

The extension is ordinary acquired research data and is not a restricted prospective holdout. No restricted data was searched or accessed. The old dataset remains unchanged; development/previous validation rows remain identifiable by their original source and commit. This extension covers only three months, so the frozen independent-volatility experiment **cannot begin**. Obtain at least nine more complete consecutive months (September 2026 through August 2027 total) before reassessing the time-coverage gate, and still require at least 100 high-volatility validation origins under the frozen minimum. Continue to report inconclusive condition strata if that count is not met. Do not treat this three-month extension as a new evaluation split.


## Maintenance and independent backup (2026-12-22)

Both this package and the original BTC package were copied to D: and passed full package-manifest, source-to-backup, and restore-to-new-location SHA-256 checks. The complete file counts were 15/15 for this extension and 811/811 for the original package. See [the consolidated data-maintenance report](btc_independent_validation_data_maintenance_20261222.md) for backup paths, recovery instructions, cumulative acquisition commands, and the unchanged 3/12-month gate. No complete December archive was included.
