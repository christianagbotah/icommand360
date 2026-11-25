# iCommand360 incident evidence backup & recovery runbook

## Scope, security and current limitation

An independent root-protected **encrypted local** restic repository under
`/home/lightworld/backups/icommand360/encrypted-restic` stores a complete
PostgreSQL custom-format database dump and the private incident evidence tree.
The snapshot also includes an encrypted SHA-256 inventory of every registered
attachment. CCTV *references* remain references; this does not capture any
external NVR footage. Attachment files previously marked unscanned remain
quarantined after a database restore.

**The repository and its decryption key are on the same VPS.** This protects
against accidental file deletion or accidental database loss, but not complete
server loss. Do not call this off-server disaster recovery. No offsite
destination is connected and no evidence data is sent to a third party.

## Operator-only installation

Repository source lives in `ops/`. Scheduled execution MUST use the
root-owned installed copies from `/usr/local/libexec/icommand360/`. Never
run a root systemd service directly from the app-owned, Git-writable checkout.
The installed database helper and application `.env` execute only as
`lightworld`, never as root. PostgreSQL credentials stay out of process
arguments.

The backup encryption key is root-only under
`/etc/icommand360/evidence-restic.password` (0600). **Never paste, upload,
commit, log or send the key in chat.** Losing this key makes repository
decryption impossible. Approved independent key escrow and offsite repository
replication are required for production custody readiness.

The systemd service runs with CPU, memory and filesystem restrictions and
uses a nonblocking lock so concurrent backup executions are refused.

## Scheduled operations

- Service: `icommand360-evidence-backup.service`
- Timer: `icommand360-evidence-backup.timer`
- Calendar: daily at **04:37 UTC**, randomized by up to 3 minutes
- Repository: encrypted/deduplicated, root-only, no automatic pruning
- Storage guard: abort below 4 GiB free
- Each run checks every live attachment SHA-256, creates a PostgreSQL dump,
  takes the encrypted snapshot, ensures the inventory did not change during
  capture, and decrypts/restores the snapshot to a temporary protected folder.
- Restore validation checks `pg_restore --list` for the incident evidence
  table, database-dump SHA-256, every file's size/SHA-256, and that no
  attachments are missing or extra.
- Plaintext staging is deleted after success/failure/interruption, except
  after unavoidable external power loss or SIGKILL, which requires manual
  inspection of `/home/lightworld/backups/icommand360/.restore-check.*`
  and `.evidence-staging.*` before further operations.

Read-only operator checks:

```bash
systemctl is-active icommand360-evidence-backup.timer
systemctl show icommand360-evidence-backup.service -p Result -p ExecMainStatus
systemctl list-timers --all icommand360-evidence-backup.timer
journalctl -u icommand360-evidence-backup.service --no-pager -n 45
/usr/local/libexec/icommand360/evidence-backup.sh verify
```

Manual verified backup (runs as root only):

```bash
systemctl start icommand360-evidence-backup.service
systemctl show icommand360-evidence-backup.service -p Result -p ExecMainStatus
```

**Never** manually copy unencrypted database dumps or incident attachments to
shared/public folders, GitHub, or arbitrary cloud services. Never restore the
PostgreSQL dump over live production without an approved downtime and a
separate branch/tenant reconciliation and recovery drill.

## Failure actions

- **Tampered, symlinked, unreadable, orphaned or missing file:** audit aborts.
  Preserve originals and audit records; investigate custody and permissions.
- **Insufficient space, failed database export or restic verification:** job
  fails; last successful encrypted snapshot is preserved.
- **Missing password:** stop; never overwrite or regenerate a password for an
  existing repository, or the backups become unrecoverable.
- **Off-VPS replica configuration:** local backups now write a protected
  `verified-local-snapshot.json` receipt ONLY after a complete encrypted
  database and attachment restore check. The optional remote replicator
  requires that receipt and a separate encrypted repository, then downloads
  and checks the remote copy. The offsite timer is disabled until an
  explicitly approved remote destination, dedicated key and independently
  recorded key escrow exist. See `docs/offsite-evidence-recovery.md`.
- **Malware scanner unavailable or signatures stale:** new evidence scan
  verdicts fail closed, and unscanned/failed files remain quarantined. A
  database backup does not certify evidence as malware-free. See
  `docs/evidence-malware-scanner-operations.md` for the independent scanner
  health check and signed definition update procedure.
- **Legal hold:** backup runs never delete any evidence or perform automatic
  repository pruning. Retention policy and legal approval are needed before
  any future snapshot-retention job is considered.

For the full read-only recovery exercise on a separate authorized Linux
computer, see `docs/independent-host-recovery-drill.md`.
The new tooling validates a complete PostgreSQL archive stream and all
attachment hashes but intentionally does NOT initialize or overwrite a
production database.

## Outstanding production release gates

1. Keep the deployed ClamAV scanner and current signature database healthy;
   verify the actual benign and harmless EICAR INSTREAM tests after upgrades.
   Update ClamAV when a supported newer EPEL build becomes available.
2. Obtain approval for an encrypted **off-VPS repository** and independent
   protected backup-key escrow. Test offsite upload and a restore on an
   independent machine, including database and attachment integrity.
3. Implement independent scheduled failure monitoring and alerting, legally
   approved retention schedules and periodic complete recovery drills.
4. Validate client-specific Ghanaian data-protection, retention, and physical
   CCTV/recorder custody requirements before onboarding real evidence.
