# GitHub-first iCommand360 runtime and VPS consolidation

## Ownership and immutable source

Only `christianagbotah/icommand360` (private) builds this application.
Commit and merge source in GitHub. A **main** commit runs runtime packaging on
GitHub Actions and retains the exact-SHA bundle for 30 days. A Git tag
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
