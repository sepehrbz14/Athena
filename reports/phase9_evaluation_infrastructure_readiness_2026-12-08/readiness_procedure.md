# Evaluation Infrastructure Readiness Procedure v1

## Purpose and status

This procedure checks whether a specific frozen historical Phase 9 replay is
eligible to start. It does not start a replay, M3 evaluation, or M4 family
qualification. `READY` means only that every externally signed prerequisite is
bound to this exact request; a separate run authorization is required and is
checked as one of those prerequisites. The present gate result is **NO-GO**.

The machine implementation is `crypto_bot.evaluation_readiness`; schemas are
under `schemas/athena_evaluation_*_v1.schema.json`. The command writes an
exclusive, new report directory and exits `0` only for `READY`, otherwise `2`:

```powershell
python -m crypto_bot.evaluation_readiness `
  --request X:\evaluation-gate\request.json `
  --evidence X:\evaluation-gate\signed-evidence.json `
  --trust-bundle X:\evaluation-gate\trust-bundle.json `
  --report-dir .\reports\phase9_evaluation_readiness_<unique-id>
```

The trust bundle must be outside the checkout. Its complete SHA-256 must be
provided independently by the restricted launcher in
`ATHENA_EVALUATION_GATE_TRUST_BUNDLE_SHA256`. Missing signed evidence is a
normal `NO_GO`, not permission to infer a missing decision.

## Required gates and role separation

The canonical request binds an evaluation ID, exact source commit, all frozen
input paths/hashes, original manifest path, pinned configuration and policy,
gap impact report, M3/M4 evidence, output target, and scope. Six separate Ed25519
keys sign records for:

1. **Manifest custodian:** authenticates the unmodified original manifest and
   its capture approval provenance.
2. **Protocol owner:** confirms strict continuity or authorizes the exact
   semantics of `flat-account-continuation.v1` for the request.
3. **Independent verifier:** attests the VM/hypervisor, immutable evidence,
   isolation controls, and adversarial test results.
4. **M3 attestor:** binds verified M1/M2 admission, lifecycle, provenance, and
   M3 gate evidence to its accepted source commit.
5. **M4 attestor:** binds the approved Bonferroni amendment, authorized family
   validation/report, outcome, and bootstrap limitation to its accepted commit.
6. **Evaluation authorizer:** signs a single exact evaluation ID and scope.

The trust bundle digest is an out-of-band launcher pin. Evidence records are
request-bound and expire in UTC. The runtime must be Linux and match the
independently attested VM image and instance. Evidence and report bytes are
hashed into the readiness result. Synthetic tests use generated ephemeral keys
and do not constitute real attestations.

The independent verifier must also attest a WORM authorization-consumption
ledger outside the checkout. The launcher exposes its pre-provisioned directory
as `ATHENA_EVALUATION_AUTHORIZATION_LEDGER`; the verifier signs that exact
resolved locator and its immutable retention status. Preflight checks that the
request-derived one-use marker is absent but does not write it. Immediately
before ingestion, the replay API creates that marker atomically with
exclusive-create semantics and fsync. Concurrent use permits only one winner.
If the process crashes after consuming the marker, the authorization stays
burned; operators must preserve it and obtain a new evaluation ID and signed
authorization. A missing, reused, or unverified ledger blocks the run.

The M4 readiness requirement is intentionally fail-closed. M4 statistical
qualification is currently unauthorized; until the applicable owner authorizes
and completes the required M4 validation, this gate cannot permit a replay.
The approved Bonferroni amendment preserves the family-size denominator and
does not establish finite-sample validity of the bootstrap marginal tests.

## Isolation provisioning and independent verification

Infrastructure owner must provision an offline Linux VM with a declared KVM or
equivalent hypervisor boundary. The reproducible provisioning record must pin
the VM image digest, provisioning recipe, host and guest configuration hashes,
resource limits, and instance identity. The VM must have no network interface,
credentials, host secret/registry access, holdout mount, privileged device, or
unbounded output. Frozen inputs enter through a hash-verified read-only mount;
outputs leave through a size-bounded exclusive mount. Runtime resource limits
are 1,800 wall seconds, 8,192 MiB memory, 512 MiB output, one worker, and
offline-only.

An independent verifier (not the VM operator) must execute and preserve results
for the exact adversarial cases:

- deny DNS/network access;
- deny host secret, registry, and prospective-holdout reads;
- reject writes to frozen input mounts;
- reject symlink/path traversal outside mounted inputs and output;
- reject existing output overwrite;
- reject privilege escalation and device access;
- prevent process escape and enforce time and resource limits;
- verify hashes at both input and output transfer boundaries.

Evidence must include the provisioning recipe, signed host/guest configuration,
image digest, verifier identity, test commands and raw results, relevant VM
logs, transfer hash records, and a signed final attestation. Store the package
in immutable/WORM storage and record its locator and SHA-256. An unavailable
WSL/Hyper-V query or a CI test is not isolation evidence. No such VM or evidence
package is currently available.

## Gap policy and input provenance

`strict-continuity.v1` remains the default and rejects the observed gap. The
only opt-in alternative is the proposed
`flat-account-continuation.v1`, still **unauthorized**. It permits continuation
only at the reviewed 96 missing 15-minute interval discontinuity and only when
the same fresh account has no positions, pending orders, or reservations at the
boundary. Otherwise the run fails without publication. No candles, execution,
funding, stop, liquidation, or delayed signal are inferred. An eventual result
would be conditional on observed data and would omit opportunities during the
missing interval. Protocol-owner authorization must be a separate signed record.

Known frozen input digests are corroborated by Phase 5 historical records:

- signals `0135f4f2329303662ffcb8d63a4d8aa954cde77cfb65accc51c815de5d9fc6f7`;
- candles `5a9a149c5e35cd543280ca432daacf05fe3842ff063358df3d386e8140e1cf3d`;
- metadata `49beadbdb4cca781c20f37c5d8e651d4eebb3e5da429be3b1d7e2e6ef7a1a6cc`.

These records corroborate exact bytes; they are not the missing original
authenticated input manifest. The gate requires that exact original artifact
and refuses reconstruction from `run_metadata.json` or derivative reports.

## M3/M4 and holdout boundaries

M3's accepted code is `2000d5c0d8bd9bd74afefef71e0e775fd191a592`, but
independent restricted-VM and adversarial acceptance remains incomplete. M3
attestation must verify M1/M2 trust and lifecycle recovery, exact input/package
provenance, and no holdout access. M4's accepted code is
`269bf1b2aea617a131e81d58f3d33014ab8f22ec`; its qualification gate is disabled
pending authorization and valid statistical prerequisites. The approved M0
Bonferroni-bound amendment is pinned by ID
`sha256:693ba1f2f357788ebf9348685c44e4d03ef4915a322e31c72e1cd13654d2f1a9`.

The VM must not mount the holdout, the evaluator must not enumerate it, and the
holdout hash/location must not be disclosed to candidate or evaluation code.
The verifier must prove this via mounts, access-control tests, and host audit
evidence. No prospective holdout access occurred while preparing this package.

## Failure semantics and rerun procedure

Any absent, malformed, unsigned, expired, conflicting, or stale input/evidence
blocks readiness. The original manifest and immutable external trust root cannot
be reconstructed by the gate. Reports bind the exact canonical request and
input hashes. The replay entry point independently reruns the gate before
admission/execution and verifies the same request paths, effective configuration,
and policy, then atomically consumes the one-run authorization before opening
the frozen ingestion pipeline. A standalone `READY` report cannot be substituted
for the signed evidence, nor can it consume or authorize a run. Ingested input
and original-manifest hashes are compared against the preflight-bound hashes to
reject path replacement between verification and ingestion. Evaluation output
must use a new unique path.

After blockers are resolved, recreate a request from the recovered original
manifest and exact artifacts; obtain the required signed evidence; run the
readiness command into a new dated directory; review the full JSON and Markdown
result. Only if every check passes and a separate exact one-run authorization is
present may the command below be run inside the independently verified VM:

```bash
python -m crypto_bot.portfolio_paper_replay \
  --signals /mnt/athena-input/signals.csv \
  --metadata /mnt/athena-input/metadata.json \
  --candles /mnt/athena-input/combined.csv \
  --input-manifest /mnt/athena-input/original_manifest.json \
  --readiness-request /mnt/athena-input/gate/request.json \
  --gate-evidence /mnt/athena-input/gate/evidence.json \
  --trust-bundle /run/athena-trust/trust-bundle.json \
  --market-gap-policy strict-continuity.v1 \
  --output /mnt/athena-output/phase9-replay-<unique-id>
```

The default command uses strict continuity. Using the proposed gap-aware policy
requires its signed protocol-owner decision and identical configuration hash
and request policy. The readiness check itself never runs this command.

## Current blockers

1. Original manifest and authenticated custodian provenance are unavailable;
   external custodian/backup search is pending.
2. Gap-policy protocol-owner decision is pending; strict is default.
3. Restricted Linux VM, independent verification, immutable evidence archive,
   and adversarial test results are absent.
4. M3 isolation acceptance and signed readiness evidence are incomplete.
5. M4 family qualification remains unauthorized/disabled; required M4 evidence
   is absent.
6. No separate exact one-run evaluation authorization is recorded.

Therefore the only valid current outcome is **NO-GO**.
