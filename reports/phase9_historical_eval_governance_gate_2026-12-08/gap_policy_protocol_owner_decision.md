# Protocol Owner Decision Request — Historical Use of `flat-account-continuation.v1`

**Decision status:** `PENDING_PROTOCOL_OWNER_DECISION`  
**Policy:** `flat-account-continuation.v1`  
**Engineering status:** Proposed; `strict-continuity.v1` remains the default.  
**Scope of requested decision:** Whether this specific policy may be used for a future, separately authorized historical Phase 9 replay on the frozen inputs listed in the linked readiness package.

## Evidence and required interpretation

- The candle timeline has one discontinuity: previous observed open `2025-08-13T23:45:00Z`, next observed open `2025-08-15T00:00:00Z`, with 96 missing 15-minute intervals.
- 7,897 signal rows are tagged `gap_id=1`; 4,315 are selected. All 4,315 selected rows have an exact source candle, `available_at` equal to the source candle close, and an exact next execution candle.
- There are no selected signals within the missing interval and no selected signal whose exact next execution candle is missing. This does not establish that no market opportunities existed during the missing period.
- The account state at the first post-gap open is unknown until the authorized replay reaches that boundary. No account-state conclusion is inferred from the signal counts.
- Continuation is permitted only if positions, open ledger positions, pending orders, and reservations are all absent immediately before processing the first observed post-gap open. If any are present, the replay must fail closed and publish no complete report.
- No missing candle or price may be synthesized; no fill, stop, target, liquidation, or funding may be inferred through the gap; no signal may be delayed to a later candle.
- Any result would be conditional on the observed signal/candle stream and flat-account boundary. It cannot represent opportunities or events during the 96 missing intervals. The report must state this limitation and potential selection effect.

## Owner decision

Please select exactly one:

- **APPROVE FOR THIS HISTORICAL EXPERIMENT** — authorize `flat-account-continuation.v1` for this dataset only, subject to the conditions above, the recovered original input manifest, verified restricted Linux environment, and a separate explicit authorization to launch the replay.
- **REJECT** — retain strict continuity and do not run this frozen dataset through Phase 9 while the gap exists.
- **REQUIRE A PROTOCOL REVISION** — do not run until a separately reviewed and versioned policy change is approved. This package does not implement that change.

Record the decision in a separate owner-authored, dated, immutable record with: decision maker/authority, decision time, selected option, dataset hashes, policy ID, exact scope, rationale, and any limitations. This request document does not grant approval. No evaluation authorization is implied by any option above.

**Decision:** `PENDING`  
**Decision maker:** `UNRECORDED`  
**Decision timestamp:** `UNRECORDED`
