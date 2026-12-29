# Live feed acceptance evidence

The capture files in these folders are the original public Binance stream events and the feed's append-only capture/checkpoint outputs. They are operational acceptance evidence only; they are not development inputs, model inputs, or a research dataset.

- `accepted_monitoring_a9b6b08/` is the primary run. Its observation window is measured from first successful connection and includes explicitly recorded reconnect gaps. `observation_summary.json` includes individual connection intervals and the complete capture/checkpoint hashes.
- `near_threshold_8847f63/` is retained for transparency. Its process ran 3,600.71 seconds, but the WebSocket was established 2.82 seconds after the timer began, leaving 3,597.59 connected seconds. It is not the primary acceptance run.
- `preflight_clock_boundary_failure/` preserves the first live attempt. A completed Binance frame was recorded but rejected by the prior raw-close/local-clock comparison. The append-only chain verifies; no candle was persisted. The issue and correction are described in the report.

The captures were produced outside the Git checkout and copied byte-for-byte here as acceptance evidence. Verify each `capture.jsonl` with `AppendOnlyCapture.verify()` and verify the copied files against `evidence_manifest.json` / `SHA256SUMS`.

These files do not provide WORM storage or independent backup custody. No private credentials or account data are present.
