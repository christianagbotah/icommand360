# Security officer attendance corrections — independent review

**Scope:** A guard with an active company/branch grant and linked employee account
may request a correction to their own scheduled duty. A manager with an active
Head Office or branch supervisor/operations/HR/admin/executive grant can review
requests in their permitted scope. No client, site-only, regional-only or
unrelated branch access inherits this permission.

## Workflow

1. The guard opens **My shifts → My attendance correction requests** and
   selects one of their assignments. They supply an explicit attendance
   state, claimed check-in/out timestamps (or no timestamps for absent),
   and a documented reason of 10–700 characters.
2. The original shift attendance and self-service audit event remain untouched.
   Exactly one pending request per assignment is allowed. Requests are
   accepted during the duty period or up to 14 days after its scheduled end.
3. A separate authorized supervisor opens **Attendance corrections** under
   People and inspects the original state, proposed state, and officer reason.
   They enter an independent 10–700-character review note and approve/reject.
4. Approval changes the recorded attendance and timestamp fields in one
   transaction; the stored baseline and AuditEvent record retain original and
   proposed values. Rejection leaves attendance untouched. A stale review
   refuses to overwrite another intervening change to the assignment.
5. Neither decision runs payroll, disburses money, certifies physical
   attendance, or changes incident evidence custody. Payroll adjustments
   require an independent reconciliation process.

### Queue visibility and stale duty records

The branch supervisor queue returns **25 requests per page** in the browser,
with navigation across the complete authorized history. The API supports
`limit=1..100` and `offset=0..10000`; its `summary` groups pending, approved,
rejected and all records over the **same authorized company/branch filter**,
not just the current page. The UI offers four status filters with full-scope
counts, and the API tells the browser if a further page exists.

A pending request with `stale_source=true` means a subsequent duty action
or update changed the recorded attendance after the request was submitted.
**Approval remains blocked**: the newer duty record cannot be overwritten.
A distinct authorized supervisor can instead **reject** the stale request
with an explicit note, retaining the newer attendance, recording its observed
state and the stale flag in the immutable audit event, and allowing the
officer to submit a replacement request within the normal duty window.
Supervisors cannot approve or reject their own corrections; `can_review`
indicates whether a specific user may independently decide a pending case.
This workflow does not change payroll, physical-presence proof or any
third-party access. Pagination counts and stale indicators are scoped to
the current requester's authorized records, including after revocations.

**Important:** A manually approved attendance change is *not* authenticated
GPS, biometric verification, geofenced proof-of-presence, CCTV confirmation or
a signed eyewitness verification. The request is an operational attestation;
supervisors must independently review reliable duty evidence.

## Endpoints

- `GET /api/v1/attendance/corrections/?organisation=&branch=&status=pending|all|approved|rejected`
- `POST /api/v1/attendance/corrections/` with `assignment_id`, `attendance`,
  `check_in`, `check_out` and `reason`. Timestamp strings must include an
  explicit ISO 8601 timezone, or be null when absent.
- `POST /api/v1/attendance/corrections/<id>/decision/` with
  `action: approve|reject` and `note`.

All endpoints use the existing authenticated Django/CSRF protection,
branch-scoped permissions and audit-event logging. Query responses are
bounded to 100 records; they include attendance metadata, never passwords
or private client-evidence files.

## Controlled production release

This is **additive migration 0031**. Do not activate a new runtime by simply
moving the `runtime/current` symlink: the GitHub deployment script rejects
unapplied migrations. Verify GitHub Django tests, TypeScript typecheck and
standalone smoke tests, then use a protected encrypted backup before an
authorized, short maintenance window. Apply the additive migration from
the GitHub-packaged Python runtime before switching to that exact release.
Keep `v0.2.1` and `v0.2.0` until the updated version and the rollback path
have separately passed health checks. Never run migration in the frontend
build, and never use arbitrary `pip install` or `next build` on the shared VPS.

### Migration helper sequence (GitHub-first)

When the tagged GitHub release is green and published, the authorized
operator runs:

1. `ops/deploy-github-runtime.sh prepare icommand360-v0.3.N` — download,
   SHA-256 check, validate exact Git tag and startup smoke, extract the
   complete new runtime, and **stop without changing production**.
   A stage-only marker is not an activation receipt.
2. `ops/apply-attendance-migration.sh --check icommand360-v0.3.N` —
   read-only verification that 0030 is already applied, and that the only
   remaining migration for operations is the additive 0031 table and
   conditional uniqueness constraint.
3. `ops/apply-attendance-migration.sh --apply icommand360-v0.3.N` —
   full protected encrypted backup and restore first, followed by only
   migration 0031 from the exact GitHub-built Python runtime. No web,
   background job or payroll service is restarted by this step.
4. `ops/deploy-github-runtime.sh rehearse icommand360-v0.3.N` —
   production DB compatibility, evidence vault path and extracted Next.js
   smoke; **no switch**.
5. `ops/deploy-github-runtime.sh activate icommand360-v0.3.N` — atomic
   web+API switch with health/auth checks and rollback to the previous
   runtime if either service fails. Preserve the old two full-runtime
   versions until a new rollback is independently verified.

The new 0031 table may remain if application rollback is required. Do not
automatically drop the table, alter prior attendance, or run any reverse
schema migration during rollback. Production data and privacy custody
rules remain independent of this code release.

## Read-only supervisor shift timestamp watchlist

People / Attendance corrections now includes a management-scoped, read-only
shift exception watchlist ahead of the independent correction-review queue.

- GET /api/v1/attendance/coverage/?window=7d|30d&status=all|unconfirmed_check_in|overdue_check_out&limit=25&offset=0
- unconfirmed_check_in: an ended scheduled duty has no recorded check-in.
  This is NOT proof of absence and must never automatically change payroll.
- overdue_check_out: an ended duty has a check-in but still no check-out
  more than 12 hours after scheduled end. It is a missing timestamp,
  not evidence of misconduct.
- Response includes scoped exact totals, server timestamp, bounded pages,
  duty/site/branch/officer metadata and a pending independently reviewed
  correction indicator. There is no mutation API.
- Managers require current company-wide or branch-wide executive, admin,
  operations, HR or supervisor grants. Regional, site-only, client-only,
  other-tenant, guard-only and revoked access do not inherit visibility.
- No scheduled alerts, SMS, supervisor decisions, attendance changes, payroll
  adjustments, geofencing or GPS verification are implied. A supervisor must
  independently corroborate original duty and site evidence.

## Read-only branch and security post duty coverage report

The Attendance corrections page now starts with a read-only operational
coverage report. GET /api/v1/attendance/report/?window=7d|30d&organisation=&branch=&site=&site_limit=25&site_offset=0
returns an exhaustive, mutually exclusive classification of shift
assignments whose scheduled start is within the selected trailing period
and not in the future. Each assignment counts exactly once:

- completed: both check-in and check-out are recorded for a present/late duty.
- checked_in: a check-in exists and checkout is not yet overdue.
- awaiting_check_in: the duty is scheduled and the scheduled end has not
  passed; this does not certify staff absence.
- ended_unconfirmed: scheduled duty ended without a check-in record.
- overdue_check_out: recorded check-in has no checkout more than twelve
  hours beyond the scheduled end.
- recorded_absent: the recorded status is absent without timestamps,
  not independently verified physical absence.
- requires_review: inconsistent combinations of stored attendance and
  timestamps that must not be silently interpreted as genuine attendance.

needs_followup sums only ended unconfirmed, overdue checkout and
inconsistent cases; its count is not a disciplinary or payroll conclusion.
Reports include exact management-scoped totals, a bounded branch comparison
(first 50 with explicit truncation flag), and a paginated site comparison
(default 25, maximum 50, offset <= 10000). No raw client evidence files,
CCTV, GPS traces, passwords, employee contact details or private source
records are returned. Access requires a current company/branch management
grant. All queries use the same scope as the existing attendance watchlist,
and no database or source attendance records are modified.

Production disclaimer: recorded timestamps are self-attested unless
independently verified. Do not claim this is a verified on-post staffing
ratio or use its counts alone to calculate wages, misconduct or SLA penalties.
