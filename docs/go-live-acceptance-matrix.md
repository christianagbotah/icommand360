# Go-live acceptance matrix (E12)
Release status: NOT APPROVED. Source commits and isolated unit tests alone do not meet any production gate.
For each candidate record exact commit/tag, UTC time, environment, test run URL, result, reviewer and evidence location. Never store secrets, real employee/incident data, client footage or credentials in GitHub.

| Gate | Required evidence | Current candidate |
| --- | --- | --- |
| Build | Exact PR commit, successful backend/frontend/ops checks | Blocked: Actions budget prevents jobs starting |
| PostgreSQL | Disposable PostgreSQL integration, concurrency and schema verification | Pending |
| Browser | Chromium officer/supervisor/HQ, mobile keyboard, scope switch, retry and offline recovery | Pending |
| Security | Dependency audits, authorization negatives, privacy-safe logs and secret review | Pending |
| Finance | Independent approval, stale balances, balanced journal, reversal and reconciliation review | Pending; customer credit proposal only |
| Demo isolation | Public demo toggle, synthetic-only tenant, no production grants, negative cross-company/branch tests | Pending candidate execution |
| Location/device proof | Approved opt-in policy, device pairing, replay and independent verification | Not enabled; policy/implementation pending |
| Client sharing | Approved contract/site consent, retention and scoped client authorization | Not enabled |
| Recovery | Encrypted offsite storage, independent key custody, independent restore drill | Blocked by approval and external recovery infrastructure |
| Release migration | Exact pinned additive migration sequence, independently verified backup, rehearsal and backward-compatible rollback | Pending |
| Deployment | Verified immutable GitHub release checksum, authorized runtime-only activation | Blocked until upstream gates pass |
| Live acceptance | Health/API auth checks, scoped synthetic smoke, rollback confirmation, customer sign-off | Not executed for candidate |

## Release rules
Do not merge a draft or create a production tag to bypass checks. No build or development dependency installation on shared VPS. Keep active and rollback releases intact; do not remove any recovery copy without documented restore evidence. Run migrations in their tested dependency order, review schema compatibility and stop on unexpected changes. No automatic external notifications, payment disbursement, footage upload or physical-presence certification.
