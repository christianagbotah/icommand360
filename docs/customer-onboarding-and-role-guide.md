# Customer onboarding and role guide (F06)
Status: working guide for private pilot preparation; no production activation is authorized by this document.

## Before creating any customer workspace
- Obtain signed company identity, approved administrator, permitted branches, service contracts, site/post inventory, operating timezone (Africa/Accra), and contract currency.
- Assign an onboarding owner and an independent approver; record approval in the customer's restricted change record, not a public issue.
- Agree on privacy notice, data controller/processor responsibilities, purpose, retention, legal hold, employee access and client sharing. Real footage, personal evidence and location capture stay disabled until independently approved.
- Establish independent encrypted recovery storage, key custody, successful restore, and contractual evidence custody before accepting any real evidence.
- Establish the provider, financial authorization and reconciliation procedures before activating any payments, payroll payouts or subscriptions.

## Configuration sequence
1. Platform administrator creates the organization, branding and approved branches; assign one named company administrator without cross-tenant privileges.
2. Company administrator configures role grants, operating branches, sites and contract scope. Review each role and branch with the customer's authorized manager.
3. Operations creates synthetic contracts, staffing targets, shifts, equipment and patrol routes. Validate vacancy/overlap and guard assignment restrictions before real rosters.
4. HR reviews credential metadata and leave requests. Never upload confidential documents into a metadata field; no statutory payroll or legal entitlement certification.
5. Finance configures currency, chart of accounts, opening balances and separate author/reviewer procedures with an authorized accountant. Credit proposals are not posted credits.
6. Exercise all workflows using synthetic records. Confirm deny cases for a separate company, sibling branch, removed grants and inactive accounts.
7. Record acceptance evidence against the go-live matrix and require the customer's signed approval before importing approved operational records.

## Role quick reference
| Role | Typical pilot responsibilities | Boundaries |
| --- | --- | --- |
| Platform administrator | Tenant provisioning, availability and recovery | Named privileged account; no routine operational impersonation |
| Company executive/admin | HQ configuration and permitted independent review | No access to unrelated tenants |
| Branch operations | Rosters, site work, handovers and exceptions | Assigned branch only; not HQ financial approval |
| Guard | Assigned duty, handover and patrol declarations | No certification of physical presence; no independent approval |
| Supervisor | Duty corrections, escalation and response coordination | Live scope, independent decision and recorded rationale |
| HR | Workforce metadata and planning | No medical/identity scans or automatic statutory payroll changes |
| Finance | Receivables, ledger and reconciliations | Independent HQ review; no unapproved posting/payout |
| Client | No real client access enabled by this guide | Contractual consent and approved site-limited sharing required |

## Pilot support and handover
Record customer acceptance, named owners, escalation contacts, change authorization, support hours and rollback contact. Train each role separately; label all synthetic data and never mix demo accounts with live client records. At exit, revoke access, review outstanding custody, agree export scope and retention, and record authorized deletion only under the approved policy.

## Controlled initial tenant activation (candidate)

Use the existing `create_tenant` command only after the company and owner are independently verified. Platform administrators then propose and independently approve the plan terms in Company plan & usage. Free trials are 1–90 days; subscription values are manually entered and neither charged nor enforced. A verified existing active, non-employee, non-platform account may become the initial corporate administrator using `activate_tenant_admin --organisation SLUG --user USERNAME --operator OPERATOR --reviewer REVIEWER --approval-reference CHANGE-REF` (dry-run). Both named platform authorizers and the external approval record must be verified by the authorized shell operator. `--apply` is a separate explicit operator action, not a self-service registration mechanism. It refuses demo tenants, existing grants, expired or missing plans, and account reuse. Never pass passwords or client information as command arguments. Public signup, email verification, plan enforcement and provider payments require additional reviewed implementation.

## In-portal configuration checklist (F06 candidate)

Company plan & usage now presents tenant-scoped read-only setup indicators: head office, named administrator, reviewed terms, operations and HR roles, staff, active client sites, signed contracts and core ledger account roles. Counts exclude platform administrators and unrelated scopes. Independent legal, recovery, statutory, provider and witnessed customer acceptance are separate and never marked passed from database counts. No automatic activation, payment or change to records. Pending CI and release acceptance.
