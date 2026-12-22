# Athena BTCUSDT USD-M data acquisition report

**Acquisition date:** 2026-12-13 UTC. **Repository source:** `b1c7a99648b8d3a41b89f20ff77e6d211929a378` specification, with the acquisition pipeline added on the dedicated acquisition branch. **Package:** `G:\Athena's Datasets\binance_usdm_btcusdt_20261213` (dataset-only; not committed to Git).

## Scope and source

Acquired official Binance Public Data `futures/um` monthly archives for linear USDⓈ-M perpetual `BTCUSDT`, from January 2020 through August 2026 inclusive. The December 2019 monthly object returned HTTP 404 for all five series; first actual observations are 2020-01-01. This gives about 6 years 8 months of overlapping coverage, within the requested 5–8 year target. The range ends in the audited historical domain; no later market data was requested.

Core/reference series acquired: trade-price 15m klines, funding-rate archives, mark-price 1m klines, index-price 1m klines, and premium-index 1m klines. Each raw monthly ZIP was hashed and compared with the official `.CHECKSUM` before being stored; raw ZIP bytes and publisher sidecars are preserved. Normalized CSVs, a manifest, an 809-line SHA-256 file manifest, and coverage reports are stored separately under `G:`. Binance documents distinct spot and futures archive families and their source API endpoints in [Binance Public Data](https://github.com/binance/binance-public-data); the requested archives are under the official [USDⓈ-M futures archive](https://data.binance.vision/data/futures/um/monthly/).

## Verified validation results

| Series | Rows | First UTC observation | Last UTC observation | Duplicates / out of order | Missing intervals | Invalid rows |
|---|---:|---|---|---:|---:|---:|
| Trade klines, 15m | 233,760 | 2020-01-01 00:00 | 2026-08-31 23:45 | 0 / 0 | 0 | 0 |
| Mark price, 1m | 3,493,385 | 2020-01-01 00:00 | 2026-08-31 23:59 | 0 / 0 | 13,015 | 0 |
| Index price, 1m | 3,487,620 | 2020-01-01 00:00 | 2026-08-31 23:59 | 0 / 0 | 18,780 | 0 |
| Premium index, 1m | 3,494,679 | 2020-01-01 00:00 | 2026-08-31 23:59 | 0 / 0 | 11,721 | 0 |
| Funding archive records | 7,305 | 2020-01-01 00:00 | 2026-08-31 16:00:00.001 | 0 / 0 | no detected timestamp gap | 0 |

There were no duplicate or out-of-order timestamps. Kline timestamps are Unix milliseconds and align to their respective interval open boundaries. Price OHLC fields were finite and respected OHLC bounds; volume fields were finite and nonnegative. Premium-index values were correctly allowed to be signed. Every source gap is recorded with the surrounding observed times and missing-interval count in the external `reports/coverage_validation.json`; none were filled.

Exact 1-minute to 15-minute open-time matching: mark 232,893 of 233,760 (99.63%); index 232,509 (99.46%); premium 232,978 (99.67%). These figures identify missing reference points at trade-bar opens only. The three 1-minute reference series share 3,480,279 exact timestamp rows. Detailed overlap results are in the package validation JSON.

## Funding timestamp limitation

The monthly funding archives provide `calc_time`, `funding_interval_hours`, and `last_funding_rate`. The raw fields and millisecond `calc_time` were preserved; the normalized field is explicitly named `calc_time_ms` and is not relabeled as an exchange settlement time. A requested cross-check against Binance `GET /fapi/v1/fundingRate` was blocked by Binance’s service response: “Service unavailable from a restricted location” citing eligibility. Therefore the archive’s `calc_time` to API `fundingTime` equivalence is **not verified**. Keep funding chronology provisional for exact settlement accounting until the endpoint can be checked from an eligible environment. No funding rows were interpolated.

## Optional sources investigated

- **BTCUSDT 1m trade klines:** official monthly archive checksum probe succeeded for January 2020 (`.CHECKSUM` HTTP 200). Not included in this handoff to avoid expanding the core package; the same pipeline can add the series when execution/microstructure research is scheduled.
- **Open-interest metrics:** official daily archive checksum probes returned 404 for 2020-01-01 and 200 for 2021-12-01 and 2022-01-01. Although some history exists, its effective coverage starts later and the official archive issue tracker records missing five-minute records and timestamp-label changes. The REST statistics endpoint exposes only a recent window. It was not included because full-period completeness and point-in-time semantics cannot be asserted.
- **Liquidation snapshots:** the USD-M BTCUSDT daily archive probe for 2025-01-01 returned 404. No reliable, continuous official USD-M historical liquidation series was established; none was included.

## Existing frozen data and governance

The existing market-identity-unknown research CSVs remain separate and unmodified. Their original audit SHA-256 values remain the baseline: `combined.csv` `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d`; `signals.csv` `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7`. No historical portfolio evaluation, signal generation, model training, prospective holdout access, or M0–M4 change was performed.

## Reproduction and package references

Run `python tools/acquire_btc_market_data.py --output "G:\Athena's Datasets\binance_usdm_btcusdt_20261213"` from the repository checkout. The downloader is resumable, preserves source ZIP/checksum bytes, verifies publisher SHA-256, parses archives as streams, records unavailable archive objects, and writes normalized data and reports. The G: package README has file layout and detailed per-series counts. Package checksums are in `checksums.sha256`; schema validation of `manifests/manifest.json` passed against `reports/athena_ai_data_schemas/athena2_market_data_manifest.v1.schema.json`.

## CI verification

GitHub Actions run [49134732950](https://github.com/sepehrbz14/Athena/actions/runs/49134732950) completed on acquisition commit `62cdf8fe072f3f783caa8bd21dc403e14aa44ce5` and report commit `a46ec5f3c9c611952fddee3c4e6f5ed2347a5247`, on both Ubuntu and Windows with Python 3.13. Dependency installation, runner temporary-directory preparation, the complete regression suite, and synthetic acceptance artifact publication all succeeded on both platforms. The final report commit's published artifacts are [Ubuntu](https://github.com/sepehrbz14/Athena/actions/runs/49134732950/artifacts/16684459366) (artifact ID `16684459366`, SHA-256 `6080248d0a97ee1293c4d85db7f362379577ad3e688668855876c06456606e43`) and [Windows](https://github.com/sepehrbz14/Athena/actions/runs/49134732950/artifacts/16684488783) (artifact ID `16684488783`, SHA-256 `f2ff7d4c95779b8fe08025ea6a328f082c343cab4c3f1324717d4ae3538be56a`). These acceptance artifacts are test outputs and are separate from the BTC market-data package.

## Remaining limitations

1. Binance eligibility restrictions prevented official REST reconciliation of funding `calc_time`; settlement timestamp equivalence remains unresolved.
2. Mark/index/premium series have documented gaps; future use must honor them without filling.
3. Open-interest full-history quality and exact point-in-time availability are insufficiently established; liquidation history was not available from the probed USD-M path.
4. 1m trade klines are available but deferred; they are not needed to establish the requested 15m and reference-price baseline.
5. This is a verifiable market-data foundation, not a simulator upgrade or evidence of trading performance.

## Post-August 2026 extension

On 2026-12-22, the acquisition pipeline was run with `--start-month 2026-09 --end-month-exclusive 2026-12 --series klines`. The separate package at `G:\Athena's Datasets\binance_usdm_btcusdt_post_august_20261222` contains the three complete monthly BTCUSDT USD-M 15m archives for September, October, and November 2026. Each publisher `.CHECKSUM` matched. The normalized extension has 8,736 rows, zero gaps, duplicates, out-of-order rows, or invalid OHLCV. It starts at 2026-09-01 00:00 UTC and ends at 2026-11-30 23:45 UTC.

Compatibility validation compared the existing 233,760-row normalized series and extension without merging files. The old last open is 2026-08-31 23:45 UTC; the extension first open is exactly one 15-minute interval later. There are zero overlap rows and zero gaps across the boundary. The new package includes its own source inventory, checksums, manifest, coverage report, and compatibility/gate reports. The extension is only three months and does **not** satisfy the 12-month independent-volatility-validation gate. December is incomplete as of retrieval and was excluded. No forecasts or validation scores were run. See `reports/btc_intelligence_data_acquisition_extension_report.md` and the external package reports for exact hashes and reproduction commands.


## Independent-validation data maintenance

As of 2026-12-22, the reserved September 2026 onward extension contains three complete months (September-November), with nine months still required through August 2027. December remains incomplete and was excluded. The datasets and restore evidence are documented in [the maintenance report](btc_independent_validation_data_maintenance_20261222.md). Full package backups and restore comparisons passed on D:, independent of the G: source volume. No forecast, score, tuning, holdout access, or model change was performed.
