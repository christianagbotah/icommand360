# Independent-host disaster-recovery drill — iCommand360 evidence vault

## Release status and boundaries

This is a **read-only** recovery verification kit. It never connects to or
modifies a production PostgreSQL database, never changes original incident
evidence or legal holds, never deletes backups, and does not authorize
production customer evidence uploads.

The kit includes:

- `ops/independent-recovery-drill.py`: independent Linux host entrypoint
- `ops/verify-evidence-snapshot.py`: restored database and evidence SHA-256
  verification (installed **beside** the entrypoint)

The source VPS has a functioning encrypted LOCAL restic backup and a
root-owned verified snapshot receipt. The remote off-VPS destination is **NOT
CONFIGURED** as of 2026-11-25; no real remote recovery exercise can be
completed until the external provider, identity and separately escrowed
decryption secret are approved.

### Success conditions

The drill requires a **second authorized Linux host**, NOT
`vps.lightworldtech.com` and not a cloned machine operating under the
same hostname. The script compares the snapshot's originating host with
the recovery host and rejects identical names. Hostname comparison is a
safety check, not cryptographic proof of distinct physical infrastructure;
the operator must independently attest the separation.

A successful run means all of the following held:

1. An operator explicitly selected a 64-character snapshot ID from the
   **remote** encrypted restic repository.
2. The repo uses an approved remote provider (SFTP with SSH host-key pinning,
   HTTPS REST/S3 or an approved B2/GS/Azure provider), not a local path or
   the originating VPS.
3. The separate machine could decrypt, index-check and download that
   snapshot using an independently escrowed recovery password.
4. The restored paths were exactly the expected private-evidence root
   and one audited temporary database/manifest staging root.
5. The PostgreSQL custom archive was readable, contained the expected
   evidence table and **fully decompressed** into `/dev/null` with no DB
   connections, schema changes or SQL output retained.
6. The manifest database SHA-256 and the size/SHA-256 of EVERY restored
   attachment matched, with no missing, extra, or symlinked attachments.
7. Plaintext was stored only within a random 0700 temporary directory
   under a protected root-owned scratch area, then removed.
8. An optional 0600 recovery report contains only verification metadata
   (selected snapshot ID, source/recovery host, time, counts and result).

**It does not yet prove** successful migration into a clean PostgreSQL
server, correctness of tenant/branch authorization after rebuilding
the application, CCTV/NVR recovery, or legal/operational acceptance. Those
are additional release gates that need a supervised full-service drill.

## Separate machine prerequisites

On an independent, approved Linux recovery machine install Python 3.9+,
`restic` and a compatible PostgreSQL client providing `pg_restore`.
Provision enough disk space for a complete plaintext snapshot recovery
(minimum 4 GiB free, more when client data grows). All keys must remain
root-only and be obtained through an approved escrow process, **not**
copied from ChatGPT, GitHub, the app repository, or an insecure message.

Example root-only directory preparation on the **recovery computer**:

```bash
sudo install -d -m 0700 -o root -g root /srv/icommand360-recovery
sudo install -d -m 0700 -o root -g root /srv/icommand360-recovery/scratch
sudo install -d -m 0700 -o root -g root /srv/icommand360-recovery/reports
sudo install -d -m 0700 -o root -g root /etc/icommand360-recovery
sudo install -d -m 0755 -o root -g root /opt/icommand360-recovery
```

Obtain the two source scripts from a **reviewed and pinned GitHub commit**,
verify their provenance and install both together under
`/opt/icommand360-recovery/`. Do not use editable code fetched from a
stranger or write credentials beside the scripts.

Store the independently escrowed restic password at
`/etc/icommand360-recovery/restic.password`, owner root and mode 0600.
For SFTP also store the dedicated approved private SSH key at
`/etc/icommand360-recovery/offsite-ssh-key` and the trusted out-of-band
pinned host key(s) at
`/etc/icommand360-recovery/offsite-known-hosts`, each root 0600.
Never disable `StrictHostKeyChecking`, ignore certificate validation or
embed passwords/tokens in the repository URI.

## Execute one non-destructive drill

These are **examples**, not configured credentials or an authorization to
send customer evidence to an arbitrary endpoint. Supply the actual
approved remote repository and the remote snapshot ID recorded by
the protected offsite-verification service.

For an approved HTTPS S3-compatible bucket:

```bash
sudo python3 /opt/icommand360-recovery/independent-recovery-drill.py \
  --repository 's3:https://approved-storage.example.org/approved-icommand360-vault' \
  --password-file /etc/icommand360-recovery/restic.password \
  --snapshot-id 'REPLACE_WITH_64_CHARACTER_APPROVED_REMOTE_SNAPSHOT_ID' \
  --scratch-dir /srv/icommand360-recovery/scratch \
  --report-file /srv/icommand360-recovery/reports/drill-001.json
```

For approved SSH/SFTP:

```bash
sudo python3 /opt/icommand360-recovery/independent-recovery-drill.py \
  --repository 'sftp:approved-backup-user@approved-other-host.example.org:/vault/icommand360' \
  --password-file /etc/icommand360-recovery/restic.password \
  --snapshot-id 'REPLACE_WITH_64_CHARACTER_APPROVED_REMOTE_SNAPSHOT_ID' \
  --scratch-dir /srv/icommand360-recovery/scratch \
  --sftp-ssh-key /etc/icommand360-recovery/offsite-ssh-key \
  --sftp-known-hosts /etc/icommand360-recovery/offsite-known-hosts \
  --report-file /srv/icommand360-recovery/reports/drill-001.json
```

For other approved cloud providers, provision credentials using
least-privileged cloud identity or transient protected environment
variables supported by restic; do not embed credentials in the URI.

The expected console output is:

```text
INDEPENDENT_RECOVERY_DRILL_PASS evidence_files=N evidence_bytes=N database_sha256=match evidence_sha256=match
PRODUCTION_DATABASE_UNCHANGED=1 PLAINTEXT_RESTORE_CLEANED=1
```

Any error means the drill FAILED. Do not mark offsite backup certified,
activate real-client uploads, or change risk/retention policy from a
partial success. The report is only created on a complete success and
cannot overwrite a previous report.

## Additional supervised full application recovery

After this cryptographic integrity drill passes, prepare a separately
authorized and isolated PostgreSQL instance on the independent host,
restore the archive with approved access controls, deploy a pinned
iCommand360 app release in a **separate non-public test environment**,
reproduce HEAD OFFICE and branch access checks, preserve existing
legal holds, verify original incident/custody logs, and document
functional test results with the independent operator.

This second stage requires an approved exercise plan and is
intentionally NOT automated by the read-only tool because it could
otherwise create live credentials, send notifications or expose
incident details.

## Operator sign-off

Record the provider and backup location approval, exact snapshot ID,
time, source VPS identity, separate recovery host identity, remote key
escrow verification (without copying the secret), report location,
attachment count, PostgreSQL archive-check result, documented
data-protection constraints, unresolved issues, and independent reviewer
name/sign-off.

The remote replication timer should remain disabled until its
first authorized full independent recovery and retention/legal review.
The distinct real-client intake flag
`IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS` must also remain disabled until
all custody release criteria are approved.

## Development / lab tests are NOT disaster-recovery certification

The source VPS has passed isolated unit tests and a **local-only**
integration of the portable restore code against its already encrypted
demo evidence snapshot. That validates the tool's parsing, PostgreSQL
archive decompression, file hashes and cleanup mechanics.

Because the lab runs on the **same VPS**, it cannot be used as evidence
that backups survive that VPS's destruction; it did not involve a real
offsite bucket, independent remote host or independently escrowed
recovery key. No externally stored customer evidence was accessed.
