# Linux custody deployment package

## Scope and status

Reference target: Ubuntu Server 24.04 LTS. The runnable Track B service and disposable-root acceptance harness are included. The package does not provision a production VM and does not provide external WORM retention.

Track A stays unavailable through this service. There is no genuine frozen-workflow launcher with verifiable readiness evidence, and no Track A socket or root is configured in the Track B service. The real reserved dataset must never be used by the synthetic acceptance job.

## Identity and storage model

The provisioning script consumes a root-owned JSON file; it never sources a shell file. It provisions dedicated accounts and groups:

| Identity | Direct storage access | IPC authority |
|---|---|---|
| athena-track-a | Track A root only | No service enabled |
| athena-track-b-custodian | Track B quarantine only | Signed Track B admission |
| athena-track-b-broker | Track B root, quarantine read, local audit | Serves admitted Track B reads and performs authorized admissions |
| athena-track-b-research | No protected storage | Signed Track B read through broker socket |
| athena-custody-admin | Backup root only | None |
| athena-general-research | No protected storage | None |

Track B storage is broker-owned mode 0700. Research cannot traverse it. The custodian stages packages in a separate custodian-owned quarantine root and gives the broker only a package ID over IPC. The broker derives the manifest path under its pinned quarantine root, rejects symlinked package roots, validates signed admission, and publishes using the existing broker. The research identity can connect to the broker socket but cannot declare its own principal. Linux SO_PEERCRED supplies its UID, which a root-pinned service configuration maps to a fixed principal and operation set.

Track B research opens a signed read grant once per socket connection. The broker returns a validated dataset handle. Later file requests accept only manifest-listed relative member names and are rehashed by the existing handle; the IPC protocol contains no arbitrary filesystem path, track name, or caller principal. A dropped connection consumes the one-use grant; the client must obtain a new grant. Broker or audit failure raises an error and never triggers a direct filesystem fallback.

The service cannot read Track A. The Track A identity can read only the Track A root. General research and the Track B identities cannot read Track A. Backup storage is on a different filesystem and is accessible to the administrative maintenance identity, not service identities.

## Requirements

Use a dedicated Ubuntu Server 24.04 LTS VM with systemd. The administrator needs root for identity, path, unit, and storage setup. Use POSIX ownership/modes and distinct mount points for protected storage and backup. backup_root must report a different st_dev from Track A, Track B, quarantine, and audit roots. Parents must be root-owned and not group/world writable. Symlinked ancestors, overlapping roots, repository-contained roots, unsafe ownership, unmarked existing roots, and same-filesystem backup are rejected.

Install Python 3 and venv support, runuser, useradd, groupadd, systemd, systemd-analyze, pip, and ShellCheck for acceptance testing. The production broker package installs its declared Python dependencies inside a root-owned virtual environment.

## Provisioning

1. Place an exact, administrator-verified release checkout in a root-owned, non-group/world-writable directory, for example /opt/athena-custody/release. Verify its commit and record a release hash before running privileged steps.
2. Review provision.json.example, set actual absolute roots and the repository/release root, then install it as /etc/athena-custody/provision.json, owner root:root, mode 0600. The configured backup path must already be on a separately mounted filesystem.
3. Run sudo deploy/custody/linux/provision.sh /etc/athena-custody/provision.json. Re-running is safe only when each existing root has the expected domain marker, owner, group, and mode. Provisioning never recursively changes existing data.
4. Put track-b-broker.json, the trust store, and policy under /etc/athena-custody. The service config and trust/policy files must be root-owned, group-readable only by athena-custody-config, and not group/world writable. The config must use actual service UIDs and exact root IDs. Pin its SHA-256 in track-b-broker.env; install that file root-owned mode 0600. Trust-store and policy SHA-256 values are pinned inside the root-protected broker config. Independent pin custody outside the host remains a production prerequisite; same-host root configuration is not an external security authority.
5. The private Ed25519 signing keys remain with their separate authorization issuer and are never copied to Athena research identities or Git. Trust records must give separate Track B custodian and research principals.
6. Run sudo deploy/custody/linux/verify-identities.sh /etc/athena-custody/provision.json. This performs actual directory traversal, marker reads, create, modify, rename, and delete probes under each Linux UID.

To install and enable the Track B unit, pass the exact root-owned release directory:

    sudo deploy/custody/linux/install-services.sh /opt/athena-custody/release

The installer validates the root-only EnvironmentFile, installs the release in /opt/athena-custody/venv, installs all broker schemas beside the installed Python package, verifies the entrypoint and systemd unit, runs check-config as the broker identity, and only then enables and starts athena-custody-track-b.service. --prepare-only performs package/config/unit validation without enabling a service, for disposable acceptance runs.

The Track B unit has User=athena-track-b-broker, primary Group=athena-track-b-ipc, plus the quarantine/config supplementary groups. RuntimeDirectory creates a broker-owned mode 0750 socket directory; the service creates the socket as mode 0660 with the IPC group. The research and custodian identities are mapped by UID using kernel peer credentials. The caller cannot select its service principal. No Track A service unit is installed or enabled.

Use rollback.sh --dry-run to inspect rollback. Normal rollback stops and disables the Track B unit and removes only its unit file. It deliberately preserves custody roots, audit records, keys, configs, and backups.

## Synthetic acceptance and CI

The dedicated Ubuntu CI job provisions temporary OS identities and roots, invokes the privileged provisioning script twice, rejects a same-filesystem backup, runs actual identity permission probes, installs the service package in a disposable root-owned release, verifies systemd syntax/ExecStart, starts the broker under its real service UID, and performs signed synthetic admission and research reads over the Unix socket. It also checks direct storage/socket denials, symlink staging rejection, invalid trust pin rejection, audit failure/tampering, broker-unavailable no-fallback behavior, concurrent one-use authorization, and rollback dry-run preservation. Its temporary packages and keys are synthetic; it does not open real reserved data. The runner is disposable CI, not a production VM.

The standard Ubuntu/Windows Python 3.13 regression job remains separate. Green CI proves the package and host-level synthetic harness work on an ephemeral GitHub Ubuntu runner; it is not independent security acceptance of a production host.

## Audit, backup, and remaining guarantees

The existing broker writes a local hash-chained audit file in the protected audit root. The service fails closed when it cannot read or append that file, and CI verifies chain tampering detection. This is not external append-only or WORM storage: a host administrator can rewrite the complete local chain. No external audit backend is provisioned or claimed.

The separate backup filesystem is restricted to athena-custody-admin, and the existing restore procedure must restore to an empty staging directory, verify all committed hashes, then reapply and test OS permissions. The GitHub CI harness verifies backup-root access controls, not independently administered backups or production restoration. A second administrator, separate backup credentials, retention policy, and independently witnessed restore remain infrastructure requirements.

This is application plus OS control on the test host, not a complete hostile-root boundary. Root can read all roots, replace the service, and alter local audit. External audit retention, backup administration, production provisioning, and independent acceptance remain outstanding.
