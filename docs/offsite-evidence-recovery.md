# iCommand360: independent off-VPS evidence preservation

## Deployment status — configuration required

The opt-in remote replication program, `ops/offsite-evidence-recovery.py`,
is installed as a root-owned executable in
`/usr/local/libexec/icommand360/`. The corresponding
`icommand360-offsite-evidence.service` and
`icommand360-offsite-evidence.timer` units are installed, but the timer is
**DISABLED**. There is currently **no approved remote repository, offsite
credential or independently escrowed recovery key**. Do not enable the
timer or claim off-server disaster recovery until those prerequisites are
provided and a real off-server recovery test passes.

The existing `icommand360-evidence-backup.timer` remains ENABLED. Its
local encrypted repository is still on the VPS. After the normal
database-and-attachment restore check passes, it writes a 0600 root-owned
`verified-local-snapshot.json` record containing only the verified
snapshot identity, timestamp and paths. The offsite replicator refuses
stale snapshots, changed snapshot identities and unverified backups.

## Supported transport choices

Choose ONE genuinely independent storage location with an explicitly
approved contract, retention policy and data jurisdiction:

- SSH/SFTP repository on a **different physical/virtual host** using a
  pinned SSH host key and an operator-approved, least-privilege key
- TLS-only S3-compatible bucket (`s3:https://HOST/BUCKET`), subject to
  encrypted storage and endpoint/provider approval
- TLS-only rest-server endpoint (`rest:https://HOST/PATH`)
- Other restic-supported remote providers: B2, Google Cloud Storage or
  Azure Blob Storage (only once organizational approval is recorded)

Local paths, unsecured HTTP, localhost, loopback addresses and
credentials embedded in HTTPS URLs are refused.

Do not silently select a personal Google Drive, the current VPS, another
directory on the same host or an unknown third-party service.

## Root-only provisioning requirements

Only an authorized infrastructure operator may perform these steps after
receiving the actual destination and key-escrow approval. **Never paste
passwords, tokens, private keys or raw evidence into Git, chat or
logs**.

1. Create an approved independent backup destination, a dedicated remote
   account/bucket with appropriate least-privilege write access, SSH
   host-key verification (for SFTP), network restrictions and immutable
   or object-lock retention where supported.
2. Create a **distinct** encryption password in the protected root file
   `/etc/icommand360/offsite-restic.password` (0600). It must differ from
   `/etc/icommand360/evidence-restic.password`. Escrow it separately
   outside this VPS in an approved secret store with an independently
   demonstrated recovery procedure. Keep both passwords out of Git.
3. Initialize a NEW destination restic repository with that password.
   Where supported, use `restic init --copy-chunker-params` from the
   local repository to preserve efficient subsequent copies. Never
   overwrite an existing repository, prune evidence under legal hold,
   or run repository initialization automatically during deployment.
4. Create root-owned, mode 0600
   `/etc/icommand360/offsite.json`, following
   `ops/offsite-config.example.json`, with the approved repository
   address, operator approval reference and independently recorded key
   escrow reference. References are a REQUIRED operator attestation,
   not automatic proof of escrow.
5. For cloud providers, if necessary, provision
   `/etc/icommand360/offsite-provider.env` (root-only 0600) with the
   provider's least-privileged credentials as supported by restic.
   For SFTP, provision an approved **dedicated private SSH identity**
   at `/etc/icommand360/offsite-ssh-key` and a trusted, out-of-band
   **pinned server public host key** at
   `/etc/icommand360/offsite-known-hosts`. Both must be root-owned,
   mode 0600. The code forces SSH
   `StrictHostKeyChecking=yes`, `BatchMode=yes`,
   `UserKnownHostsFile` and `IdentitiesOnly=yes`. It refuses SFTP
   when either protected file is absent or unsafe. Verify the host-key
   fingerprint with the offsite operator through an independent channel;
   never blindly accept `ssh-keyscan` output as trusted proof. Do NOT
   disable host-key verification or TLS.
6. Check configuration, then manually run exactly one protected
   replication and decrypted remote-repository recovery test:

```bash
/usr/local/libexec/icommand360/offsite-evidence-recovery.py status
systemctl start icommand360-evidence-backup.service
systemctl show icommand360-evidence-backup.service -p Result -p ExecMainStatus
systemctl start icommand360-offsite-evidence.service
systemctl show icommand360-offsite-evidence.service -p Result -p ExecMainStatus
journalctl -u icommand360-offsite-evidence.service --no-pager -n 35
```

The protected replicator reads the latest locally verified snapshot only,
copies it into the second repository using restic's normal encryption,
checks the destination index, downloads/restores the copied snapshot to a
temporary root-only folder, and verifies all evidence SHA-256 checksums and
the restored PostgreSQL dump. Only then does it write root-only
`verified-offsite-snapshot.json`. The proof contains **no passwords or
evidence content**. Decrypted temporary staging is deleted after the
check. An interruption, failed comparison, missing destination, missing
escrow attestation or incorrect password is a FAIL, not a success.

The offsite copy is intentionally bandwidth-limited to 2 MiB/s and does
not delete, prune or rotate legal-hold evidence.

7. **Independent-host recovery drill:** Use the read-only independent
   recovery verifier and detailed separate-host procedure in
   `docs/independent-host-recovery-drill.md`. On a DIFFERENT authorized computer,
   obtain credentials and the separately escrowed key through the
   organization's approved channels; restore the selected encrypted
   snapshot; verify the PostgreSQL table of contents, fully stream the
   database archive to `/dev/null`, and compare every attachment's
   size/SHA-256 with the encrypted manifest. On a separately approved
   isolated staging app and database, test tenant/branch isolation and
   legal-hold metadata. Document the result and
   approved operator sign-off. This step CANNOT be proven by restoring
   on the original VPS, even from remote storage.
8. Only after the above pass, enable the daily timer:

```bash
systemctl enable --now icommand360-offsite-evidence.timer
systemctl list-timers --all icommand360-offsite-evidence.timer
```

The timer is designed for **05:17 UTC daily** with up to 10 minutes'
jitter, after the daily 04:37 UTC verified local backup.
Never enable automatic offsite replication before the first supervised
real recovery drill.

## Non-destructive operator checks

```bash
/usr/local/libexec/icommand360/offsite-evidence-recovery.py status
systemctl is-enabled icommand360-offsite-evidence.timer
systemctl show icommand360-evidence-backup.service -p Result -p ExecMainStatus
systemctl show icommand360-offsite-evidence.service -p Result -p ExecMainStatus
```

Do not use this program as a method to bypass real-client evidence
acceptance restrictions. The independent
`IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS=0` gate must stay OFF until
security, disaster recovery, retention, Ghanaian/client data protection
and operator sign-off are all complete.

## Failure and safety

- Incomplete local backup: no local verified snapshot proof; remote
  replication refuses it.
- Snapshot too old (>36 hours), local snapshot changed while copying or
  insufficient free space (<4 GiB): no offsite success proof.
- Missing offsite destination or separately escrowed encryption password:
  no attempted transfer.
- Insecure URI, loopback/local endpoint, incorrect ownership/permissions:
  replication refuses configuration before any transfer.
- Remote connectivity, restic index or file checksum failure: job fails,
  keeps the previous successful local/remote backups, creates no new
  success proof and never deletes any legal-hold evidence.
- If the VPS is lost, the local root-only receipt is lost too. A complete
  recovery requires the genuinely remote repository, its separately
  escrowed secret, the written procedures and an independent system.
- Remote providers may charge for storage, API requests, transfer and
  egress. Obtain and approve prices before enabling a paid destination.

**Current release state:** offsite destination NOT CONFIGURED, offsite
timer DISABLED, no data transferred from this feature. This is
intentional rather than a false production-ready disaster recovery
claim.
