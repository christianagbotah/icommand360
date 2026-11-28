# GitHub-first iCommand360 runtime and VPS consolidation

## Ownership and immutable source

Only `christianagbotah/icommand360` (private) builds this application.
Commit and merge source in GitHub. Main/PR checks verify source; runtime packaging is reserved for reviewed tags or explicit dispatch. A Git tag
`icommand360-vMAJOR.MINOR.PATCH` triggers the full suite and publishes a
checksum-verifiable server-only archive and `SHA256SUMS` in GitHub Releases.

The package includes Next.js **standalone** server, its traced production Node
dependencies and static assets; the Django application, migrations and
compiled admin/DRF staticfiles. It excludes Git histories, Next build caches,
developer tools, source test suites, user media, uploaded private evidence,
PostgreSQL data, environment files and keys.

Release notes, immutable tagged SHA, checksums and compiled artifacts live in
GitHub, never in extra development trees on the VPS. Do not run `next build`,
`pnpm install` or build/test Django in the live application directory.

## Canonical VPS paths

- Single canonical app root: `/home/lightworld/webapps/cedar-command360`.
- GitHub-hosted runtimes: `runtime/releases/<full-Git-SHA>/` under that root.
- Stable runtime link: `runtime/current`. Verified local fallback:
  `runtime/rollback`.
- Frontend systemd service uses the standalone server in
  `runtime/current/frontend/server.js` on 127.0.0.1:3158 after cutover.
- Django currently uses the original stable `backend/` working directory,
  env file and one Python venv shared by the incident-response timers and
  encrypted backup jobs. **Do not delete or replace the backend venv, env,
  private-evidence directory or backend sources until a separate validated
  API/scheduled-jobs cutover.** The GitHub runtime archive already includes the
  Django serving source for that future step.
- PostgreSQL remains on its existing private path, not inside release
  archives. Protected local encrypted evidence backups remain outside releases.

## Approved release/deploy steps

1. Check the shared VPS policy and root usage:
   `/usr/local/sbin/lightworld-vps-capacity-check inspect`.
   If root usage is >=90%, **no local full builds**. A release download
   must pass `lightworld-vps-capacity-check artifact <compressed-MiB>`.
2. Verify all GitHub workflow jobs passed and private GitHub release exists.
3. Run `sudo ops/deploy-github-runtime.sh rehearse icommand360-vX.Y.Z`.
   This locks global + project deployment, downloads from **private GitHub**,
   checks SHA256, checks the annotated/lightweight tag commit identity,
   verifies archive paths/manifest and restores a temporary Next server on
   loopback port 3159. It never modifies the live service.
4. For a vetted release use
   `sudo ops/deploy-github-runtime.sh activate icommand360-vX.Y.Z`.
   This repeats independent artifact/download verification, changes one stable
   symlink and switches only the iCommand360 web unit via a reviewed drop-in.
   On failure, it restores the previous service/link. Check web HTTP 200,
   Django health, login/session, scanners, scheduled incident jobs and backups.
5. Retain active and verified rollback. The weekly bounded retention helper
   removes at most **one** unreferenced >30-day release, after confirming
   the GitHub release still exists. Never delete root `backend/.env`,
   `.venv`, media, databases, local restic archives or other projects.
6. Follow up with a separate audited API + timer cutover to the artifact backend
   before deleting the final VPS Git checkout and source tooling.

## Security constraints and known release gates

- Never put real customer/evidence data, PostgreSQL dumps, credentials,
  root-held backups, AES keys or signing keys in CI.
- Only iCommand360 systemd services, paths and locks may be changed.
- The one GitHub artifact is NOT an encrypted evidence or PostgreSQL backup.
  Existing local backups still lack independent offsite recovery and key escrow.
- `backend/requirements.txt` uses major/minor-compatible version ranges; the
  existing on-server Python venv remains active in the initial frontend
  cutover. Fully immutable Python dependency locking/venv migration is a
  separate gate, not a claim made by the frontend release.
- Disk must remain below the shared policy hold for discretionary local builds.

## One-time legacy generated-cache removal gate

Once **two distinct** GitHub release SHAs have both been restored and
health-tested, and the standalone web service is active, run
`ops/clean-legacy-frontend.sh --dry-run`. With positive authorization for
scoped cleanup, use `--apply`. This deletes only the two known generated
directories: the old `frontend/node_modules` and `frontend/.next`.
It refuses while the old Next server is still executing, any source changes
are dirty, either release is absent, either GitHub release is inaccessible,
or a shared/project deployment lock is held. It does not touch Django,
database files, private evidence, encryption backups or another app.

The durable weekly timer is `icommand360-release-prune.timer`, and its
script removes no more than one GitHub-recoverable old (>30 day) runtime,
never the active and rollback versions. The timer is safe to enable before
the first GitHub release; it will do nothing until two verified links exist.

## First-release rehearsal safety finding

The first GitHub release (`icommand360-v0.1.0`) passed its checksum
but failed an independent VPS smoke because the packager dereferenced
pnpm's Next.js symlink, making the internal `styled-jsx` package
unresolvable. That release was explicitly marked as **quarantined
prerelease** and never activated. The tagged `v0.1.1` workflow was
cancelled before publication. The packager now preserves and validates
relative pnpm runtime links, and GitHub itself runs an **extracted
standalone HTTP smoke test before publishing any release asset**.

## Django runtime and scheduled-job migration (GitHub-built Python 3.11)

The locked deployment dependencies in `backend/runtime-requirements.lock` are
exactly versioned from the known-good production Python 3.11 interpreter.
GitHub Actions installs those dependencies into an isolated `python-deps/`
directory, includes it in the SHA-256-verified release package, imports the
critical modules from that extracted runtime, and runs Django system/schema
checks in GitHub. No dependency installation occurs on the shared VPS.

Use `ops/activate-backend-runtime.sh rehearse icommand360-vX.Y.Z` to
verify the previously downloaded, GitHub-verified **active** release. This
runs only read-only database connectivity and schema checks and confirms that
private evidence still points to the canonical original vault. It refuses
disposition or production data changes. It requires the shared and project
deployment locks and checks the exact pinned dependency list.

Use `ops/activate-backend-runtime.sh api icommand360-vX.Y.Z` to activate
the Django API in the existing `cedar-command360-api.service`. The new
systemd drop-in keeps the original root-owned `backend/.env`, binds
127.0.0.1:8184, uses only GitHub-packaged Python packages and Django source,
and **explicitly preserves the original private evidence vault**. On failed
restart, health, authorization or demo-catalog smoke, it restores the previous
unit configuration and restarts the legacy API.

After the API and verification pass, use
`ops/activate-backend-runtime.sh jobs icommand360-vX.Y.Z` to migrate the
three checked one-shot jobs (control-room SLA, patrol exceptions, scanner
health) with individually reviewed systemd drop-ins. Backups, PostgreSQL and
malware scanner remain on their original service paths.

**Do not delete** the legacy backend, root-mounted private-evidence directory,
its Python virtualenv, `.env`, Django staticfiles, or source until the backup
scripts have separately been adapted to consume GitHub runtime binaries and
their new independent restore drills have passed. The encrypted backup
script currently runs a read-only source inventory from the old Django path;
preserving that is an explicit safety gate, not a completed backend
decommission. Rollbacks must also preserve the pinned dependency archive.

## Coordinated future frontend + GitHub-backed Django switches

Once the API is activated with `runtime/current/backend` as its working
directory, `ops/deploy-github-runtime.sh` automatically treats the GitHub
release as a **combined web + API release**. Before changing the current
symlink it checks the exact candidate Python dependencies, `manage.py
check`, that no DB migration is pending, a read-only production DB query,
and that private evidence remains on its original immutable custody path.
The release is then smoke-tested on an isolated Next port.

For an authorized activation, the web and Django systemd units are restarted
as a coordinated pair. Both must pass HTTP/permission checks; if either
fails, the previous symlink and unit configuration are restored and both
services restarted against the previous release. Schema migrations are never
applied implicitly. A change requiring a migration or incompatible API
remains a manual gated release, not an automatic application switch.

## Encrypted backup inventory on the GitHub-built Django runtime

The root-owned evidence-backup wrapper now pins the exact `runtime/current`
GitHub release SHA once at backup start and runs all three evidence inventory
checks with its packaged Python 3.11 dependencies. This prevents a concurrent
release pointer change from mixing two Django model versions in the same
encrypted snapshot. The original `backend/.env` and
`backend/private-evidence` are explicitly preserved outside releases.

The PostgreSQL dump, root-owned Restic repository, original encryption key,
post-snapshot inventory comparison, snapshot decrypt-and-restore, and protected
receipt remain unchanged. The backup `verify` mode intentionally works even
if GitHub's runtime is temporarily unavailable. Production still lacks
independent offsite recovery and external key escrow: these remain separate
release blockers.

The old Django virtual environment can only be retired after a freshly
installed root-owned wrapper passes an actual encrypted backup, decrypt/restore
and checksum validation, all scheduled services are verified to run from the
GitHub runtime, an independently usable Python-backed rollback is retained,
and no other iCommand360 consumer references the old virtualenv.

## Last legacy Python virtualenv retirement

After the root-owned encrypted backup wrapper has successfully created and
independently decrypted/restored a GitHub-based custody snapshot, use
`ops/retire-legacy-python-venv.sh --dry-run` to audit the exact, formerly
required `backend/.venv`. The helper demands a clean Git tree, root + project
deploy locks, two complete GitHub-backed Python releases (active and rollback),
confirmed remote release assets, checked systemd commands showing no old
venv use, the reviewed backup wrapper and healthy production services.

`--apply` renames that one former environment to a temporary quarantine.
With the old venv unavailable, it triggers a new encrypted backup, independently
validates successful restore and checks web/API/authorization. If any check
fails, it restores the original venv path. Only after all checks pass does it
delete the verified redundant environment. It does **not** delete
`backend/.env`, source, static files, private evidence, PostgreSQL, root
backup keys, encrypted local backups, or any other application's files.

## One-time retirement of superseded frontend-only releases

When the stable `runtime/current` and `runtime/rollback` both point to
**complete, released and healthy web+Python runtimes**, older frontend-only
packages are no longer eligible local rollbacks for the Django service.
Use `ops/prune-runtime-releases.sh --dry-run-superseded` to review one
candidate at a time, then `--apply-superseded` to remove only that one
candidate. The helper preserves both pinned releases, checks GitHub assets
and SHA receipts, refuses unrecognized/private files or live process
references, holds the project+shared deployment locks, and tests website
and API before and after cleanup. Never target another app or project.

The installed weekly timer remains on ordinary `--apply`, which retains its
**age >29 days** gate and removes no more than one eligible GitHub-recoverable
release per run. Only the explicit operator `--apply-superseded` mode can
retire an obsolete frontend-only bundle earlier.

## Integrated candidate migration rehearsal (0032 to 0050)

PR #19 contains multiple additive migrations. The old single-leaf production helpers intentionally reject an integrated tag with later migrations; do not bypass their guards or claim this chain has already been deployed. The new CI-only `rehearse_runtime_upgrade` command runs against the empty disposable PostgreSQL service on 127.0.0.1:55432, verifies all exact migration Git blob pins, creates a synthetic baseline 0032 handover, verifies the ordered full forward suffix, applies it, and checks old-model read/INSERT/UPDATE compatibility. The command refuses any existing tables and any non-CI database. It does not perform a backward schema migration. Before production, require real successful CI, separately approved independent recovery, a staged checksum-verified candidate, an operator-reviewed integrated migration execution helper with the existing locks/backup gates, and production-like rehearsal. The live helper remains unchanged; never use this CI command on the VPS.

### Candidate archive integrity hardening

Install `ops/verify-runtime-archive.py` beside the reviewed deployment script. A new runtime must match a single canonical checksum receipt and the GitHub asset SHA-256 digest, declare the exact source and full Python/web runtime, contain only explicit real-directory parents, and have bounded members/expanded size and confined, resolvable links. Extraction happens in an incoming directory before atomic placement. An existing release is compared byte-for-byte and by link identity to the verified archive; a marker alone is insufficient. Unexpected extra files, changed bytes or runtime-generated caches cause refusal rather than deletion or silent replacement. Active and rollback directories are never repaired in place. These are candidate controls, not proof of a successful live deployment.

### Integrated additive plan preflight (0032 to 0050)

The single-leaf migration script cannot apply an integrated release. After ALL exact-tag CI checks pass and a verified runtime is published, a reviewed root operator can run `deploy-github-runtime.sh prepare TAG` then `deploy-github-runtime.sh plan-chain TAG`. The latter independently re-downloads and validates the exact archive and staged tree; refuses current/rollback; runs the candidate's pinned plan check in a PostgreSQL repeatable-read READ ONLY transaction with short lock/statement timeouts and rolls it back. It prints only forward migration names and counts, no customer data. It rejects unknown applied history, missing baseline, inconsistent dependencies and unexpected schema operations. This is a plan, not authorization to apply it. The production multi-step executor remains a separate review gate; do not use ad hoc manage.py migrate or bypass independent recovery. No schema or service is switched by plan-chain.

### Coordinated runtime activation and compensation

Install `ops/activate-runtime.py` beside the reviewed deployment wrapper and archive verifier. It replaces the legacy unit-file rewire path: both API and web must already use `runtime/current`, as the present services do. The wrapper keeps both deployment locks, validates the archive, checks Django migration compatibility and privacy flags, and smokes the candidate before invoking the activation helper. The helper requires existing valid current/rollback symlinks, checks baseline health, atomically switches current, restarts both services, checks local and public endpoints and anonymous API denial, then advances rollback. Any ordinary error or catchable interruption restores both original pointers and restarts/checks the prior release. Failed restoration is explicitly reported as unverified and needs operator intervention. No unit-file edits, implicit migration, or reverse migration. SIGKILL, machine power loss and filesystem failure still require independent operator recovery. Synthetic fault injection is not a witnessed live failover drill.

The activation helper also verifies the inherited project/shared lock file descriptors against their actual file identities and nonblocking exclusive locks. If restoring the rollback pointer fails, it still attempts to restart and check the former current release if that pointer is confirmed, but reports incomplete recovery rather than success.
