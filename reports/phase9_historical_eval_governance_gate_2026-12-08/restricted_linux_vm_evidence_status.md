# Restricted Linux VM — Evidence Status

**Status:** Not provisioned/verified. Historical evaluation remains blocked.

## Evidence required by M3

The authoritative M3 acceptance record requires an identified hypervisor, independently verified VM and host/guest configuration, immutable reviewed image digest, signed verifier identity, exact input/output transfer path, read-only inputs, exclusive bounded output, disabled network, absent credentials and holdout, unprivileged runtime, denied devices/host namespaces, and externally enforced CPU/memory/disk/time limits. Evidence must be preserved as immutable artifacts. Windows CI is supplemental and is not an isolation substitute.

The adversarial suite must demonstrate:

1. Network and DNS unavailable from guest.
2. Host filesystem, secrets, registry database, unrelated repository paths, and holdout inaccessible.
3. Input mounts cannot be written or altered.
4. Path traversal and symlink escapes are blocked; output paths cannot overwrite existing artifacts.
5. Privilege escalation, device access, host namespaces, and process escape are denied.
6. CPU, memory, disk, output-size, and wall-clock limits are enforced; timeout is fail-closed.
7. Input/output transfer hashes match the host-side records, and the exact environment/image digests are recorded.

## Checks available in this session

- Host is Windows 10.0.26300.
- WSL is present, but `wsl --list --verbose` returned `Wsl/E_ACCESSDENIED`.
- `Get-VM` is present, but VM enumeration and `Get-CimInstance Win32_ComputerSystem` returned access denied.
- Docker, Podman, VirtualBox, VMware `vmrun`, libvirt/virsh, QEMU, Terraform, and Azure/AWS/GCP CLIs were unavailable.
- The M3 checklist on `origin/codex/m3-admission-input-integrity` still marks VM provisioning/verification and adversarial execution incomplete.
- No signed M3 verification permit or immutable environment evidence package was found in accessible repository/workspace artifacts.

These are failed access/provisioning checks, not successful isolation evidence. The blocker requires an infrastructure owner with an authorized provisioning environment and an independent verifier. No VM was provisioned and no adversarial test was run in this session.

## Required external handoff

The infrastructure owner must provide a named contact and complete environment package containing hypervisor identity, VM specification, immutable image digest, restricted mount/transfer design, enforced controls, signed independent verifier record, adversarial test logs, and immutable hashes for all evidence. This session has no connected infrastructure, email, chat, or ticketing channel and cannot submit the request directly without an owner/contact route.
