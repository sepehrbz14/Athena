# Athena I0–I4 Unified Shadow Pipeline

## Architecture

`I0I4ShadowPipeline` composes the existing `IntelligenceOrchestrator`, I1 strategy-selection engine, I2 portfolio-context engine, I3 risk-policy engine, and I4 readiness engine in that order. I0 registration, inference, capability validation, and snapshot creation remain owned by the existing orchestrator.

The pipeline takes its sole portfolio input from `InferenceContext.portfolio_context` and requires the exact canonical `PortfolioSnapshot`. It verifies portfolio timestamp equals `as_of`, target instrument equals the context instrument, context timestamps are causal UTC values, and any supplied risk config matches the snapshot-captured digest. It passes the same portfolio object through I2, I3, and I4.

The immutable pipeline assessment retains each complete constituent assessment. Its deterministic ID hashes the constituent identities plus portfolio and risk-config identities. Serialization is versioned by `athena.i0_i4_unified_shadow_pipeline.v1` and validated by `schemas/athena_i0_i4_unified_shadow_pipeline.v1.schema.json`.

## Failure behavior and authority

I0 component failures and stale inputs remain unavailable I0 assessments. Downstream layers receive those actual outputs and produce incomplete context and abstention; no replacement model or fabricated evidence is introduced. Invalid timestamps, instrument identity, portfolio identity, or risk-config identity fail closed.

Matched, missing snapshot provenance, and unavailable config-object states remain distinct. The pipeline and every constituent remain non-actionable: no strategy selection, allocation, risk budget, order, ledger, or execution interface is exposed.

## Verification

Synthetic integration tests cover full provenance chaining, determinism and changed constituent identity, component failure, missing and stale I0 propagation, all risk-config states, invalid context/configuration, same-object PortfolioSnapshot propagation, offline local schema validation, and permanent abstention. The nested schema references resolve only from repository files. The focused pipeline suite has 8 tests; all 100 intelligence-layer tests and 360 full regression tests pass locally.

I0–I4 verification: 8 focused pipeline tests, 100 intelligence-layer tests, and 360 full regression tests passed locally. Hosted CI run 193 passed Ubuntu 24.04, Ubuntu latest, Windows, and synthetic Linux custody acceptance. This verifies engineering contracts only, not predictive qualification or governance authorization.

No historical datasets, reserved validation data, evaluations, trading systems, or external services are used by these tests.
