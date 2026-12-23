# Linux custody deployment package

## Status

Reference target: Ubuntu Server 24.04 LTS (systemd, ext4 or XFS, POSIX ACL support). This package is not provisioned in the managed AppContainer. It defines repeatable host steps and a synthetic host permission harness; an administrator must execute and attest them on the dedicated VM. No real data is included.

Minimum: dedicated VM, root access during provisioning, separate primary and backup filesystems, `acl`, `rsync`, `util-linux` (`runuser`/`findmnt)), systemd, four service identities, externally pinned config, and an external append-only audit endpoint. Do not mount either custody root into the repository or a general research container.

## Files

- `provision.sh`: idempotent root setup; refuses nonempty unmarked roots, symlinks, overlapping roots, repository descendants, and backup on the primary filesystem.
- `verify-identities.sh`: runs synthetic read/write probes as actual Linux identities. Requires an administrator and empty roots or its own generated marker directory.
- `backup-restore.md`: separate-volume backup, verify, restore-to-new-location, and rollback procedure.
- `custody.env.example`: path/config template only; copy to root-owned `/etc/athena-custody/provision.env`.
- `systemd/`: service sandbox templates. ExecStart helpers must be installed from a separately reviewed package; units are intentionally disabled until that integration exists.

## Provision

1. Attach and mount dedicated storage; keep the backup filesystem distinct (`findmnt -T` device check is enforced).
2. Review and copy the config template. Do not put signing private keys in the repository.
3. Run `sudo deploy/custody/linux/provision.sh /etc/athena-custody/provision.env`. Re-running is allowed only after root markers exist; existing data is not removed or replaced.
4. Run `sudo deploy/custody/linux/verify-identities.sh /etc/athena-custody/provision.env`.
5. Have the administrator record command output, host image digest, ACL listings, mount IDs, policy/trust hashes, external audit endpoint identity, and restore test evidence.
6. Install the application service wrapper only after its launcher binding is reviewed. Configure an independent broker per domain/root. No Track A launcher is supplied by this package.

## Boundaries and guarantees

The scripts establish filesystem permissions only when actually run by root on the target VM. The broker still authorizes reads inside cooperating workflows. Filesystem ACLs deny direct Track B/general reads of Track A, deny Track B research writes to Track B, and deny Track B custody access to Track A. They do not authenticate broker grants.

External audit is a required deployment dependency, not a local JSONL claim. Until an endpoint with documented append-only retention and authenticated transport is provisioned and tested, audit is tamper-evident only and WORM is **not established**. Backups remain inaccessible to service identities; restore is to a new empty staging root, then ACLs are reapplied and verified. Do not use real Track A data in the acceptance harness.
