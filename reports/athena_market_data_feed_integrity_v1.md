# Market Data Capture & Feed Integrity v1.2.1 — Peer Shutdown Acceptance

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

## v1.2 clock freshness and closure classification

Clock-reference age is measured only with `time.monotonic_ns()` from the instant of the Binance server-time probe. Wall-clock `measured_at_utc` remains provenance; it does not determine freshness. `FeedConfig` defaults to a 120-second maximum reference age and a 60-second refresh interval, with validation requiring a positive refresh interval strictly shorter than the maximum age. The health contract reports `clock_reference_age_seconds`, `clock_sync_status`, and `clock_sync_failure_count`. If a reference is stale, unavailable, too uncertain, or rejected by the offset bound, canonical candle persistence is refused. A failed refresh increments the failure count, records an integrity event, clears the unusable reference, and marks synchronization unavailable. A later successful synchronization can restore canonical acceptance.

While connected, the receive loop refreshes synchronization when the monotonic age reaches the configured refresh interval. If the reference has already expired, it closes the connection and reconnects only after an attempt to establish a valid reference. Raw events remain diagnostically recordable, but never become canonical candles while clock synchronization is stale or unavailable. The venue, contract, symbol, and 15-minute interval remain fixed.

WebSocket closure accounting distinguishes a normal peer close (status 1000 or a valid empty-status close frame), `peer_going_away` (status 1001), intentional local shutdown, unexpected transport EOF, abnormal close status, receive exception, failed HTTP/WebSocket handshake, and clock synchronization failure. Status 1001 is an orderly peer close: it increments `peer_going_away_count`, does not increment abnormal-close or interruption counts, and causes the long-running feed loop to make another connection attempt. Because the close was orderly, that later successful connection does not increment `successful_reconnection_count`, which is reserved for recovery after an unexpected established-connection interruption. Normal close, failed handshake, and intentional shutdown likewise do not increment established-connection interruptions. EOF, abnormal close, receive exception, and a clock-refresh failure that terminates an established connection do. Connection attempts, failed connection attempts, failed handshakes, reconnection failures, and successful reconnections remain separate counters.

Local deterministic WebSocket-server tests exercise handshake and production receive-loop behavior: completed and incomplete frames, malformed JSON, abrupt EOF, HTTP handshake rejection, normal close with and without a status code, status 1001, abnormal status 1011, invalid protocol frame causing a receive exception, duplicate delivery after reconnect, intentional shutdown while connected, and shutdown while retrying. Synthetic clock tests cover fresh/expired references, successful periodic refresh, failed refresh and recovery, and wall-clock jumps with stable monotonic age. The focused feed suite now has 18 tests; the intelligence-layer suite has 100 tests; full local standard discovery passes 378 tests on this v1.2.1 worktree using workspace-local `TEMP`, `TMP`, and `TMPDIR`.

No live smoke success is claimed: the earlier public-feed attempt remains a DNS resolution failure with zero frames and zero completed candles. This work does not change capture persistence guarantees: the hash chain remains application-level tamper evidence and does not provide WORM retention or independent backup custody.

## v1.2.1 acceptance record

Implementation commit `6b705504facd0eef50c273bd507b325ac2608ea4` (parent `7817d927326011b482ae5f823413dd8806cf365d`) passed hosted [CI run 200](https://github.com/sepehrbz14/Athena/actions/runs/52469653980): full Python 3.13 regression on Ubuntu 24.04, Ubuntu latest, and Windows, plus synthetic Linux custody acceptance. Each full-suite job passed 378 tests. The peer-going-away test verified status 1001, no unexpected interruption or abnormal-close count, and a subsequent connection attempt without incrementing the unexpected-reconnection counter.

Production Linux provisioning, independent backup custody, external/WORM audit retention, and successful live Binance connectivity remain unverified and outside this acceptance.
