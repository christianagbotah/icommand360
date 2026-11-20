# iCommand360 — Controlled branch mobility and manager onboarding

**Implemented:** 2026-11-20.
**Operational stage:** private staging, not a certified production workflow.

## Staff transfer approval

The transfer screen is available to HQ executive/admin, HR or operations managers and to appropriately scoped branch managers. Eligible users can search for an employee, choose another active branch belonging to the same company, provide a reason and submit a **pending** request. A request does **not** change employee ownership.

A different authorized **head-office** executive/admin, HR or operations manager must approve the request. The requester cannot self-approve. Headquarters may reject with a mandatory explanation; a requester or HQ can cancel a pending request.

### Clearance controls at approval

An employee may only be moved when:

- Their recorded status and destination branch are active.
- The employee remains at the original branch named in the request.
- The employee has no active or scheduled field deployments.
- The employee has no active or scheduled supervisory deployments.
- The employee is not assigned to an ongoing/future shift.
- The employee is not the supervisor of an ongoing/future shift or active direct reports.
- The employee is not still designated manager of any branch.
- Regional **and organisation-wide head-office** access grants have been reviewed and removed separately.

All checks, staff re-assignment, previous branch grant revocation, new guard/supervisor self-service grant creation, state transition and audit writes execute within one database transaction.

**Historical financial, shift and incident records remain attached to the original branch.** Their original branch ownership is not rewritten. Existing elevated staff admin/HR/finance/operations roles are **not** copied to a destination branch.

Direct PATCH of an employee's `branch` via the generic employee API is explicitly rejected. Changes to region/supervisor after transfer follow normal branch validation. The platform admin's Django admin is a privileged maintenance interface; HR/branch managers cannot access it directly.

### API

- `GET /api/v1/staff-transfers/?organisation=<id>&branch=<id>` — permission-filtered transfer register, up to 100 recent records.
- `POST /api/v1/staff-transfers/` — submit employee, to_branch and a substantive reason.
- `POST /api/v1/staff-transfers/<id>/decision/` — HQ approve/reject, requester cancel.
- `GET /api/v1/staff-transfer-destinations/?organisation=<id>` — active branch names and codes only.
- `GET /api/v1/employees/?search=<name-or-staff-number>&branch=<id>` — authorized workforce search.

### Open requirements

- Effective future-dated transfers and HR-driven batch transfers.
- Clearance review UI and transfer approval signatures.
- Explicit temporary duty / secondment (distinct from permanent transfer).
- Staff equipment handover, payroll cutoff handling and disciplinary case controls.
- Branch-to-branch staff transfers with active-duty continuity and approved replacement personnel.
- Historical relationship policy: records that attribute an incident to a staff member must remain historical and must not be improperly reassigned.

## Branch-manager email onboarding

Head office can issue a **new-account** invitation to a selected branch for a chosen role: branch administrator, operations, HR or finance. The recipient receives a unique 48-hour link and chooses their own username and password. Passwords never appear in an email or management response.

- The database stores only a SHA-256 digest of the high-entropy one-time invitation token.
- Acceptance locks the invitation row, checks expiration, revocation and active branch status, validates password strength and username uniqueness, creates a non-staff/non-superuser account and exactly one scoped branch role.
- An invitation cannot be reused after acceptance or accepted after revocation or expiry.
- HQ administrators can list and revoke invitations; branch managers cannot invite other managers.
- Invitations targeting an already-registered email are deliberately rejected. A separate HQ-controlled existing-account role assignment workflow is needed.
- Sending is limited to five successful new invitations per HQ sender per hour; the acceptance endpoint is throttled to 30 attempts/hour per anonymous source (a stronger shared-store control is required before public launch).
- The invite token is carried in the URL fragment (not sent in the HTTP request or web server access logs), and the landing page strips it from browser history and returns `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and `X-Robots-Tag: noindex, nofollow`.

**Production gate:** Invitation sending and acceptance are disabled by default. Both a verified HTTPS `IC_PORTAL_ORIGIN` and a configured outbound SMTP sender are mandatory. Do not configure public registration on a private HTTP staging server.

Required backend environment values when approved:

```
IC_BRANCH_INVITES_ENABLED=1
IC_PORTAL_ORIGIN=https://verified-secure-domain.example
IC_SMTP_HOST=smtp.mailprovider.example
IC_SMTP_PORT=587
IC_SMTP_USERNAME=...
IC_SMTP_PASSWORD=...
IC_SMTP_TLS=1
IC_FROM_EMAIL=no-reply@verified-domain.example
```

Do not commit real credentials or production email content to Git. For full production readiness, add verified domain mapping, MFA, robust login-rate limiting, email delivery monitoring and comprehensive incident response procedures. Until configured, invitation send attempts return a clear validation error and create **no** invitation.

## Test coverage

Workflow tests cover source-branch vs HQ permissions, self-approval denial, deployment/shift/direct report clearance, historical payroll retention, guard self-service continuity, loss of old management grants, cross-company access denial, cancellation/rejection, invitation deliverability in a test mail backend, 48-hour one-time token acceptance, revocation and disabled SMTP safety.
