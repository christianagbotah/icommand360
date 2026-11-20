# iCommand360 — Branch architecture

## Business structure

```
iCommand360 software
└── Security company / Organisation (independent tenant)
    ├── Head Office (one primary Branch, code HQ)
    │   ├── Company-wide policy, finance consolidation and executive controls
    │   └── Own head office operational records (HR, sites, staff and contracts)
    ├── Branch (e.g. Tema)
    │   ├── Local employees / supervisors / guard deployments / duty shifts
    │   ├── Local clients, sites, service contracts and incident cases
    │   ├── Local invoices, collections and payroll periods
    │   └── Local branch administrator and management roles
    └── Branch (e.g. Kumasi)
        └── Independently scoped operational and commercial records
```

The physical *region* is a geographical dimension, not a branch: several branches can operate in one region, and a branch can manage sites in more than one region. A client of one branch must not be linked to a different branch's site, contract or invoice without an explicit future shared-client workflow.

## Data ownership

- Every `Organisation` automatically creates one **Head Office** branch. The migration backfills any preexisting records into that branch; no records are deleted.
- `Client`, `Site`, `Contract`, `Employee`, `Deployment`, `Shift`, `Incident`, `Invoice`, `Payment`, and `PayrollRun` now carry an owning branch.
- `ShiftAssignment` follows its `Shift` branch; `Payslip` follows its `PayrollRun` branch. Cross-branch staff assignments and payslips fail validation.
- Branch codes are unique **within their company**, not globally. A unique conditional database constraint permits only one head office branch per company.
- Legacy null branch fields are retained in the schema to accommodate safe upgrade and existing historical records; new operational API writes assign or require a valid operating branch. Old records are backfilled to the head office branch at migration time.
- Invoice and payroll models are **data registers**, not a finished general ledger or salary processing engine. Journal entries, reconciliations, Ghana payroll calculations, and bank integrations are subsequent milestones.

## Authorisation hierarchy

1. iCommand360 platform superuser (internal platform administrator).
2. Organisation-wide head-office executive/admin grants; full business visibility in that company, including branches. Corporate HR, finance and operations role grants apply to only their functional areas.
3. Branch-specific executive/admin/HR/finance/operations grant scoped to **that** branch, not head office or sibling branches.
4. Site/region/client grants remain intentionally denied on broad management endpoints until dedicated restricted workflows are developed.
5. Field officers see their own scheduled shifts and paid payslips through separate endpoints.

The `Branch.manager` field is an operational personnel relationship; it does **not** automatically create login credentials or grant any system privileges. An authorized HQ administrator must create user accounts and explicit grants.

For managers with one branch-level grant, the app automatically selects that branch. A corporate HQ user can select **All branches** (consolidated) or one branch. Server-side queryset filtering and mutation authorization enforce the scopes; this is not UI-only security.

## Management flows

- Head office → Branches & head office → **New record** → name, code, region, location, contact, operational status.
- Set the branch manager from employees registered to that branch; assign explicit user access grant via secure administration.
- Head office → Command overview → **All branches** for roll-up or individual branch for headcount, sites, open incidents, contract renewals and outstanding invoices.
- Branch manager → Command overview → only authorized branch's data; create and update local staff, clients, contracts, sites, roster and incidents.
- Use regional supervisors drilldown only for employees and deployments inside the current authorized branch.
- An attempted cross-branch site/client/contract, shift/employee, deployment/employee, invoice/client or payroll/employee relation raises a server validation error.

## Remaining planned features

- HQ workflow to invite branch managers and assign role grants without accessing Django admin.
- Formal branch transfers for staff and client contracts (approval, data reassignment and audit).
- Branch-level budgets, cost centres, procurement, cash advances, inter-branch transactions and reconciled financial ledgers.
- Branch-specific policy settings, patrol maps, checkpoints, time attendance, compliance, incident dispatch and control-room workflows.
- Workflow approvals, branch-level exports and scheduled consolidated reports.
- Branch dashboard drilldown charts, branch comparison over time and revenue/profitability benchmarks.
- Offline-capable branch mobile workflows, encrypted sync and conflict handling.
- Security penetration testing, policy review, audited immutable logs, MFA and disaster recovery.
