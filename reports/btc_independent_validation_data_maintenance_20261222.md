# BTC Independent Validation Data Maintenance — 2026-12-22

## Decision and current gate

The reserved independent-validation extension contains three eligible, consecutive complete months: September, October, and November 2026. December is incomplete as of 2026-12-22 and was not acquired or counted. The required coverage is September 2026 through August 2027, so the data gate remains **blocked**: 3 of 12 complete months are present and 9 more are required.

No volatility forecasts, validation scores, parameter tuning, model selection, strategy research, or portfolio evaluation were run. The extension remains separate from development data. No restricted prospective holdout was accessed.

## Packages and integrity

| Package | Location | Contents and result |
|---|---|---|
| Existing original BTC dataset | `G:\Athena's Datasets\binance_usdm_btcusdt_20261213` | 233,760 15m candles through 2026-08-31 23:45 UTC; preserved unchanged. |
| Post-August extension | `G:\Athena's Datasets\binance_usdm_btcusdt_post_august_20261222` | 8,736 candles, 2026-09-01 00:00 through 2026-11-30 23:45 UTC; three original monthly ZIP archives and publisher checksum sidecars. |
| Independent backup of original | `D:\AthenaDatasetBackups\btc-independent-validation\2026-12-22\original-btc-dataset` | 811 files; 1,273,015,413 bytes. |
| Independent backup of extension | `D:\AthenaDatasetBackups\btc-independent-validation\2026-12-22\post-august-extension` | 15 files; 1,452,963 bytes. |
| Full restore-check copies | `D:\AthenaDatasetBackups\btc-independent-validation\2026-12-22\restore-check` | Full copies restored from the D: backups and SHA-256 compared with their G: sources. |

G: and D: are distinct volumes. For the original package, all 810 entries in its internal `checksums.sha256` validated; source-to-backup and source-to-restored comparisons each matched 811/811 files. For the extension, all 14 internal checksum entries validated; both comparisons matched 15/15 files. The verification JSON is at `D:\AthenaDatasetBackups\btc-independent-validation\2026-12-22\backup-verification.json`, SHA-256 `dc06be51004c8c84e5d61f860f23f07a3dfb036a72ec9bc79d195d846813b507`.

The original normalized candle hash is `2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397`. The extension normalized candle hash is `91157c8fc5075ce4267db1eb495296206f305d231ec66c9ed9bf0088f8da48dc`. September, October, and November raw archive hashes matched their official publisher sidecars. The package reports contain the source URLs, retrieval time, monthly hashes, and row-level coverage diagnostics.

### Restore procedure

Keep the G: originals read-only. For a future recovery, copy one backup package to a new, empty restore directory with Robocopy, then compare per-file relative paths and SHA-256 values to the original package inventory or the package's `checksums.sha256` entries. The full restore check was already performed for both packages; do not overwrite either existing backup or source.

Example for an extension package:

```powershell
robocopy "D:\AthenaDatasetBackups\btc-independent-validation\2026-12-22\post-august-extension" "D:\AthenaDatasetBackups\restore-from-backup\post-august-extension" /E /COPY:DAT /DCOPY:DAT /R:2 /W:2
```

Robocopy exit codes 0–7 indicate that the copy completed (including differences copied); codes 8 or greater indicate failure. After restoring, verify every relative path against the source checksum inventory and run the extension validator. A restore is accepted only when every file hash matches and the package's own checksum manifest passes.

## Monthly acquisition procedure

Use the existing acquisition pipeline with explicit UTC month bounds. Each published extension should be a new, cumulative package beginning 2026-09; this preserves earlier packages and lets the validator count the entire reserved period. Advance the exclusive end bound only after a calendar month has closed and Binance has published its monthly archive. For example, after December 2026 has closed and its complete archive is available:

```powershell
python tools/acquire_btc_market_data.py --output "G:\Athena's Datasets\binance_usdm_btcusdt_post_august_202701XX" --start-month 2026-09 --end-month-exclusive 2027-01 --series klines
python tools/validate_btc_dataset_extension.py --existing "G:\Athena's Datasets\binance_usdm_btcusdt_20261213" --extension "G:\Athena's Datasets\binance_usdm_btcusdt_post_august_202701XX"
```

Replace `202701XX` with the actual retrieval date. The pipeline preserves downloaded ZIP and `.CHECKSUM` bytes, checks publisher SHA-256 before normalization, and records missing or rejected official archive objects in `reports/source_inventory.json`. The extension validator checks OHLCV, 15-minute alignment, order, duplicates, gaps, full calendar-month endpoints and counts, publisher-package SHA-256 inventory, and the exact boundary against the existing dataset. It reports cumulative complete months and remaining months. If an official month is unavailable or incomplete, do not count or publish it as eligible; preserve the failure record and retry after the source is available. Do not repair or synthesize rows.

For the next completed month, the cumulative request would be September–December 2026 (4/12 months), leaving 8 months. The original 2020–August 2026 package and all previous extension packages remain immutable. The existing `G:\Athena's Datasets` packages were not modified in this maintenance run.

## Current quality summary

- Market: Binance USD-M BTCUSDT linear perpetual, native 15-minute trade klines, UTC open timestamps in Unix milliseconds.
- Extension: 8,736 rows; 0 duplicate, out-of-order, missing-interval, or invalid-OHLCV records.
- Cross-package boundary: exactly 900,000 ms; zero overlap and zero boundary gap.
- Publisher ZIP checksum sidecars: all 3 verified.
- Package checksum manifests: all entries passed.
- New complete month acquired in this run: none; December was still open.

## Restrictions and next decision

September 2026 onward remains reserved for independent validation. Acquisition, checksums, completeness and continuity checks are permitted; forecasting, scoring, tuning and model-selection use are not. No holdout data, frozen research inputs, M0–M4 protocols, or model configurations were changed.

The independent-validation experiment must not begin until September 2026–August 2027 are all present as 12 continuous complete months. After that coverage gate passes, the frozen statistical high-volatility sample requirement must be assessed under its existing methodology. This report does not calculate that sample count. Do not weaken the 12-month or statistical requirement.


## Hosted CI

GitHub Actions run [51105435338](https://github.com/sepehrbz14/Athena/actions/runs/51105435338), on commit `c0c3d7a9eaf411164d6de958bcdd3755d06e5929`, passed the complete project regression suite on Ubuntu and Windows with Python 3.13. Both jobs completed dependency installation, workspace temporary-directory setup, full test discovery, and synthetic acceptance artifact publication successfully. No tests were skipped or weakened.
