# iCommand360

**iCommand360** is a reusable security-services ERP with company-level data boundaries and independent branding. Cedar Integrated Security (Ghana) is the first pilot tenant; the product itself is not Cedar-branded.

> Current status: Initial vertical slice, **not production-ready**. No CCTV integrations, statutory payroll engine, double-entry accounting, AI assistant, offline sync, or external client portal have been implemented yet. No customer or workforce data should be imported without Cedar's approval and a security/privacy review.

## Implemented foundation

- Django 5.2 API with PostgreSQL schema, model validations, session login, CSRF protection and organisation-level access grants.
- Organisation → Head Office → independently permissioned Branch operating units. Head office has consolidated reporting; branch managers access only assigned branches.
- Organisation, branch, region, client, site, contract, employee, deployment, shift and shift-assignment records.
- Multi-company appearance: tenant logo, color presets, distinct portal identity and four independently configurable public website layouts.
- Public company marketing page at `/websites/<slug>` that returns 404 until the tenant administrator explicitly enables publishing; no ERP data is exposed.
- Management API and empty-data tenant provisioning command; user accounts and permissions remain deliberately administrator-controlled.
- Incident registry and severity tracking.
- Read-only invoice, payment, payroll-run, and employee payslip data models and APIs; payment posting and payroll processing are **not yet enabled**.
- Executive overview based on actual current database records, with head-office rollups and branch-specific workforce, client/site, contract, renewal and receivables aggregates.
- Corporate-only region creation, branch creation/editing, branch-specific staff/contract/incident and financial record registration; cross-branch foreign keys validated on the server.
- Staff mobility workflow: source branch requests, independent HQ approval/rejection, clearance checks for deployments/shifts/supervision, guard self-service continuity, historic record preservation and audited access changes.
- Branch manager onboarding: HQ email invitation register, secure single-use tokens, 48-hour expiry, strong-password account creation and branch-specific role grants; feature disabled until verified HTTPS and SMTP are configured.
- Dedicated staff transfer and manager invitation management screens; private acceptance page at `/join`.
- Employee self-service API for assigned shifts and **paid** payslips only.
- Audited create/update/delete on management API endpoints.
- Mobile-responsive Next.js portal with secure sign-in, listings, search, record forms, regional report and alerts.
- Regression tests for cross-organisation access, wrong-organisation foreign keys, guard restrictions, payslip privacy and dashboard calculations.

## Architecture

```
Browser / mobile-friendly Next.js portal (internal only)
  | /api/v1  authenticated Django sessions + CSRF
  v
Django REST API — access policy, validated writes, audit events
  |
  v
Private PostgreSQL database (127.0.0.1 only)
```

Django admin is intended for authorized system administration, not as the final client or field officer UX. The Branch.manager personnel field does not grant sign-in rights: an authorized administrator must separately assign a branch-level AccessGrant.
Regional/site/client grants intentionally **do not** provide broad management API access until separately scoped endpoints are built. Branch-level managerial grants are permitted only on records owned by their branch; the corporate level alone can manage branches or regions.

## Create a security company

A platform administrator can provision a clean additional organization (no mock employees, clients, invoices or passwords):

```bash
python manage.py create_tenant --name "Example Security Ltd" --slug example-security --region "Greater Accra" --region-code GAR --template modern
```

Provision tenant staff accounts and appropriate AccessGrants through the restricted Django administration. Never create accounts with default passwords. Tenant appearance is at `GET/PATCH /api/v1/branding/?organisation_id=<id>`; the public tenant-only marketing payload is at `GET /api/v1/public-websites/<slug>/` (404 until published).

The portal's **Brand & website studio** allows authorized executives to select colors, logos, website templates, service offerings and public contact information, with a live preview. The full Wagtail content management, custom-domain verification, media workflow and public launch are later delivery phases.

## Run backend in development

```bash
cd backend
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
export DJANGO_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py initialize_cedar
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver 127.0.0.1:8184
```

## Run frontend

```bash
cd frontend
pnpm install
pnpm dev
```

Open http://127.0.0.1:3158 from the same authorized machine. In staging, the app is bound to loopback only.
No public host or DNS has been configured by this repository.

## Test

```bash
cd backend && DJANGO_TESTING=1 .venv/bin/python manage.py test operations.tests
cd ../frontend && pnpm typecheck && pnpm build
```

## Security and production gates

Never expose staging over public HTTP, never hard-code credentials, and never use sample accounts with well-known passwords.
Before live deployment: domain ownership and HTTPS, MFA and login rate limiting, restricted administrator access, backup restoration drills, security review, audit immutability, more complete RBAC, privacy/data retention policy, client acceptance tests, and regulatory review for Ghana payroll/tax.

See `docs/architecture.md`, `docs/branch-operations.md`, `docs/branch-workflows.md` and `docs/implementation-roadmap.md`.

### Branch governance milestone

- HQ can provision additional branch-scoped roles to **existing tenant-associated accounts** and revoke branch grants through a separate audited screen. This does not expose global users or allow administrators to alter their own privileges.
- Monthly operating budgets are branch/category-specific. HQ sets/adjusts/freeze limits; branches submit spending requests; independent HQ approval checks remaining budget capacity with row locks; external settlement is separately recorded with a unique reference.
- These controls are **operational approval workflows**, not general-ledger accounting or bank/Hubtel disbursement. See `docs/branch-finance-access.md` for the data model, permissions and pending production gates.


### Head-office general ledger foundation

- A tenant-scoped **double-entry ledger** is now implemented with company chart of accounts, a safe additive starter security-company chart, branch-specific journal drafts and independently authorized posting.
- HQ controls accounting periods and irreversible month locking; post-publication journal mutations are disallowed. Reversals generate equal and opposite correction journals with immutable historical records.
- Trial balance and period income statement consolidate posted balances across branches or filter to an authorized operating branch; CSV reports display Ghana cedis (₵).
- Source transactions from invoices, expenses, payroll and bank receipts **are not automatically posted** until mapping, idempotency, reconciliation and statutory accounting gates are completed.
- See `docs/general-ledger.md` for permissions, protected APIs and a clear list of production limitations.


### Purchasing, supplier controls and accounts-payable accruals

- Private staging includes HQ-managed company suppliers and branch-scoped purchase orders, independent HQ purchase approval, branch goods/service receipt recording with separate operational verification, and supplier invoices matched to PO prices and verified delivered quantities.
- HQ finance invoice authorization checks cumulative verified receipts and previously approved invoice allocations, then creates exactly one balanced, immutable `JournalEntry` linked to the supplier invoice: debit the selected expense/asset codes; credit the approved company accounts-payable liability account. Repeated authorization cannot double-post.
- The workflow accrues a **payable**; it never disburses a bank/MoMo payment, assumes tax treatment, or marks a supplier paid. Approved supplier journals cannot be manually reversed until controlled credit-note processing is implemented.
- See `docs/procurement-and-payables.md` for permissions, constraints, scope and remaining production gates.


### Source-linked supplier credit notes and unpaid AP ageing

- Supplier-issued **quantity correction credit notes** may be proposed by authorized finance users against approved supplier invoices. A separate HQ finance officer independently approves or rejects each one.
- Posted credit notes create an immutable **balanced liability reduction**: debit original accounts payable, credit original expense/asset cost lines, linked to the source note. Original invoice and journal remain intact.
- Matching protects against double credit and restores only the billing allocation of credited quantities for corrected supplier invoice re-issue. No inventory return, price-only concession, tax credit or cash refund is implied.
- Payables ageing presents accrued supplier invoice balances **net of posted credits**, sliced by branch and due-date category, with CSV export. Until payment allocations and bank reconciliation exist, these are *unsettled accounting accruals*, not verified unpaid balances.
- See `docs/supplier-credits-and-ap-aging.md` for controls and remaining finance production work.

### Shared branch budget commitments for purchase orders

- Approved purchase orders now consume their branch/category/month spending budget alongside approved or externally settled operating-expense allocations, with independently checked HQ approvals, tenant isolation and serialized ceiling protection.
- Budget cards separate total PO reservations, approved expense allocations, pending demand and **net posted supplier invoice accruals**. Posting an invoice does not count the same purchase twice; supplier credits adjust accounting accruals but do not silently release original PO commitments.
- New POs must select an active budget when the branch has any monthly allocation; an unconfigured branch remains visibly **unbudgeted** until HQ configures one. No bank/MoMo payout or actual purchase is implied by budget approval.
- See `docs/purchase-order-budget-commitments.md` for enforcement scope, multi-branch rules and outstanding PO-release controls.


### Audited PO close-out and unused-budget release

- Authorized branch buyers can request final closure of an already approved purchase order with a documented reason and evidence reference. A **separate** HQ officer, neither its original author nor original approver, must approve the final release.
- The system retains the greater of independently verified delivery value and the approved supplier payable (net of source-linked credits) **per original PO line**. Only unused purchasing authorization is released; original approvals, physical receiving records, ledger journals and budget history remain immutable.
- Closed orders block new receiving; late supplier invoices may still be posted strictly against previously verified deliveries and PO prices. Budget dashboards distinguish **original authorization**, **retained amount**, and **released amount**; posted supplier credit notes do not automatically release physically received goods.
- No bank/MoMo payments, supplier refunds, or GL journal reversals occur when closing. See `docs/purchase-order-closeout-and-budget-release.md`.

### Source-linked supplier payment instructions (no fund movement)

- Finance may prepare invoice-by-invoice remittance plans, requiring independent HQ approval and supplier/branch/organisation isolation. A plan reserves only *future scheduling capacity*, not cash or a GL settlement.
- The same invoice cannot be overallocated across two approved instructions. Subsequent supplier credit notes automatically invalidate approved plans that exceed the revised AP balance.
- The audited UI appears under **Purchasing & Payables → Payment plans**, with clear **NOT PAID** states. Unpaid supplier ageing remains unchanged until an independently evidenced and posted payment workflow is developed.
- Details: `docs/supplier-remittance-plans.md`. This capability is private staging only.

### Uploaded bank statement evidence and supplier AP reconciliation

- Bank-transfer instructions are matched to original bank-export CSV debits, with immutable private evidence SHA-256 digests, duplicate import and transaction-reference prevention, exact amount/reference checking, and independent HQ review.
- Confirmed manual source matches post **debit original AP / credit bank asset** as balanced journal entries and reduce supplier ageing only from their authorized posting dates. Pending payment instructions and unconfirmed matches never reduce AP.
- Supplier credits cannot over-credit previously reconciled payments, and source-linked settlement journals cannot be reversed manually outside a future audited adjustment workflow.
- Use **Purchasing & Payables → Bank reconciliation**. The evidence is uploaded manually and **not authenticated by a live bank API**; this is private staging and not production-ready treasury automation. See `docs/supplier-bank-reconciliation.md`.

### Independently reviewed supplier bank returns

- A later bank statement **credit** can now be matched to the **original outgoing supplier transfer**, but only with the same bank account, branch, original debit reference and **exact full amount**.
- A different head-office reviewer must confirm the imported incoming credit before the GL posts a separate, balanced **debit bank asset / credit supplier payable** correction. The original outgoing payment and journal remain intact in the audit trail, with a posted source-linked reversal.
- Payables reports remain historically accurate: a reversal **restores unpaid AP only from the return posting date**, and recovered payment capacity can fund a new independent remittance.
- The responsive finance UI is under **Purchasing & Payables → Bank reconciliation → Supplier bank returns**. It operates against manually uploaded source bank evidence, **not** authenticated bank API data. Source-linked full and partial bank-credit returns are supported, with exact original invoice allocations. Independently approved bank charges are now supported as separate expense journals; disputed adjustments and production bank proof remain outstanding. See `docs/supplier-bank-returns.md`.

### Encrypted original bank statement evidence (private finance staging)

- Original bank CSV file bytes are encrypted using **AES-256-GCM before PostgreSQL storage**, with a random per-file nonce and authenticated organisation, branch, bank account and plaintext SHA-256. Stored source data is not returned through finance API listings.
- Independent settlement and bank-return approvals verify the cryptographic source tag, original CSV SHA-256 and **every imported transaction row** against its immutable encrypted source, rejecting altered amounts, dates, directions or source account ownership.
- A separately protected environment-only `IC_BANK_EVIDENCE_KEYS` keyring enables additive key rotation; missing production keys fail closed. Run `python manage.py secure_bank_evidence` to audit key versions and `--apply` only after backing up encrypted evidence. Full operational guidance: `docs/bank-evidence-encryption.md`.
- **No connected bank source/authentication** exists yet. Encryption protects stored evidence but does not certify bank provenance or eliminate the need for independent bank reconciliation.


### Partial supplier bank returns, credited to original invoices

- Incoming bank credits can now partially reverse a posted supplier bank debit without reversing unrelated invoice amounts. Officers can assign the exact returned amount to **specific original supplier payment allocations**; the total must equal the incoming bank credit.
- Sequential, independently approved partial returns are permitted up to the original unreturned amount. Only one request may await review for an original settlement at a time. Each bank credit produces its own balanced correction journal; original payment journals are retained.
- The plan distinguishes `partially_returned` and `reversed`; historical AP, invoice registers, supplier credit capacity and new remittance proposals all calculate the effective amount paid **per invoice and as of its posting date**.
- Multi-invoice attribution is required and audited. Bank fees require separate expense journals and source bank debits; mixed-currency disputes, supplier-initiated refunds and actual money movement remain unsupported. See `docs/supplier-partial-bank-returns.md`.

### Individually evidenced bank charges on supplier transfers (private staging)

- A separate imported statement **debit** for a bank fee, commission, charge or levy can be matched to the original independently posted supplier bank transfer only when the bank account, tenant, branch, date and full original transaction reference agree. Original encrypted CSV evidence and every bank source row are independently verified again before posting.
- A distinct head-office reviewer approves the charge, creating a balanced **debit bank-charge expense / credit bank asset** journal. It is **never** a supplier AP payment, bank refund or automatic bank transfer: source supplier invoices, approved payments and payables ageing remain unchanged.
- Each fee debit is claimable only once; denied and confirmed decisions are audited; posted source fee journals cannot be generically reversed. The starter ledger includes optional `5700 Bank charges and transfer fees` when HQ elects to seed the chart.
- Finance UI: **Purchasing & Payables → Bank reconciliation → Supplier payment bank charges**. Manual bank CSV imports are not authenticated by a bank API; fee disputes remain future work. See `docs/supplier-bank-fees.md`.

### Source-linked refunds of posted bank charges (private staging)

- Independently reviewed partial or full reimbursements require a **separate bank statement credit** identifying the exact original posted charge, original bank asset and company branch.
- An audited journal **debits bank asset / credits original bank-charge expense**, keeping source journal untouched. Multiple distinct partial credits cannot exceed original bank fee and never alter supplier AP.
- Separate HQ reviewer, AES-GCM evidence revalidation, row locks, idempotent posting, bank credit claim exclusivity and generic reversal prevention. See `docs/supplier-bank-fee-refunds.md`. No live bank authentication.

### Read-only bank evidence coverage and exception intelligence

- The **Bank reconciliation** finance workspace includes a new source-to-GL coverage dashboard for manually imported bank transactions. It distinguishes source-linked supplier payments, supplier bank returns, bank fees and fee refunds as **posted**, **pending**, **unclassified**, **integrity alert** or **claim conflict**, with aged unclassified rows prioritized after seven calendar days.
- Each original AES-256-GCM statement is cryptographically checked and cross-validated with **every imported transaction**; confirmed workflows must have matching posted cash journal amounts, dates and direction. The dashboard is read-only and does not alter bank entries, original supplier liabilities or AP.
- Tenant/branch finance RBAC, date/status/account filters, immutable source provenance, report totals independent of pagination, and spreadsheet-safe CSV exports are available. **Unclassified does not mean fraudulent.** Imported data remains manually uploaded and bank authenticity/statement completeness are **not** proven. See `docs/bank-exception-queue.md`.

## Public demonstration login (staging only)

The login page can show five role-selector personas when `ICOMMAND_PUBLIC_DEMO_ENABLED=1` is present in the Django API service environment. The role catalogue is served by `GET /api/v1/auth/demo-accounts/`; only a fixed allowlist of users belonging exclusively to tenant slug `icommand360-demo` may sign in through the CSRF-protected `POST /api/v1/auth/demo-login/`. Each demo session expires after one hour. No demo password is embedded in browser assets or returned by the API. If the environment flag is absent or set to `0`, both endpoints return 404 and the selector is hidden.

The demo contains invented company/branch/security-post records only. It does **not** grant tenant-wide access to Cedar's production data, and it is not production authentication. Demo accounts have their normal scoped application rights and can modify demonstration records, so disable this feature on a real customer deployment. Do not invite real customers, upload real documents, configure disbursements, or import real security footage into this tenant.
