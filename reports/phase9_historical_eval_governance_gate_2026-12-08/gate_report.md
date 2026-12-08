# Athena Phase 9 — Historical Evaluation Governance Gate

**Date:** 2026-12-08  
**Phase 9 baseline:** `codex/phase9-gap-aware-replay` at `6378ff4d65e61f9a4d1115c531b2107406944e7b`  
**Recommendation:** **NO-GO**. No historical replay, holdout access, parameter tuning, signal regeneration, or trading integration is authorized or performed by this gate package.

## Gate outcome

The accepted readiness assessment remains the technical baseline. This update adds provenance-search results, an explicit protocol-owner decision request, and an infrastructure evidence checklist. The original frozen-input manifest is still missing from accessible repository and research artifacts. External backup/custodian recovery is **unknown**, because no connected backup, OneDrive history, email, ticketing, or infrastructure-owner channel is available. The restricted Linux VM remains unprovisioned and unverified. The gap policy remains proposed pending an explicit protocol-owner decision.

## Provenance and artifact identity

Frozen files have been hash-verified and are detailed in [the provenance package](frozen_input_provenance_package.md):

- Signals: SHA-256 `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7`, 51,292 rows.
- Candles: SHA-256 `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d`, 232,608 rows.
- Capture metadata: SHA-256 `49beadbdb4cca781c20f37c5d8e651d4eebb3e5da429be3b1d7e2e6ef7a1a6cc`.
- Existing Phase 5 run manifest: SHA-256 `c737b7ff0765ee714e7531b83947370c280f9420c084f1a82e34ec596c29e6e5`; it records the input hashes but records a dirty source worktree.
- Existing clean-checkout verification: SHA-256 `7285e4cd076e905624ef22990955fa5e2e62c26cd7c51294e2d8c45c04615755`; it records the same input hashes and a clean source commit.

Neither Phase 5 derivative is the original `athena.frozen-signal-input-manifest.v1`. No original manifest instance was found across available refs/history, the branch `phase3-finalization`, research outputs, GitHub branches, tags, releases, or Actions artifacts. The manifest schema exists; the original committed manifest bytes, its own trusted digest/signature, and authenticated linkage to capture approval do not. `run_metadata.json` was not used to reconstruct anything.

**Recovery action:** an authorized custodian must check the original storage/version history or backup and return the untouched original file plus independently verifiable provenance. If the custodian confirms it is irrecoverable, the current input contract has no substitute; the protocol owner must decide whether to remain blocked or separately authorize a versioned input-admission change. No such change is proposed as approved or implemented here.

## Gap policy decision

The candle discontinuity is exactly 96 missing 15-minute intervals between `2025-08-13T23:45:00Z` and `2025-08-15T00:00:00Z`. There are 7,897 gap-tagged signal rows; 4,315 are selected. All 4,315 selected rows have an exact source candle, close-aligned `available_at`, and exact next execution candle. There are zero selected signals in the missing interval, zero selected missing exact execution candles, zero other selected admission rejects, and zero ambiguous selected timings. This says nothing about unobserved opportunities during the gap.

Account state at the boundary remains unknown until replay. Flat-account continuation requires no positions, pending/open orders, or reservations immediately before the first observed post-gap open. Otherwise the replay must fail closed and publish no completed report. No candles, prices, fills, exits, funding, or delayed signals may be inferred across the gap. Results would be conditional on the observed stream and flat boundary, not a reconstruction of the missing market interval. `strict-continuity.v1` remains default; `flat-account-continuation.v1` remains proposed.

The [protocol-owner decision request](gap_policy_protocol_owner_decision.md) is pending and requests one of: approve for this dataset subject to the listed conditions, reject, or require a protocol revision. It does not authorize replay. A separate historical replay authorization remains required after all gates pass.

## Restricted Linux verification

No independently verified restricted Linux environment is available. WSL enumeration returns `Wsl/E_ACCESSDENIED`; Hyper-V VM/CIM inspection returns access denied; container, VM, and cloud provisioning CLIs are absent. These checks do not prove isolation. The authoritative M3 acceptance checklist continues to mark the independent VM verification and in-VM adversarial tests incomplete. See [the VM evidence status](restricted_linux_vm_evidence_status.md) for the required immutable proof package and test list.

**External blocker:** an infrastructure owner must provision the restricted VM, provide independent verifier access and signed immutable environment evidence, and run the adversarial tests. No infrastructure owner name or contact channel is available in the repository or connected tools, so coordination cannot be initiated from this session.

## M3/M4 prerequisites that remain

| Scope | Remaining prerequisite | Current status |
|---|---|---|
| Phase 9 historical replay | Original authoritative input manifest and authenticated provenance | Missing; external custodian search required |
| Phase 9 gap policy | Protocol-owner decision for `flat-account-continuation.v1` and conditional result interpretation | Pending; request record supplied |
| Phase 9 historical run | Independently verified restricted Linux environment and adversarial evidence | Not provisioned; external infrastructure blocker |
| Phase 9 historical run | Separate explicit authorization to execute after prerequisites | Not granted |
| M3 candidate evaluation | Exact per-attempt M1/M2 admission, M3 signed Linux permit, and separate exact-scope authorization | Must remain closed until signed infrastructure proof and authorization exist |
| M4 family qualification | Verified M1/M2/M3 evidence and separately authorized historical family validation/qualification | Qualification gate remains disabled; no M4 qualification is inferred from a Phase 9 portfolio replay |
| M4 methodology | Approved Bonferroni-bound amendment recognized; bootstrap finite-sample validity remains a limitation | Method approval recorded; it does not authorize M4 execution or establish bootstrap validity |

M0–M4 contracts, statistical thresholds, and historical evidence remain unchanged. No M3 evaluation, M4 family validation, or qualification has occurred as part of this package.

## Actions required to revisit GO/NO-GO

1. Obtain the original authenticated frozen-input manifest from its custodian and verify its full commitments against the exact frozen files.
2. Obtain the protocol owner's explicit gap-policy decision and preserve it as a separate immutable decision record.
3. Have the infrastructure owner provision the restricted VM and independently verify the full M3 controls and adversarial tests; preserve the signed evidence package immutably.
4. Re-run the preflight against the unchanged inputs and configuration. If the account is not flat at the gap, stop without publication.
5. Obtain separate explicit authorization for the exact historical replay only after gates 1–4 pass.

Until then, **NO-GO**. This report and its supporting records do not change frozen inputs, M0–M4 protocols, the default strict policy, or historical-evaluation authorization.
