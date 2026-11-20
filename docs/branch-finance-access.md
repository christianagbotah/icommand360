# iCommand360 — Branch budgets, expense controls and existing-user access

**Milestone:** 20 November 2026
**Deployment classification:** private test staging, **not** production banking or statutory accounting.

## Independent branch budgets with HQ control

Each company has one consolidated head-office view and independent operating branches. Head-office finance, executives and administrators define a separate monthly spending ceiling for each branch and category:

- Field operations
- Transport and fuel
- Uniforms and protective gear
- Equipment
- Training and certifications
- Office expenses
- Maintenance
- Other approved expenses

Budgets use month dates in the form `YYYY-MM-01`. Duplicate allocations for the same company, branch, category and month are rejected. Each budget has an activation/freeze switch and audit-recorded ceiling adjustments. A budget cannot be reduced below existing **approved or externally settled** expense commitments.

Currency is stored as precise two-decimal `Decimal` in PostgreSQL; the portal renders financial values as **₵** with thousands separators and two decimals. Pending requests are displayed separately from committed amounts; they are **not** counted as approved spending.

### Expense workflow

1. A branch officer/operations manager/finance manager submits a pending expense against an active, same-branch budget with amount, supplier, purpose and optional document reference.
2. The request remains **pending**. It does not reserve or spend money.
3. Head-office finance/executive/admin approves or rejects. The requester **cannot approve their own request**.
4. On approval, the budget record is locked; prior approved/settled commitments are recalculated; spending beyond the budget ceiling is denied. This prevents two concurrent approvals from overspending the same category limit.
5. The requester or authorized head office can cancel only while the request is pending. Rejection requires a reason.
6. A different authorized head-office officer can record that a payment was settled **externally**, with a unique company-level proof/reference. An approval officer cannot also record the external disbursement confirmation.

**Not implemented:** banking/Hubtel money disbursement, automatic payments, cash ledger postings, vendor tax invoices, VAT/WHT determination, accrual accounting, period locking, receipt attachment verification, GL reconciliation or bank statement matching. A settled status means the authorized operator **recorded** a supplied external reference; the system does not independently verify bank settlement. Do not confuse this operational expense approval register with a complete accounting system.

All status transitions, commitments, budget changes and key details are logged as tenant-bound `AuditEvent` entries. Deletion is not offered; records retain their branch attribution for HQ reporting.

### Financial permissions

| Operation | Branch admin / operations | HQ finance / admin / executive |
|---|---|---|
| View own branch budget/expenses | Yes | All branches |
| Submit expense request | Yes | Yes |
| Create/change monthly budget | No | Yes |
| Approve/reject request | No | Yes, not own request |
| Cancel own pending request | Yes | Yes |
| Record external settlement | No | Yes, if different from approving officer |
| View other company's financial records | Never | Never, except restricted platform superuser |

HQ selection of a branch filters the front-end; backend scopes operate independently and must always be authoritative.

### API

`GET, POST /api/v1/branch-budgets/`
`PATCH /api/v1/branch-budgets/<id>/`
`GET, POST /api/v1/branch-expenses/`
`POST /api/v1/branch-expenses/<id>/decision/`

The finance screen displays consolidated commitments/remaining limits, branch/category cards, budget allocation, expense submission and decision/settlement modals.

## Existing employee / manager access governance

The old invitation flow is for **new** login accounts. A separate head-office **Manage branch access** screen now supports accounts **already associated with the company**:

- Corporate executive/admin views up to 200 current active, non-platform users associated with this legal company through an existing grant or a linked employee record.
- The user directory is tenant-local; there is **no global username/email enumeration** endpoint.
- HQ may issue a branch-scoped `admin`, `operations`, `hr`, `finance`, `supervisor` or `guard` role to an eligible existing user, or revoke existing **branch-wide** grants.
- Changes to the logged-in administrator's own access are blocked; changing company-wide or site-level roles is not allowed via this endpoint.
- Employees linked to the HR register can only receive grants for their assigned branch. Moving them requires the documented HQ-approved staff-transfer process.
- Users with another company's access grants cannot be silently assigned to a second company in this existing-user workflow. A distinct multi-company identity/account linking policy must be designed.
- The entire action is auditable, and neither invitation passwords nor other users' login passwords are exposed.

### API

`GET /api/v1/branch-users/?organisation=<id>`
`POST /api/v1/branch-user-access/`
`DELETE /api/v1/branch-user-access/<id>/`

**Further production gates:** MFA for HQ finance, SSO/identity lifecycle, HR exit automation, four-eyes grants of elevated finance/admin privileges, absolute role separation and full compensating accounting entries. The current account directory has a 200-account response limit; pagination and search will be required for large enterprises.

## Engineering safeguards

- Tenant and operating-branch foreign keys are validated on the server.
- Budget approval uses database row locks, atomic transactions and recalculation of approved commitments.
- Unique external settlement references are protected by database constraint.
- No public finance APIs; anonymous callers require authenticated session access.
- Existing protected private staging services remain on loopback until production security gates are met.
