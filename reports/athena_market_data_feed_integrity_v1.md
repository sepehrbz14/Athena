# Market Data Capture & Feed Integrity v1.1 — Transport and Timing Acceptance

## Scope and pinned protocol

The adapter consumes only the public Binance USD-M Futures BTCUSDT perpetual 15-minute raw kline stream. It uses no key, account endpoint, or private interface. The protocol reference is [Binance USDⓈ-M Futures Kline/Candlestick Streams](https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Kline-Candlestick-Streams); the stream URL is `wss://fstream.binance.com/market/ws/btcusdt@kline_15m`. `E` is exchange event time, `k.t` is candle open, `k.T` is inclusive close millisecond, and `k.x` marks completion. The adapter adds 1 ms to `T` to represent the exclusive close boundary and accepts only `x=true` candles for normalized persistence.

## Time measurement contract

The health contract reports four distinct measurements: exchange clock offset, offset uncertainty, server-time probe round-trip duration, and per-event event-to-receipt delay. The feed records three distinct notions of time:

- **Exchange clock offset** is estimated independently from Binance's public `/fapi/v1/time` response. The adapter records local UTC wall time immediately before and after the request and a monotonic round-trip duration. It compares the server timestamp with the local wall-time midpoint. The reported uncertainty is at least half the monotonic RTT and is increased by half the disagreement between wall-clock elapsed time and monotonic elapsed time. This makes local wall-clock steps visible as uncertainty.
- **Event-to-receipt delay** is computed per event as local receipt time minus exchange event time, corrected by the measured exchange-minus-local clock offset. It is not used to infer clock offset.
- **Local elapsed time** uses the monotonic clock for request duration, so wall-clock changes do not alter RTT measurement. The health field `clock_reference_round_trip_ms` exposes that measured duration.

Acceptance requires both absolute clock offset within `max_clock_offset_ms` and offset uncertainty within `max_clock_offset_uncertainty_ms`. Missing or over-uncertain synchronization is fail-closed: raw input may be recorded for diagnosis, but it cannot become a canonical candle; health is unavailable until a valid reference exists. Network delay by itself cannot cause a clock-offset rejection. The midpoint estimate assumes the server-time response timestamp falls within the request interval; half-RTT is a conservative uncertainty bound under that assumption, not a proof of symmetric network paths.

## Transport and reconnection accounting

The health contract separately reports connection attempts, failed attempts, unexpected established-connection interruptions, successful reconnections, and failures after a connection was established. A successful reconnection increments only after the WebSocket handshake succeeds following an interruption. A rejected handshake counts as a failed connection attempt, not a successful reconnection. Intentional shutdown is not an interruption. Empty receive after a peer close ends the receive loop rather than spinning. Staleness and health are not inferred from socket-open state alone.

## Integrity and persistence

Normalization rejects wrong symbol/interval, unaligned timestamps, malformed or non-finite OHLCV, invalid OHLCV relationships, and future event/close times. Candle idempotency is `venue|instrument|interval|UTC-open`. Duplicate, out-of-order, gap, clock, invalid-event, connection, and reconnect facts are appended as integrity records. No candle is synthesized.

Capture is an append-only JSONL stream with distinct `raw_event`, `candle`, `integrity_event`, `connection`, and `capture_metadata` kinds. Each canonical record has a sequence, previous-record hash, and SHA-256 record hash. On restart, the full chain is verified, idempotency keys and last accepted candle are restored, and a derived checkpoint is atomically rebuilt. A partial record or modified chain fails closed. These are application-level tamper-evidence and recovery checks only. They do not provide WORM storage, independent backup custody, or durability beyond the underlying filesystem and its failure domain.

Before any long-running prospective observation, configure a second independently administered backup destination, copy raw capture plus checkpoint and metadata, verify hashes after copy and restore, and periodically test recovery. A local second directory on the same filesystem is not independent backup custody.

## Prospective isolation

`FeedConfig` requires an explicit prospective UTC start and output root outside the repository. Candles closing at or before that start are excluded. The service never opens existing historical datasets and is not connected to I0–I4. Any live smoke output is isolated in a temporary directory, is not admitted into research datasets, and is not used for model development, backtesting, P&L scoring, or tuning.

## Verification

The focused feed suite has 11 tests. It covers completed and incomplete candles, duplicate idempotency, gaps, reordering, invalid OHLCV, clock offset/uncertainty versus long network delay, positive and negative offsets, wall-clock steps with monotonic RTT, restart recovery, hash-chain corruption, real local WebSocket handshake and receive-loop behavior, malformed/incomplete/completed frames, abrupt disconnect, handshake failure, successful repeated reconnects, graceful close, and shutdown while retrying. The local WebSocket server is deterministic and has no Binance dependency.

Focused feed suite: 11/11 passed locally. Complete regression used `python -m unittest discover -s tests -v` with `TEMP`, `TMP`, and `TMPDIR` set to the workspace-local `athena-feed-ci-temp` directory (outside the checkout and on the same volume); 371/371 passed. With the managed runner's default redirected temporary path, unrelated Windows custody and atomic-replacement tests failed; workspace-local temp configuration resolved those environment errors.

Hosted workflow run 196 ([`52422461503`](https://github.com/sepehrbz14/Athena/actions/runs/52422461503)) for commit `7fad3083803224d22a85b05d32376843af2d8dd7` passed all jobs: 371 tests on Ubuntu 24.04, Ubuntu latest, and Windows Python 3.13, plus the synthetic Linux custody acceptance. The preceding run 195 (`52420804628`) passed Ubuntu latest, Windows, and synthetic custody; its Ubuntu 24.04 full-suite job stalled in checkout. Run 196 supplies the complete matrix.

## Live public-feed smoke test

Outcome: attempted once on 2026-12-29 from 00:46:58.251696Z to 00:46:58.266259Z. DNS resolution failed with `WebSocketAddressException: [Errno 11001] getaddrinfo failed`; 0 frames, 0 parsed kline frames, and 0 completed candles. A report-only file was written to an isolated temporary directory (`athena-feed-smoke-eg0eg2uy`); no capture data entered a research or reserved dataset. Live parsing and completed-candle handling therefore remain unverified against Binance in this environment. The deterministic local WebSocket acceptance did verify the production receive loop's parsing and completion path.
