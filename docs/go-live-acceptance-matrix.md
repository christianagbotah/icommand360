# Go-live acceptance matrix (E12)
Release status: NOT APPROVED. Source commits and isolated unit tests alone do not meet any production gate.
For each candidate record exact commit/tag, UTC time, environment, test run URL, result, reviewer and evidence location. Never store secrets, real employee/incident data, client footage or credentials in GitHub.

| Gate | Required evidence | Current candidate |
| --- | --- | --- |
| Build | Exact PR commit, successful backend/frontend/ops checks | Passed for exact v0.5.1 tag; all eight release jobs succeeded |
| PostgreSQL | Disposable PostgreSQL integration, concurrency and schema verification | 676 tests and 19-step additive migration rehearsal passed for v0.5.1; production migration not applied |
| Browser | Chromium officer/supervisor/HQ, mobile keyboard, scope switch, retry and offline recovery | Expanded synthetic Chromium suite passed for v0.5.1; further native and customer acceptance required |
| Security | Dependency audits, authorization negatives, privacy-safe logs and secret review | Pending |
| Finance | Independent approval, stale balances, balanced journal, reversal and reconciliation review | Pending; customer credit proposal only |
| Demo isolation | Public demo toggle, synthetic-only tenant, no production grants, negative cross-company/branch tests | Pending candidate execution |
| Location/device proof | Approved opt-in policy, device pairing, replay and independent verification | Default off; signer and local JSON/QR-image/NFC transport source added; independent hardware/policy and browser acceptance pending |
| Client sharing | Approved contract/site consent, retention and scoped client authorization | Not enabled |
| Recovery | Encrypted offsite storage, independent key custody, independent restore drill | Blocked: offsite configuration, independent recovery report and release approval absent on VPS (2026-11-30) |
| Release migration | Exact pinned additive migration sequence, independently verified backup, rehearsal and backward-compatible rollback | Forward-only atomic executor and protected approval gate committed; isolated digest/approval tests passed; actual PostgreSQL rehearsal and production approval pending |
| Commercial admission | Approved terms, isolated and concurrent tenant provisioning tests; no interruption of existing duties | Default off; pure admission tests passed, integration/other entrypoints and policy review pending |
| Deployment | Verified immutable GitHub release checksum, authorized runtime-only activation | Blocked until upstream gates pass |
| Live acceptance | Health/API auth checks, scoped synthetic smoke, rollback confirmation, customer sign-off | Not executed for candidate |

## Release rules
Do not merge a draft or create a production tag to bypass checks. No build or development dependency installation on shared VPS. Keep active and rollback releases intact; do not remove any recovery copy without documented restore evidence. Run migrations in their tested dependency order, review schema compatibility and stop on unexpected changes. No automatic external notifications, payment disbursement, footage upload or physical-presence certification.

### 2026-11-30 candidate checkpoint

PR #19 source at `3a316bf7d4c40f0e83334a42c561a6bebf840b87` (before this documentation checkpoint). Isolated helper tests: 14 passed this session; not a production acceptance result. GitHub [verification run 46333439673](https://github.com/christianagbotah/icommand360/actions/runs/46333439673) and [browser run 46333439671](https://github.com/christianagbotah/icommand360/actions/runs/46333439671) could not start because of budget. Live v0.4.2 returned HTTP 200 and was left unchanged. Independent evidence and approvals remain mandatory. See `docs/integrated-release-procedure.md`.

### Receivables extension — 2026-11-30

D03/D04 candidate includes calendar-day proration, default-disabled monthly internal review scheduler, reviewed invoice accrual and manual evidence-linked receipt/reversal postings. Additive migration 0051 is pinned. Isolated arithmetic tests passed; complete synthetic integration test is committed but has not run. Require actual PostgreSQL migrations and concurrency, browser acceptance, accounting/statutory review, reconciliation of legacy opening balances, and a verified reversal-aware rollback baseline before enabling either feature. No live invoice or payment was created. Standard GitHub-hosted CI remains budget-blocked for this private repository.

### Current verified checkpoint — 2026-11-30 (supersedes earlier budget-blocked entries)

The repository is public by owner authorization. Consolidated PR #19 passed hosted backend/frontend/ops/security and expanded browser tests; exact v0.5.0 release run [46431118962](https://github.com/christianagbotah/icommand360/actions/runs/46431118962) passed all eight jobs, and the runtime was staged and checksum/tree verified. Read-only live preflight confirmed the nineteen pending migrations 0033–0051; no production write or service switch. PR #21 passed 660 PostgreSQL tests and 97 ops tests, and corrected isolated runtime smoke was exercised on the VPS. PR #22 passed backend and browser checks and merged. Earlier stacked PRs #5–18 were closed as superseded only after verifying their exact heads are ancestors of main; branches retained. External recovery, customer privacy and hardware approvals, statutory/finance review, and actual authorized activation remain open. Development evidence is not production acceptance. The live v0.4.2 baseline is unchanged.

### 2026-12-01 release checkpoint

Exact v0.5.1 commit 7c6a7bf206c9b7b4570240fcc72beeb6a991e5aa passed [all eight tagged release jobs](https://github.com/christianagbotah/icommand360/actions/runs/46535585983), including 676 backend, 97 ops, 3 signer tests, expanded Chromium, dependency audits, runtime packaging and publication. No production activation; independent recovery/approval gates remain closed. D06 exit readiness is a new candidate, not an employment authorization.
