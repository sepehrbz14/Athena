# Market Data Capture & Feed Integrity v1

## Scope and pinned protocol

The adapter consumes only the public Binance USD-M Futures BTCUSDT 15-minute raw kline stream. It does not use keys or private endpoints. Protocol reference (retrieved 2026-12-28): [Binance USDⓈ-M Futures Kline/Candlestick Streams](https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Kline-Candlestick-Streams). Endpoint: `wss://fstream.binance.com/market/ws/btcusdt@kline_15m`. The stream's `E` is event time; `k.t` is candle open; `k.T` is inclusive close millisecond; `k.x` indicates closure; `o/h/l/c/v` are price and base-asset volume strings. The adapter converts `T` to the exclusive close boundary by adding 1 ms and accepts only `x=true` records. Raw and normalized records preserve event, open, close-boundary, and local receipt times.

## Integrity and persistence

Normalization rejects wrong symbol/interval, unaligned timestamps, malformed/non-finite values, invalid OHLCV, and future event/close times. Local receipt minus exchange event time is latency; its negative is the estimated local-minus-exchange clock skew. The configured tolerance is explicit. Completed candle identity is `venue|instrument|interval|UTC-open`. Duplicate, out-of-order, gap, skew, invalid, connection and reconnect failures are counted and appended as integrity records. No candle is synthesized.

Capture is one append-only JSONL stream with distinct `raw_event`, `candle`, `integrity_event`, `connection`, and `capture_metadata` kinds. Each canonical record includes sequence, previous-record hash, and SHA-256 record hash. The capture metadata pins venue, symbol, interval, prospective start and protocol endpoint. Reopening verifies the full chain, restores idempotency keys and last accepted candle, rejects a changed capture identity, and atomically rebuilds the derived checkpoint. A partial record or modified chain fails closed. This is application-level tamper evidence; it does not claim WORM or OS-level immutability.

`FeedConfig` requires an explicit prospective UTC start and output root outside the repository. Candles closing at or before that start are excluded. Existing historical datasets are never opened by this service. The service is not connected to I0–I4.

Run with `athena-public-market-feed --output-root <new-external-directory> --prospective-start-utc <UTC-ISO8601>`. Keep the output root dedicated to this feed; capture metadata prevents reusing it with a different prospective start or market identity.

## Operational health

The v1 health contract distinguishes healthy, degraded, stale, and unavailable and reports connection, latest receipt/completed candle, latency, skew, gap/duplicate/invalid/out-of-order counts, reconnect and interruption/failure counts, and persistence state. An open socket alone cannot produce healthy status.

## Verification and limits

Eight deterministic synthetic tests cover completed/incomplete messages, duplicate idempotency, gaps, reordering, invalid OHLCV, skew, checkpoint recovery, changed prospective identity, corruption, partial tails, connection-loss/reconnect accounting, and health states. No live exchange smoke test has been run. Network transport reconnect code uses the pinned public endpoint and `websocket-client`; live endpoint availability and operational behavior remain unverified. Local hash chaining is tamper-evident, not a separately administered immutable backup or WORM guarantee.
