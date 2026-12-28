# Athena I4 — Cross-Layer Intelligence Synthesis and Readiness (Shadow)

## Purpose and authority boundary

I4 verifies the linked I1 → I2 → I3 → `PortfolioSnapshot` provenance chain and joins the existing immutable assessments into one explainable readiness record. It does not call or repeat the I1/I2/I3 engines. I4 is a diagnostic integration layer, not a trading decision engine. Every result has `status="abstain"`, `selected_strategy_id=null`, `actionable=false`; each candidate has `decision_ready=false`. No allocation, trade size, risk budget, or intent is represented.

The Portfolio Simulator remains the authority for account state, risk admission, liquidation, and execution. An I3 policy status of `within_limit` or an I4 `context_complete_unqualified` state is not a trade approval. The latter means only that supplied context is internally complete enough for a later separately governed process to consider; I1 evidence still lacks independent predictive qualification.

## Provenance checks

I4 requires the exact canonical I1 `StrategySelectionAssessment`, I2 `PortfolioContextAssessment`, I3 `RiskPolicyContextAssessment`, and `PortfolioSnapshot` classes. It reserializes each assessment's canonical body and recalculates its content ID, checks the abstention invariants, and rejects duplicate or unknown strategy/constraint IDs.

Before synthesis it verifies:

1. I2 references the supplied I1 selection ID and target instrument.
2. I1, I2, and the portfolio snapshot timestamps agree and are UTC.
3. I2's portfolio SHA-256 matches the canonical serialization of the supplied snapshot.
4. I3 references the supplied I1 and I2 assessment IDs and the same portfolio hash/timestamp.
5. I3's risk config identity equals the snapshot's captured risk config identity.
6. I3's risk-configuration state is consistent: missing snapshot identity requires `missing_snapshot_provenance`; a captured hash with no config object requires all thresholds to be unavailable; a matched state requires the configured policy references and comparisons to be internally consistent.
7. Every I3 observed policy metric, including instrument-scoped notional and maintenance-margin diagnostics, is checked against the corresponding fields and instrument coverage in the supplied snapshot.

Inconsistent identities are rejected, not repaired. When a correctly linked I3 reports that config provenance or its config object is unavailable, I4 emits an incomplete readiness assessment with explicit unavailable policy references.

Content hashes establish integrity relationships, not signatures or producer identity. I4 does not claim that a hash authenticates which process produced an otherwise valid assessment.

## Joined output

For each supplied canonical I1 candidate, I4 preserves whether I1 generated its hypothesis, the evidence references and qualifications, missing/stale/conflicting/insufficient evidence reasons, I1 limitations, matching I2 exposure summary, and I3 policy diagnostics for account-wide constraints plus the target instrument. I4 requires I1 to provide exactly one hypothesis record for each of the four canonical strategy IDs. A missing I2 exposure is shown as missing and makes readiness incomplete; I4 does not infer a zero exposure. Candidate-specific breaches are scoped to the target instrument; other instrument-specific breaches remain in the account summary. Unknown or duplicate candidate/exposure identities are rejected.

The account-level output carries all I3 policy diagnostics, a deduplicated blocker list, and limitations. Exceeded constraints are called out explicitly. At-limit and unavailable states remain visible in the diagnostic records. Research-only evidence is preserved as such; it is never promoted.

I4 validates the complete I3 constraint catalog against the target instrument and all instruments represented by positions and pending orders. Static IDs are fixed to the I3 contract; both instrument-specific families must match that derived set exactly. Unknown, duplicate, missing, or unexpected diagnostics are rejected in matched, missing-provenance, and unavailable-config states. The published schema requires exactly one candidate for each canonical strategy ID using Draft 2020-12 `contains`/`minContains`/`maxContains` constraints.

Readiness states:

- `context_incomplete`: required linked context is missing or inconsistent, including unavailable config policy thresholds or missing candidate exposure.
- `context_complete_unqualified`: provenance and context are complete, but evidence remains unqualified for decision use.
- `context_complete_with_policy_blockers`: context is complete, but one or more I3 constraints are exceeded.

Candidate readiness is reported separately. A candidate may have no generated I1 hypothesis under the existing descriptive allowed-regime metadata even when the overall inputs are present. Its I1 reason remains visible; I4 does not manufacture a suitability hypothesis.

## Contract and reproducibility

The immutable v1 contract is `athena.cross_layer_readiness_assessment.v1`, published at `schemas/athena_cross_layer_readiness_assessment.v1.schema.json`. All output collections are tuple-backed immutable records. The deterministic assessment ID hashes canonical output content, including I1/I2/I3 identities, snapshot/config identities, readiness state, candidate joins, account policy diagnostics, blockers, and limitations.

Focused synthetic coverage exercises each link mismatch, post-I2 snapshot modification, config identity and state disagreement, missing config, I1/I2/I3 subclass spoofing, duplicate/unknown IDs, absent exposure, multiple policy violations, conflicting I1 evidence, research-only qualifications, deterministic output, exact-schema validation, immutable nested contracts, and the lack of execution dependencies.

```powershell
python -m unittest tests.test_intelligence_cross_layer_readiness -v
python -m unittest discover -s tests -v
```

## Limits and status

- I4 is an integration of existing contracts, not evidence that any BTC model is predictive.
- Existing I1/I2/I3 remain shadow-only and non-actionable; no candidate is made decision-ready.
- Policy diagnostics are only as trustworthy as their source assessment and available config provenance; the I3 digest is not a signature.
- Portfolio snapshots have no account ID; I4 uses their canonical hash and timestamp.
- I4 does not query market data, reproduce portfolio accounting, evaluate strategies, mutate a portfolio, or communicate with execution/ledger/allocator/order/exchange interfaces.
- No model training, profitability evaluation, historical strategy evaluation, reserved-data access, holdout access, portfolio mutation, paper trading, live trading, or exchange connection was performed.

## Verification state

Local verification: `python -m unittest tests.test_intelligence_cross_layer_readiness -v` passed 15 focused tests, and `python -m unittest discover -s tests -v` passed all 351 tests. Hosted CI must verify the exact published commit; it demonstrates software behavior only, not predictive qualification or governance authorization.
