# Phase 9 Historical Replay — Pre-evaluation Readiness

**Assessment date:** 2026-12-08  
**Phase 9 code baseline:** `codex/phase9-gap-aware-replay` at `6378ff4d65e61f9a4d1115c531b2107406944e7b`  
**Decision:** **NO-GO** — do not launch historical replay.  
**Scope:** artifact provenance, frozen-row admission diagnostics, gap-policy implications, and M3 isolation gate. No portfolio replay or forward-outcome evaluation was run.

## Executive finding

The frozen signals, candle file, and capture metadata are present and their complete SHA-256 hashes match existing Phase 5 records. The repository and accessible GitHub artifacts do **not** contain the original `athena.frozen-signal-input-manifest.v1` file. The Phase 5 manifest and clean-checkout verification are useful hash-corroborating records, but neither is that original manifest and neither supplies an independently authenticated copy of it. Do not reconstruct or substitute a manifest from `run_metadata.json`.

The frozen candle stream has one 96-interval discontinuity. All 4,315 selected signals carrying `gap_id=1` have a canonical source candle, `available_at` equal to the source candle close, and an exact next execution candle. No selected signal is in the missing interval, has a missing exact next execution candle, has another canonical admission rejection, or has ambiguous timing. However, 24,442 selected signals precede the gap, so positions or orders could be live at the gap; their account state cannot be established without the prohibited replay. The proposed policy must inspect the account at runtime and fail closed if it is not flat.

The required restricted Linux VM has not been provisioned or independently verified. On the available Windows host, WSL enumeration returns `Wsl/E_ACCESSDENIED`, Hyper-V VM/CIM inspection returns access denied, and no Docker/Podman/VirtualBox/VMware/QEMU/cloud provisioning CLI is available. These failures do not establish isolation. M3's acceptance checklist still marks independent VM verification and in-VM adversarial testing incomplete.

## 1. Frozen artifact identity and manifest provenance

| Artifact | Location used for read-only verification | SHA-256 | Rows / size |
|---|---|---|---:|
| Frozen signal capture | `reports/independent_signal_research_gap_parity_2026-11-05/signals.csv` | `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7` | 51,292 rows |
| Frozen candles | `tests/tests/combined.csv` | `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d` | 232,608 rows |
| Capture metadata | `reports/independent_signal_research_gap_parity_2026-11-05/run_metadata.json` | `49beadbdb4cca781c20f37c5d8e651d4eebb3e5da429be3b1d7e2e6ef7a1a6cc` | Verified against file bytes |
| Phase 5 authoritative run manifest | `reports/phase5_strategy_diagnostics_2026-11-18/run_20261118T120809Z/manifest.json` | `c737b7ff0765ee714e7531b83947370c280f9420c084f1a82e34ec596c29e6e5` | Derivative Phase 5 record |
| Phase 5 clean-checkout verification | `reports/phase5_final_hardening_2026-11-18/clean_checkout_verification_d256a18.json` | `7285e4cd076e905624ef22990955fa5e2e62c26cd7c51294e2d8c45c04615755` | Derivative verification record |

The Phase 5 run manifest names all three frozen input commitments and records source commit `6b6d3b9e64c80ce99d284b76f86bc79126a09dd5`, but also records `source_worktree_dirty=true`. The separate clean-checkout verification records a clean source checkout at `d256a182b578e1daba09e3dbc3c6bce6e82d0479`, confirms the frozen input hashes, and records reproduction checks. These establish strong byte-level corroboration; they do not establish an original, signed input-manifest artifact.

The search covered the current worktree, the parent Athena workspace's research outputs, all reachable local and remote Git refs and path history, available GitHub branches, tags, releases, and Actions artifacts. Git history contains the input-manifest **schema** but no matching original manifest instance. The Phase 4 ingestion output directory contains implementation documentation only. Other available `manifest.json` files are Phase 5 research/evaluation, chronological-window, or other experiment manifests and do not satisfy the frozen input manifest schema and provenance role. Local tag count is zero. The available GitHub release listing was empty; the Actions artifact listing contained zero artifacts. No independently authenticated original copy was found in these accessible sources. External OneDrive version history, backups, and systems outside the connected workspace were not accessible, so their status is unknown.

The original missing evidence is specifically: (a) the exact original input-manifest bytes, (b) its own trusted hash or signature/checkpoint, and (c) authenticated provenance linking that artifact to the frozen capture approval. `run_metadata.json` is not a replacement; no reconstruction was made.

The committed data history reports unsigned Git commits for the signal capture (`90efd7208e4e8f30eb91f7153f8fdd880015ed62`, with prior capture commit `8afa2d2eb4cb1727bff0465b93c7b9dac5975853`) and candle file (`aa155e822b82a2028a296d2c7228cbd65afbf4aa`). The hash records corroborate file identity, not signed authorship.

## 2. Exact gap impact

The audit read the frozen input bytes, parsed the 232,608 candle timeline, located its one discontinuity, and passed selected signal rows through the existing Phase 4 canonical parser. It did not execute decisions or inspect/use `forward_outcomes`. All result lists are published beside this report; the list CSVs intentionally omit the `forward_outcomes` field.

| Category | Count | Treatment under `strict-continuity.v1` | Treatment under proposed `flat-account-continuation.v1` |
|---|---:|---|---|
| All signals tagged `gap_id=1` | 7,897 | Input stream rejected at continuity validation; no complete replay report | Retain frozen rows and evidence; no regeneration or filtering |
| Gap-tagged selected signals | 4,315 | Same strict rejection; none can execute because the full stream fails admission | Eligible only under unchanged selected-signal and execution rules; these all have source and next-open candles, feature-readiness evidence, and `regime_allowed=true` |
| Gap-tagged non-selected signals | 3,582 | Excluded by frozen `ensemble_selected` rule; stream still fails strict continuity | Remain excluded; not counted as admission rejects |
| All selected signals | 28,757 | Strict policy rejects the stream before replay | Canonical Phase 4 parser accepts all 28,757; selected signals are processed through one fresh shared account if runtime gap checks pass |
| Selected signals with exact next execution candle missing | 0 | No complete replay | Would remain explicit `NO_EXECUTION_CANDLE`, never delayed; zero such selected signals occur in this frozen capture |
| Selected post-gap signals with exact source, close availability, and next execution open | 4,315 | No complete replay | Continue chronologically after the gap only if the account is flat at the first observed post-gap open |
| Other canonical selected-signal admission rejects | 0 | The stream still fails strict continuity | No selected signal is rejected for another frozen-input parser reason |
| Selected timing ambiguities (source candle, availability close, or exact next open) | 0 | The stream still fails strict continuity | None in this capture |
| Selected signals before the gap | 24,442 | No complete replay | Process normally before the gap; their resulting account state at the gap is presently unknown |
| Candle discontinuity | 1 gap; 96 missing 15-minute intervals | Reject | Emit explicit `MARKET_DATA_GAP`; do not synthesize candles, prices, fills, funding, stops, or liquidations |

The gap is from observed candle `2025-08-13T23:45:00Z` to `2025-08-15T00:00:00Z`. The signal capture contains no signal timestamp inside that missing wall-clock interval. This means zero selected observations are directly dropped for lacking an exact next candle, but does **not** imply there were no market opportunities during the missing period.

The CSV does not contain a field named `stale_volume_after_gap`. Existing `feature_readiness`, `gap_id`, and `regime_allowed` fields are preserved as historical evidence. At execution the unchanged `valid_prior_volume` function remains authoritative for stale/noncontiguous volume and liquidity. This assessment applies no new readiness, regime, stale-volume, or strategy filter.

Supporting files:

- [All gap-tagged signal rows](gap_tagged_signals.csv) — 7,897 rows, including selection, source/availability/execution checks and existing readiness evidence.
- [Selected valid post-gap rows](selected_post_gap_valid_execution.csv) — 4,315 rows.
- [Selected missing exact execution candle](selected_missing_exact_execution.csv) — header only; zero rows.
- [Other selected admission rejections](selected_other_admission_rejections.csv) — header only; zero rows.
- [Selected timing ambiguities](selected_timing_ambiguities.csv) — header only; zero rows.
- [Machine-readable counts](gap_impact_summary.json).

## 3. Proposed policy implications and decisions

The accepted engineering behavior of `flat-account-continuation.v1` is conditional continuation, not a result from this dataset: immediately before the first observed post-gap open, the same simulator and ledger may continue only when active positions, open ledger positions, pending orders, and reservations are all absent. If any exist, the replay fails before publication. It does not close positions at a guessed mark, accrue guessed funding, or synthesize events during the missing interval. `strict-continuity.v1` remains the default and retains its original whole-stream rejection behavior. The gap-aware policy remains `PROPOSED_NOT_AUTHORIZED_FOR_HISTORICAL_USE`.

**Account state at this discontinuity is unknown.** There are 24,442 earlier selected signals, so it is possible for positions, pending orders, or reservations to be present; neither the signal counts nor Phase 5 summaries answer that state question for a fresh Phase 9 account. Determining it by running the replay is prohibited at this stage. A later, explicitly authorized run must apply the flat-state gate at runtime and stop with no complete report if it fails.

If the gate passes, continuing the same account is economically interpretable conditional on the account being flat: with no position or reservation, no unrealized price move, funding, or carried margin is inferred over the gap. The report must retain a dated gap event and make clear that no market path is observed there. This is not equivalent to uninterrupted replay and does not establish zero risk during the missing period.

No selected capture row is lost solely because its next execution candle is missing. Nonetheless, the 96 unobserved intervals are a candidate-independent missing-opportunity interval; no signals can be regenerated for it. Its absence can change later exposure and allocation because the simulator begins post-gap with no positions/orders only if the flat gate passes, and the missed opportunities cannot be represented. Any reported performance therefore describes the frozen observed signal/candle stream under the declared continuation rule, not an uninterrupted-market counterfactual. This limitation and possible selection effect must be stated in the historical report.

Protocol-owner decisions still required before any historical use:

1. Explicitly authorize the proposed `flat-account-continuation.v1` as the gap policy for this historical experiment; do not change its proposed status by implication.
2. Approve the interpretation of the result as conditional on observed intervals and on a flat account at the post-gap boundary, including disclosure that opportunities/signals during the missing interval are unknowable and omitted.
3. Confirm the disposition rule for any signal whose exact next open falls within a missing interval: retain it as explicit `NO_EXECUTION_CANDLE` and never delay it. There are zero selected instances here, but this remains a policy rule.
4. Confirm that frozen selected-signal admission and existing recorded `feature_readiness`/`regime_allowed` evidence remain the only gap-related signal gates; the replay must not add a post-gap filter or reinterpret evidence. All 4,315 selected gap-tagged rows currently show feature-readiness data and `regime_allowed=true`.
5. Separately authorize the historical replay after the manifest and Linux gates are satisfied. That authorization has not been given for this readiness task.

These decisions do not amend M0–M4, provide M4 qualification evidence, or authorize parameter changes, signal regeneration, holdout access, paper/live trading, or any other evaluation.

## 4. Restricted Linux execution gate

The authoritative M3 acceptance document requires an identified hypervisor, independently reviewed immutable Linux VM image digest, read-only input and exclusive bounded output transfer/mounts, disabled networking, no credentials or holdout, unprivileged runtime, resource/time limits, independent verification, and adversarial tests inside that VM. It explicitly says Windows CI and the developer host do not establish equivalent isolation. The M3 checklist on `origin/codex/m3-admission-input-integrity` still has the independent VM provision/verification and in-VM adversarial acceptance items unchecked.

Host checks on the available Windows 10.0.26300 system:

- WSL executable exists, but `wsl --list --verbose` returns `Wsl/E_ACCESSDENIED`.
- The Hyper-V `Get-VM` command exists, but VM enumeration and `Get-CimInstance Win32_ComputerSystem` fail with access denied.
- Docker, Podman, VirtualBox, VMware `vmrun`, libvirt/virsh, QEMU, Terraform, and Azure/AWS/GCP CLIs are unavailable in this host environment.
- No signed M3 verification/permit artifact was found in accessible repository/workspace outputs.

This is an **environment access/provisioning blocker**, not evidence that a VM or isolation boundary exists. GitHub Ubuntu CI is not the required isolated VM. The smallest external action is for the infrastructure/platform owner to provision the approved Linux VM, disclose its hypervisor and immutable image digest, provide the controlled input/output transfer path and verifier access, then independently execute and sign the existing M3 isolation/adversarial acceptance evidence. Required adversarial evidence includes network/DNS denial; host, secret, registry, and holdout read denial; input write denial; path/symlink escape and output overwrite denial; privilege/device/namespace/process escape denial; enforced CPU/memory/disk/runtime caps and timeout; and input/output transfer hash verification.

## 5. Readiness decision and remaining gates

| Gate | Status | Evidence / next action |
|---|---|---|
| Signal, candle, and metadata bytes identified | **PASS** | Exact hashes verified against two existing Phase 5 records |
| Original authoritative frozen input manifest recovered | **FAIL / BLOCKED** | Original bytes and authenticated provenance absent from reachable refs and accessible outputs; obtain the original approved copy from its custodian, with its own hash/signature/checkpoint |
| Gap impact quantified without altering inputs | **PASS** | Exact row lists and counts above; canonical selected parser accepted all 28,757 selected rows |
| Gap policy status | **PROPOSED** | Strict stays default; protocol owner must authorize conditional historical use and limitations |
| Account safely flat at discontinuity | **UNKNOWN** | Must be established only inside a separately authorized replay; if nonflat, fail closed/no report |
| M3 restricted Linux environment independently verified | **FAIL / EXTERNAL BLOCKER** | No accessible VM/provisioner/verifier; platform owner must provision and independently sign acceptance evidence |
| Historical experiment authorization | **NOT GRANTED HERE** | Separate explicit authorization required after all gates are satisfied |
| M0–M4 and frozen input preservation | **PASS** | This report adds diagnostics only; no source signal/candle/metadata or protocol file was modified |

**Recommendation: NO-GO.** Do not run the historical replay until (1) the original authoritative input manifest and authenticated provenance are recovered, (2) the restricted Linux VM is independently provisioned and verified against the M3 adversarial checklist, and (3) the protocol owner explicitly authorizes the proposed gap policy and its conditional interpretation, followed by separate authorization for the historical run. No historical replay, prospective holdout access, parameter tuning, signal regeneration, exchange connection, or trading integration occurred in preparing this report.
