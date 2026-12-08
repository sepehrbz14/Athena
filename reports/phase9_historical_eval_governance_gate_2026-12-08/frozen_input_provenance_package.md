# Frozen Input Provenance Package

**Status:** Original authoritative input manifest remains missing. This package records available corroboration; it is not a replacement manifest.

## Exact frozen inputs and existing commitments

| Input | SHA-256 | Bytes | Rows |
|---|---|---:|---:|
| `reports/independent_signal_research_gap_parity_2026-11-05/signals.csv` | `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7` | 74,635,393 | 51,292 |
| `tests/tests/combined.csv` | `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d` | 13,647,229 | 232,608 |
| `reports/independent_signal_research_gap_parity_2026-11-05/run_metadata.json` | `49beadbdb4cca781c20f37c5d8e651d4eebb3e5da429be3b1d7e2e6ef7a1a6cc` | 600 | metadata |

Existing corroborating records:

1. Phase 5 run manifest at `reports/phase5_strategy_diagnostics_2026-11-18/run_20261118T120809Z/manifest.json`, SHA-256 `c737b7ff0765ee714e7531b83947370c280f9420c084f1a82e34ec596c29e6e5`. It records the three hashes above and source commit `6b6d3b9e64c80ce99d284b76f86bc79126a09dd5`, with `source_worktree_dirty=true`.
2. Clean-checkout verification at `reports/phase5_final_hardening_2026-11-18/clean_checkout_verification_d256a18.json`, SHA-256 `7285e4cd076e905624ef22990955fa5e2e62c26cd7c51294e2d8c45c04615755`. It records the frozen hashes and a clean checkout at `d256a182b578e1daba09e3dbc3c6bce6e82d0479`.

These are Phase 5 run/reproduction records. The Phase 5 manifest is not the `athena.frozen-signal-input-manifest.v1` byte stream, and the clean-checkout record is not an original signed input commitment. Neither has a separate trusted signature/checkpoint proving it was the original Phase 4 manifest.

## Search completed

- Inspected all currently available local and remote Git refs and reachable path history. The frozen-input schema exists; no original input-manifest instance was found. Search included historical trees, not only the current branch.
- Inspected branch `phase3-finalization` and other relevant signal/research branches; they contain signal captures and research-output manifests, not the original Phase 4 input manifest.
- No local Git tags are present. (The similarly named `phase3-finalization` ref is a branch.) The previously checked GitHub tag listing was also empty.
- Available GitHub branch heads were searched. No original manifest was found. The previously checked GitHub releases listing was empty and Actions artifact listing returned zero artifacts.
- Searched accessible Athena research outputs, including Phase 4/5 report directories, run metadata, Phase 5 manifests, clean-checkout records, and dated experiment manifests. No file matching the original input-manifest role and provenance was found.
- The M3/M4 branches and artifacts do not hold a backup of this Phase 4 input manifest.

## External recovery status

Recovery from an external authoritative backup or custodian is **not established**. No OneDrive version-history/backup connector, backup catalog, email, ticketing, or infrastructure-owner contact channel is available in this session. No custodian or owner identity is recorded in the accessible repository documents. This means we cannot claim that no external backup exists; an authorized custodian must check the original storage/version history and provide the untouched original bytes plus an independently verifiable hash/signature or provenance chain.

If the custodian confirms the original cannot be recovered, the current Phase 4/9 input contract has no permitted substitute. A protocol owner must decide whether to remain blocked or separately authorize a versioned change to input admission. No such exception or protocol change is made here. A new document reconstructed from `run_metadata.json` or the Phase 5 derivative records would not be the original and must not be presented as one.
