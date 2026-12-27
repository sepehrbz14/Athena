# Athena Intelligence Layer I0 — Foundation and Shadow Contracts

## Scope and evidence boundary

I0 establishes versioned contracts, deterministic orchestration, provenance, a read-only portfolio context slot, shadow proposals, and a capability registry. It does not evaluate predictive value. It does not train, tune, score research datasets, or provide strategy-selection or portfolio-allocation authority. Existing evidence classifications remain research-only.

## Architecture inventory

| Area | Reusable inference surface | Research-only material | I0 treatment |
|---|---|---|---|
| Regime | `RegimeDetector.predict(candles)` | Calibration/evaluation runners and historical classifications | Callable through the explicit adapter; remains research-only. |
| Volatility | `VolatilityEstimator.predict(candles, horizons_minutes)` | Forecast comparison and independent-validation runners | Callable through the explicit adapter; horizon remains component-specific; no calibration claim is inferred. |
| Trend | `TrendDetector` feature/snapshot methods | Walk-forward experiment and candidate comparisons | Adapter registration is explicit; the experiment runner is not registered. |
| Momentum | `MomentumEstimator.measure(candles)` | Momentum prediction and baseline experiments | Adapter registration is explicit; descriptive measurements do not imply prediction. |
| Multi-signal | `extract_multisignal(candles)` | Ablations, walk-forward scoring and research output generation | May be wrapped as a feature assessment; no research pipeline becomes a production component. |
| Portfolio | Frozen `PortfolioSnapshot`, `PortfolioDecision`, and `DecisionProducer` interfaces in `portfolio_simulator.py` | Portfolio simulation/evaluation workflows | `InferenceContext.portfolio_context` accepts read-only context; the orchestrator and shadow runtime have no allocator, ledger, order, or simulator reference. |

The adapters are opt-in. Component implementation/configuration hashes and evidence qualification are supplied at registration. Research scripts are not discovered or loaded automatically.

## Contracts

`schemas/athena_intelligence_assessment.v1.schema.json` defines an individual result. It carries component/model/configuration and dataset/manifest identity, venue and instrument, assessment and input-observation/availability times, optional horizon, typed JSON output, uncertainty payload, calibration status, qualification, limitations, and rejected/unavailable state. `schemas/athena_intelligence_snapshot.v1.schema.json` defines the immutable aggregate. Each assessment retains its independent horizon, timestamps, uncertainty, qualification, and provenance.

Temporal contract: source observation time <= input availability time <= assessment time <= snapshot time. Any future-dated input is rejected. Staleness is tested per registration. Dataset, manifest, instrument, venue, component version, model digest, and configuration digest must match the registration/context. Components may report different horizons; I0 does not coerce them into a common horizon.

States distinguish a valid output, an explicit rejected assessment, an unavailable component, and a registered component that is missing/failed (represented as unavailable with a reason). A valid result can still be `research_only`; evidence qualification is not model output. Uncalibrated values use `calibration_status=not_calibrated` and are never renamed confidence probabilities.

## Orchestration and shadow boundary

`IntelligenceOrchestrator` registers explicit components, runs them in component-ID order, checks temporal and identity contracts, isolates failures as unavailable assessments, and creates a deterministic snapshot ID from canonical serialized content. It does not substitute a fallback component. `ShadowRuntime` returns the snapshot and, optionally, a data-only `ShadowProposal` bound to that snapshot. Proposals require `shadow_only=true`; neither runtime stores a simulator or allocator reference. No proposal is passed to `DecisionProducer` or `PortfolioDecision`.

## Capability registry

`CapabilityRegistry` preserves the current regime, volatility, trend, momentum, and multi-signal evidence as `research_only`. Registration and runtime code reject decision-eligible qualification. Promotion requires a separately controlled governance artifact and is outside I0; a model cannot promote itself. Registry records name the existing evidence report and limitations. The in-code default is a development registry, not a production trust root or signature authority.

## Contract-integrity follow-up

Qualification is checked against the explicit component registration; a mismatch yields an unavailable assessment with no usable output. An assessment cannot self-assert independent validation or decision eligibility. Payloads now use tagged frozen mappings and sequences, preserving object/array identity, empty collections and nested pair arrays. Non-string map keys, non-finite numbers and unsupported values fail closed. Inference context timestamps are UTC-checked and ordered; returned observation and availability timestamps must exactly match context, as must dataset/manifest/instrument/venue identity. Portfolio context accepts only the frozen `PortfolioSnapshot` interface. Snapshot assessment collections are copied to tuples before hashing. Schema validation tests use the published assessment and snapshot JSON Schemas. Synthetic smoke coverage exercises the current regime, volatility, trend, momentum and M/V/S inference entry points; this is interface coverage only and makes no performance claim.

## Synthetic validation

`tests/test_intelligence_layer.py` exercises deterministic snapshots, immutable assessment output, causality rejection, staleness, component failure isolation, hash/identity mismatch, qualification restrictions, proposal binding, registry state, and an existing-estimator adapter. Run with:

```powershell
python -m unittest tests.test_intelligence_layer -v
python -m unittest discover -s tests -v
```

These are contract and safety tests only. Passing tests do not establish predictive value, calibration, or profitability.

## Limitations and next boundary

I0 deliberately does not choose strategy policies, evaluate model quality, or attach live custody data. Components need explicit adapters and pinned hashes from an authorized build/provenance process. Capability registry governance is application-level here and requires an independently controlled signed registry before any future promotion. Portfolio context remains optional and is never mutated. No reserved Track A data, independent-validation data, or M0–M4 material is used.

## Qualification and schema integrity correction

The orchestrator accepts registrations only when component ID, version, and model artifact SHA-256 match one of the five immutable canonical `DEFAULT_CAPABILITIES` records. The registry has no caller-supplied-record constructor path. Every canonical record is research-only; `authorized_by` is descriptive provenance, not authorization. Without a signed governance verifier, independently validated and decision-eligible registrations and custom elevated records fail closed. Returned assessment qualification must equal canonical registration; attempted elevation becomes unavailable with no output.

Assessment and snapshot schemas constrain timestamps to UTC (`Z` or `+00:00`), consistent with runtime offset checks. Tests resolve the unmodified snapshot schema's actual relative assessment `$ref` through a JSON Schema registry and exercise valid objects plus invalid hashes, enums, required fields, non-UTC timestamps, non-finite values, and serialization round trips.
