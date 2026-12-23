# Athena — Independent Data Custody and Admission Enforcement

## Decision and scope

This delivery implements a fail-closed **application-level** custody broker for synthetic Track A and Track B packages. It adds no data, does not read or hash the reserved Track A package, does not score data, and does not change the frozen volatility protocol, previous research artifacts, or M0–M4.

Track B has no admitted real dataset. A real research run remains blocked until a custodian provisions separate roots, an externally pinned policy and trust store, and issues a dataset-specific signed authorization. Track A is not configured in the project environment. Its data remains unavailable through this broker unless a separately governed evaluation process provisions the root and supplies the exact Track A workflow authorization.

## Reused components

- `crypto_bot/frozen_signal_ingestion.py` already reads hash-pinned frozen inputs and rejects unsafe file paths. Its protection applies to that signal/candle flow; it does not assign datasets to custody tracks.
- `crypto_bot/evaluation_readiness.py` verifies signed readiness and consumes a one-run evaluation authorization. This custody service uses the same fail-closed, one-use principle without changing that Phase 9 or M0–M4 flow.
- `schemas/athena_independent_dataset_manifest.v1.schema.json` remains the package identity contract. The broker now validates its full manifest and cross-checks its identity and coverage against a signed grant.
- `tools/acquire_btc_market_data.py` and `tools/validate_btc_dataset_extension.py` remain the acquisition and candle-validation tools. They were not changed. Acquisition does not itself admit a package.

## Enforcement flow

1. A workflow receives an explicit broker instance and exact data root. The broker does not search drives or infer a root from a dataset name.
2. The caller supplies an Ed25519-signed, short-lived, dataset-bound authorization. Its fields include track, workflow, service principal, purpose, operation, manifest hash, exact instrument identity and specification snapshot, exact coverage, classification, independence type, and period role. Admission and research-read principals are distinct in policy; production trust stores should use distinct keys for the custodian and research service.
3. The public key must be permitted for that track, principal, and workflow in a trust store loaded from outside the repository and data roots with an externally pinned SHA-256. A separately hash-pinned policy supplies protected periods and track roots.
4. Track B admission rejects Track A declarations and Track A source roots before reading package members. It then verifies the manifest, publisher checksum evidence when declared available, every file size and SHA-256, full Git IDs for collector and normalization code, instrument specification coverage, UTC semantics, candle ordering, uniqueness, continuity, OHLCV, and exact coverage.
5. Publication copies to a temporary directory within the Track B root, verifies the copied package, and atomically renames it to a content-addressed location. An incomplete transaction is not addressable by the broker. The broker refuses to serve an object without a successful admission audit event.
6. Reads require a distinct one-use signed authorization. Each package and member is rehashed before bytes are returned. The Track B policy blocks the previously examined same-instrument period and the complete Track A reservation. Successful validation/test access seals that interval against later development or a second evaluation ID.
7. All admitted, rejected, started, consumed, and verified operations are recorded in a serialized hash-chained audit file. Corruption or a partial event makes subsequent broker operations fail closed.

The first implementation supports complete normalized Binance-style 15-minute trade klines. It requires one normalized CSV and one raw archive per verified publisher checksum record. Monthly archives can be admitted as separate immutable objects. Gapped or excluded candle packages are rejected by this initial policy; the broker never fills them.

## Track separation

| Domain | Broker rule | Current availability |
|---|---|---|
| Track A reserved volatility data | Generic Track B admission and read calls reject Track A data. Track A read requires a configured Track A root, the exact `athena.frozen_volatility_independent_evaluation` workflow, the Track A principal, and a one-use signed grant. Track A cannot be admitted or republished by the generic Track B method. | Root not configured; no actual Track A file was used. Synthetic fixture proves the authorized path and wrong-workflow rejection. |
| Track B candidate research data | Requires explicit Track B classification, admission authorization, exact instrument and manifest scope, and a non-protected period. Track A paths are rejected during staging. | No real dataset admitted. Synthetic candidate can be admitted and read. |
| Development/previously evaluated periods | Policy blocks same-instrument temporal overlap with known prior research and blocks all Track B use of the Track A window. A validation/final-test interval recorded in the audit chain cannot later be opened for development. | Policy is a template and must be independently pinned/provisioned before use. |

## Schemas and files

- `schemas/athena_data_custody_authorization.v1.schema.json` — strict signed grant payload.
- `schemas/athena_data_custody_policy.v1.schema.json` — root IDs, workflow IDs, principals, and protected intervals.
- `schemas/athena_data_custody_trust_store.v1.schema.json` — Ed25519 key identities, tracks, workflows, and principals.
- `reports/athena_data_custody_policy.template.json` — example protected windows; placeholders must be replaced and the resulting bytes pinned outside Git.
- `crypto_bot/data_custody.py` — application broker, manifest validation, atomic admission, one-use authorization, period sealing, and audit chain.
- `tests/test_data_custody.py` — synthetic positive and adversarial tests. No real market package or reserved path is referenced.

## Tests and adversarial evidence

The synthetic suite covers legitimate Track B admission/read, synthetic Track A read only through its exact workflow, cross-track attempts, Track A source staging, missing and modified manifests, file and publisher checksum mismatch, wrong venue/instrument, ambiguous UTC timestamps, duplicate/unordered/gapped candles, protected and previously consumed periods, one-use authorization replay, concurrent thread and process replay, path traversal, symlink package members and roots, mutation after admission, interrupted pre-publication transactions, externally pinned trust/policy files, and audit-chain tampering.

The full regression run also exposed an existing test-environment leak in `tests/test_evaluation_readiness.py`: `unittest.mock.patch.dict(os.environ, ...)` cleared and repopulated the entire inherited environment on teardown. With the caller's indexed `GIT_CONFIG_*` variables, the first readiness test passed but its cleanup left Git reporting `missing config value GIT_CONFIG_VALUE_0` (`git rev-parse HEAD`, return code 128) in the next test's fixture. `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, and `GIT_COMMON_DIR` were unset. The test now snapshots/restores only the Athena variables it owns, leaving caller-supplied Git configuration untouched. A regression checks the exact `GIT_CONFIG_*` environment mapping and compares the Git subprocess result before and after cleanup. This changes test setup only; production provenance checks and signed assertions are unchanged.

All `patch.dict(os.environ, ...)` uses in readiness and paper-replay tests now use the shared `tests/environment_fixtures.py` scoped helper. It restores only named variables and preserves unrelated inherited settings. The custody broker additionally requires Track A grants to carry the reserved classification and admission grants to use the admission role.

Run the normal project suite with:

```powershell
python -m unittest discover -s tests -v
```

The existing GitHub Actions workflow runs that same command on Ubuntu and Windows with Python 3.13. On Windows it sets `TEMP` and `TMP` to the explicit, pre-created, absolute workspace-sibling temp directory on the workspace volume.

Local focused results on the managed Windows checkout: custody **18/18**, readiness **17/17**, and paper replay **16/16** passed. The full standard discovery command could not finish locally: an existing compatibility test creates temporary directories with `TemporaryDirectory(dir=ROOT)`, and the managed shell denied directory creation inside this D: checkout. The `tempfile.mkdtemp` loop remained at that call; a direct PowerShell mkdir in the same checkout returned `UnauthorizedAccessException`. No test was skipped or changed to hide this environment restriction.

Hosted GitHub Actions run [157](https://github.com/sepehrbz14/Athena/actions/runs/51326817845) passed on the executable enforcement commit `95ba5d8f6513b1a042e8094d415f28f71d0b1bd7`: Ubuntu Python 3.13 ran **267 tests** in 12.233 seconds; Windows Python 3.13 ran **267 tests** in 14.407 seconds. Both completed the full standard discovery command and artifact-upload step successfully. Synthetic acceptance artifact IDs and GitHub archive digests: Ubuntu `17660051257` (`sha256:4773c0c176c4196ce7220d4453da388fbea2dafbe3bad7a75e22f70b73d9a299`); Windows `17660546074` (`sha256:d226fef2c8c3adbc2bdbce1c41d548d9821113f05a3f5f80dc1af65a48944863`). These are synthetic acceptance artifacts from the standard workflow; custody tests themselves use only in-memory/synthetic temporary fixtures.

## Deployment prerequisites

## Period-role enforcement and one-shot sealing

Track B admission accepts only `operation=admit` with `period_role=admission`. Track B reads accept only `operation=read` with `development`, `validation`, or `final_test`. Track A reads accept only `operation=read` with `track_a_frozen_evaluation`.

Every Track B read start is recorded as period-consumption evidence. Overlapping development access prevents later validation or final-test designation. Overlapping validation or final-test access prevents later development and all later validation/final-test access, including a new grant with the same evaluation ID. This is intentionally one-shot; a result cannot be adaptively re-read under the same ID. Non-overlapping periods remain eligible. The broker verifies the complete audit chain before applying these rules. An interrupted consumption write leaves the access-start event, which blocks replay; audit corruption blocks access.

The code is a gate for cooperating Athena workflows, not an operating-system security boundary. Production activation requires all of the following:

1. Provision Track A and Track B on distinct storage roots outside the checkout. Verify that roots and backups do not overlap.
2. Use separate service identities. Grant the Track A reader only Track A access; grant the Track B custodian only Track B write/admission access; grant Track B research only Track B read access. Deny research identities direct read access to Track A packages and backups. For stronger protection, use separate encrypted volumes or hosts.
3. Put the trust store, policy, and audit chain in independently protected locations. Pin trust-store and policy SHA-256 values through trusted deployment configuration, not files writable by the research process.
4. Have the authorized Track A evaluation launcher issue or verify the exact Track A grant. No data-reading Track A runner was found in the repository to wire or execute during this milestone, and this work did not create an alternate authorization for real data.
5. Store audit events in an externally controlled append-only/WORM service for tamper resistance. The local hash chain detects accidental or unsophisticated modification but is not WORM: a host administrator can rewrite the whole chain.
6. Route future Track B research jobs through `CustodyBroker.open_dataset`; do not pass arbitrary paths to research code. An OS identity with direct filesystem access can bypass application code, and same-identity hostile code can bypass the broker. The current implementation also cannot prove that a copied hard link or an already-mounted external volume originated from another domain.

No OS ACL, service identity, WORM log, production key, or actual custody root is provisioned by this commit. Therefore the evidence establishes tested **application-level** rejection and integrity behavior, not deployed isolation from a privileged user or direct filesystem access. The broker defaults to no Track A root and fails closed until those deployment prerequisites are supplied.

## Provenance and preservation

## Operational integration audit (2026-12-23)

### Access-path inventory

| Path family | Current entry points | Inputs/outputs | Custody status and decision |
|---|---|---|---|
| General candle loader | `crypto_bot.io.load_ohlcv_csv`, `crypto_bot.cli`, `tools/run_paper.py`, `tools/run_chronological_windows.py`, `tools/compare_backtest_engines.py`, `tools/generate_strategy_report.py`, cost/bootstrap/fixed-reference tools | Caller-supplied CSV paths; research/backtest outputs | Direct filesystem access remains for existing development and frozen studies. Those outputs and protocols are preserved. No eligible Track B dataset is configured; these tools must not be pointed at protected roots. Future Track B use must use `crypto_bot.custody_access.open_track_b_research_dataset`; no silent fallback exists in that adapter. Existing generic CLI tools are not Track B-authorized readers. |
| Historical intelligence runners | `tools/run_btc_{regime,momentum,volatility,multisignal}_research.py` and related research scripts | Existing development candles and generated research artifacts | Direct path readers are retained to preserve completed experiments. They have no Track A/Track B root configuration. They are explicitly not authorized for protected data. No model or scoring run was performed for this milestone. |
| Acquisition and package validation | `tools/acquire_btc_market_data.py`, `tools/validate_btc_dataset_extension.py` | Network source archives, checksums, normalized packages and reports | These tools acquire/validate, but do not grant research access. Admission of any Track B package must follow the broker. The acquirer is not a protected-data reader. No acquisition was run here. |
| Frozen signal/evaluation path | `crypto_bot.frozen_signal_ingestion`, `crypto_bot.evaluation_readiness`, `crypto_bot.portfolio_paper_replay` | Frozen inputs, signed readiness evidence, evaluation outputs | Existing hash and authorization checks remain intact. This is not a Track A volatility runner. The repository has no Track A data-reading launcher to wire to the frozen volatility protocol. |
| Artifact readers/builders | report and research rebuild tools read committed manifests/results and write derived reports | Existing research artifacts | They do not receive custody roots. Existing reviewed artifacts remain unchanged. No outputs were rebuilt. |
| New guarded adapters | `crypto_bot.custody_access.open_track_b_research_dataset`, `open_track_a_frozen_dataset` | Broker handle only | New protected workflow entry points fail closed without a configured broker; Track A additionally requires a successful callback from the unchanged frozen readiness gate. They accept no raw path and have no direct-read fallback. Synthetic tests only. |

The audit found no existing workflow configured with Track A or Track B custody roots. Therefore no existing development reader was silently converted into a protected-data reader. The adapters provide mandatory no-fallback entry points for future protected workflows, but repository-wide Python code cannot prevent arbitrary code from calling `open()` directly when the same OS identity can read a path.

### Infrastructure result

**OS-level isolation was not provisioned or verified.** The current execution identity is `bzbz\\admin` inside a low-integrity AppContainer; the Administrators group is present with deny-only attributes. `icacls` showed inherited `Authenticated Users:(M)` on the checkout, but an actual directory-create probe was denied by the managed sandbox. The separate Track A/Track B roots are not provisioned in this execution environment, and separate service identities, ACLs, externally protected trust/policy files, WORM audit storage, and independent backups are unavailable here. No attempt was made to create users, change ACLs, or claim a simulated boundary. Direct-read denial, cross-identity backup restoration, and tamper-resistant external audit tests are consequently **not verified**.

Before deployment, an infrastructure administrator must provision separate roots and service identities; deny Track B and general research identities all direct access to Track A; grant only the Track A launcher read access and Track B custodian/research their distinct permissions; externally pin policy/trust hashes; send audit records to append-only/WORM storage; and create separately protected backups with restore tests. The exact frozen Track A launcher must then supply its unchanged readiness gate to `open_track_a_frozen_dataset`. Until then, the status is: **application integration adapter available; OS-level isolation unverified; deployment prerequisites outstanding**.

The accepted source branch was verified at `ebb1b3de0f928fbf321cc7f2aae34cdd7d0a21c0` before this work. Changes are limited to the custody broker, custody schemas/template, synthetic tests, this report, and LF handling in `.gitattributes`. No reserved files or research datasets were read or modified. Recompute final deliverable hashes with the standard Git object inventory or SHA-256 tooling after the delivery commit; the CI checks run only synthetic fixtures.


## Linux deployment package status

A reference package is present at `deploy/custody/linux/`: privileged idempotent provisioning, actual-identity ACL verification, env template, systemd sandbox template, backup/restore procedure, rollback notice, and operator guide. Reference target is Ubuntu Server 24.04 LTS. The provisioning scripts require root, separate backup filesystem, POSIX ACL tools, and an administrator-run dedicated VM. They refuse nonempty unmarked roots and never copy or overwrite a package.

This package has not been executed on Linux. No service wrapper implementing the broker IPC boundary is included or installed; the systemd unit is a template and is intentionally not enabled. The OS verification script is a host-run harness, not evidence that ACLs exist on the current system. No external append-only audit endpoint or protected backup has been provisioned. Therefore deployment-package content exists, while host provisioning, independent OS denial, broker service integration, external audit, and backup/restore evidence remain outstanding. Do not treat the synthetic Python suite or hosted CI as evidence for those host properties.
