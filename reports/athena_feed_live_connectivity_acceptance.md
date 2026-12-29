# Athena Feed Live Connectivity Acceptance

**Scope:** Public Binance USD-M Futures `BTCUSDT` 15-minute klines. No credentials, private endpoints, account calls, orders, paper trading, models, or portfolio operations were used.

## Result

Live connectivity and capture are demonstrated. The primary observation ran for **3,601.40 monotonic seconds from first successful connection**. The WebSocket was connected for **3,591.46 seconds**; it had one approximately 9.83-second interruption, followed by a successful reconnect. The run captured actual Binance stream frames and four finalized candles. All four were persisted once, in order, with no candle gap reported. The append-only capture and checkpoint verify.

This is an operational feed acceptance result. It is not evidence of strategy quality, predictive value, or profitability. A single hour does not characterize long-run availability.

## Source and runtime

- Branch: `codex/prospective-feed-live-connectivity-acceptance`
- Base: `bc2366b07b288cb2aada399412d881ae200de4cb`
- Feed close-time correction: `8847f63bf246e91e7742cab402abc9796aad31a5`
- Final observation runner: `a9b6b08a42707d0983637ea0d78eec851cc134fd`
- Primary run source commit: `a9b6b08a42707d0983637ea0d78eec851cc134fd`
- Host: Windows 11, build `10.0.26300`, AMD64
- Python: 3.13.0 64-bit; `websocket-client` 1.8.0; OpenSSL 3.0.15
- DNS resolved `fstream.binance.com`; the client established the TLS WebSocket connection to `wss://fstream.binance.com/market/ws/btcusdt@kline_15m`.
- The primary run used no credentials. Feed output was first written outside the Git checkout. Its copied report evidence is separated under `reports/athena_feed_live_connectivity_acceptance/evidence/` and is not a research input.

## Observation and candles

The primary run began at `2026-12-29T22:24:30.444636Z`; its first connection was recorded at `22:24:33.098208Z`. The monitored window ended at `23:24:34.497327Z` and measured 3,601.399 seconds from first connection. Total connected time was 3,591.459 seconds over two connected intervals:

1. `22:24:33.098208Z`–`22:36:52.940525Z` (739.842 seconds).
2. `22:37:02.775005Z`–`23:24:34.391561Z` (2,851.617 seconds).

The interruption lasted 9.834 seconds from the recorded disconnect to the successful reconnection. A clock-synchronization attempt failed closed during recovery; a later attempt succeeded and the WebSocket reconnected. The capture records one unexpected interruption, one successful reconnection, one failed connection attempt, one reconnection failure, and one intentional shutdown. There were no failed handshakes or abnormal close frames.

The capture contains 5,944 raw kline update records. Four raw frames had Binance `k.x=true`; all four correspond to persisted canonical candles. Their open timestamps are:

| Candle open (UTC) | Finalized |
| --- | --- |
| 2026-12-29 22:15 | yes |
| 2026-12-29 22:30 | yes |
| 2026-12-29 22:45 | yes |
| 2026-12-29 23:00 | yes |

Each raw frame identifies `e=kline`, `s=BTCUSDT`, and `k.i=15m`; the final frames carry `k.x=true`. For example, the first finalized frame records `E=1798574400183`, `t=1798573500000`, `T=1798574399999`, and `x=true`. The normalized timestamps are sorted and unique. The feed reported **0 duplicates, 0 missing intervals, 0 out-of-order events, and 0 invalid market events**. The one interruption did not result in a reported candle gap or duplicate.

## Timing and clock health

Event-to-receipt delay is reported using the feed's clock-corrected measure: local receipt minus the exchange event timestamp plus the measured Binance-server clock offset. Across 5,944 frames:

| Measure | Result |
| --- | ---: |
| Minimum | 135.209 ms |
| Median | 542.907 ms |
| P95 | 781.570 ms |
| Maximum | 6,513.703 ms |

The maximum is a material tail-latency outlier and is retained in the report. Latency is not a price-execution or strategy metric.

There were 59 successful clock-reference samples. Measured exchange-minus-local offset ranged from +634.340 ms to +1,449.105 ms (median +1,048.982 ms). Round-trip time ranged from 902.803 ms to 1,981.360 ms (median 1,094.362 ms). Accepted reference uncertainty ranged from 451.406 ms to 990.683 ms (median 547.183 ms), against the configured 1,000 ms maximum. Two clock-sync failures were recorded and failed closed; the last health record had synchronized status. The uncertainty approached the configured limit, so the reference quality is a limitation of this run.

The final health state is `unavailable` because the observation intentionally shut down and the socket was closed. Persistence remained `healthy`; the final close classification was `intentional_shutdown`.

## Capture integrity and evidence files

The primary capture contains 5,956 chained records. `AppendOnlyCapture.verify()` succeeded independently. The checkpoint record count is 5,956 and its terminal hash equals the chain terminal hash.

- Capture terminal hash: `b48bc387b9ccdb1a3e01ec99b91cc0f87ecf76e55dbe0967427efe70169fac83`
- `capture.jsonl` SHA-256: `faf581238bc841a1d8cfc8ea3a18199107d540dff358ceb5d483afad63830a9a`
- `checkpoint.json` SHA-256: `f428e24a22da8c7a7182a1983084233f0f22670cc3732eeef3c55da9abdb08d1`
- `observation_summary.json` SHA-256: `999ce459e7f41aec6bd824b96e7c839f73dbb552a69dccaae00230ab0fcda34f`

Evidence files and checksums are in [`evidence/`](athena_feed_live_connectivity_acceptance/evidence/). The primary run is in `accepted_monitoring_a9b6b08/`; the first failed preflight and a near-threshold run are retained separately and explicitly labeled. `SHA256SUMS` covers the copied capture, checkpoint, summaries, README, and evidence manifest.

The `.gitattributes` rule marks this evidence directory `-text` so Windows checkout settings cannot rewrite the captured LF bytes and invalidate the recorded file hashes.

To independently verify a copied capture from the repository root:

```powershell
python -c "from pathlib import Path; from crypto_bot.market_data_feed import AppendOnlyCapture; c=AppendOnlyCapture(Path('reports/athena_feed_live_connectivity_acceptance/evidence/accepted_monitoring_a9b6b08')); print(c.verify(), c.record_count, c.previous_hash)"
```

For an external reproduction, use Python 3.13 with the project dependencies and a new output root outside the checkout:

```powershell
python tools/observe_public_feed.py --output-root 'C:\AthenaFeedEvidence\run-utc-id' --duration-seconds 3600 --clock-refresh-seconds 60 --clock-max-age-seconds 120
```

The runner measures the observation window from the first successful connection and records disconnected intervals separately. A run without any successful connection fails the duration check. It captures the public stream only and does not load historical datasets.

## Initial failure and bounded correction

The preserved preflight run started at `2026-12-29T19:39:01.204410Z`. It recorded 916 raw live updates and one completed Binance frame, but the previous code rejected that frame as `future_candle_close`: the exchange close timestamp was compared directly to local receipt time despite a measured positive exchange-clock offset. Its chain verifies, but it persisted no candle and is not counted as acceptance.

The bounded correction converts the exchange candle-close timestamp to local time by subtracting the measured clock offset before comparing it with receipt time. Two focused tests cover accepting a close that is already complete in corrected time and rejecting a genuinely future close. No other feed or portfolio behavior was changed.

## Tests and hosted CI

- Focused feed suite: **20 passed**.
- Full local suite: **380 passed** using standard discovery: `python -m unittest discover -s tests -v`.
- On this managed Windows host, the checkout owner differs from the current process user. Local test and runner commands used a process-scoped `safe.directory` Git config entry while preserving inherited Git configuration. No global Git configuration or production provenance behavior was changed.
- Hosted CI for source commit `a9b6b08a42707d0983637ea0d78eec851cc134fd`: [run 204 succeeded](https://github.com/sepehrbz14/Athena/actions/runs/52637129899). Python 3.13 full suites passed on Ubuntu 24.04, Ubuntu latest, and Windows; the dedicated Linux custody acceptance (synthetic only) also passed. The final report/evidence commit is separately checked by its own hosted run.

## Limitations

- This run covers one instrument, interval, host, and approximately one hour; it does not establish long-run availability.
- One transport interruption and two failed clock-sync attempts occurred. Recovery succeeded, but repeated live outages could still affect future observation.
- One delay outlier reached 6.51 seconds; clock uncertainty reached 990.68 ms, close to the configured limit.
- The live feed has not been integrated with I0–I4 or any consumer.
- The capture hash chain is application-level tamper evidence only. This run does not establish WORM retention, independent backup custody, or independent restore acceptance.
- No private exchange endpoints, credentials, accounts, orders, paper P&L, research scoring, reserved datasets, or model workflows were used.
