# Backup, restore and rollback (operator procedure)

Run only as the administrative maintenance identity on the dedicated host. Backup root must be a distinct mounted filesystem and mode 0770 root:athena-custody-admin. Broker, custodian, Track A, Track B research, and general research identities must not have backup access. Never include a real Track A package in synthetic acceptance.

1. Stop/lock the relevant service; record package IDs and manifest SHA-256 values.
2. Copy immutable package trees to a new timestamped directory under BACKUP_ROOT using `rsync -a --numeric-ids --checksum`; refuse an existing destination.
3. Create a sorted `sha256sum` inventory over regular files and record it outside the backup volume in the external audit endpoint.
4. Verify with `sha256sum -c`, file counts and manifest IDs. The backup identity is root/admin only; service identities have no backup read permission.
5. Restore only to a newly created empty staging directory. Verify the inventory before publication. Refuse to overwrite any existing custody object.
6. Reapply root/package owner, group, ACL and mode from the approved configuration; run `verify-identities.sh` and the broker synthetic integration suite before allowing service startup.
7. Record source and restored inventory hashes, mount IDs, ACL output and operator identity in the external audit service.
8. Rollback: stop services, move the failed newly published object to a separately protected quarantine name, restore the previous content-addressed object into an empty staging directory, verify all hashes, reapply ACLs, then atomically rename. Never overwrite or delete the original backup.

This procedure does not provide WORM by itself. The current broker stores a local hash-chained audit file; retention and deletion resistance depend on a separately administered backup/audit service and storage policy. GitHub CI does not verify independent production restoration.
