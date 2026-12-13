# Athena dataset inventory — 2026-12-13

| Dataset | Market identity | Coverage / size | Location | Validation |
|---|---|---|---|---|
| Existing frozen candles `tests/tests/combined.csv` | Unknown spot/futures; do not infer from BTCUSDT | 232,608 15m bars, 2019-12-31 00:00 to 2026-08-19 23:45 UTC; one previously audited 96-bar gap | Repository; frozen | SHA-256 `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d` |
| Existing frozen research signals `reports/independent_signal_research_gap_parity_2026-11-05/signals.csv` | Inherits unknown source market identity | 51,292 signals; four strategy families; 2019-12-31 to 2026-08-19 UTC | Repository; frozen | SHA-256 `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7` |
| New trade klines | Binance USDⓈ-M BTCUSDT perpetual | 233,760 15m rows; 2020-01-01 to 2026-08-31 UTC | `G:\Athena's Datasets\binance_usdm_btcusdt_20261213` | No duplicates, reorder, gaps, or invalid OHLCV; publisher checksums verified |
| New funding archives | Binance USDⓈ-M BTCUSDT perpetual | 7,305 records; 2020-01 through 2026-08 | Same G: package | Archive checksum and ordering pass; `calc_time` vs actual `fundingTime` unverified |
| New mark/index/premium series | Binance USDⓈ-M BTCUSDT perpetual | 1m, 2020-01-01 to 2026-08-31; 3.49m / 3.49m / 3.49m records | Same G: package | No duplicates/reordering/invalid fields; gaps are enumerated, no fills |
| Open interest / liquidations | Not acquired | Metrics archive probes show later/irregular OI availability; USD-M liquidation probe unavailable | — | Deferred; details in acquisition report |
| BTCUSDT 1m trade candles | Official archive probe succeeded; not acquired | Sample checksum object exists for 2020-01 | — | Deferred optional extension |

The new perpetual package is distinct from the market-identity-unknown research inputs. It is not merged with or substituted for the frozen research data. See [acquisition report](athena_btc_data_acquisition_report.md) and [data specification](athena_ai_data_specification.md).
