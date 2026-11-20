# iCommand360 — Independent purchase order closure and budget release

**Milestone:** 20 November 2026
**Environment:** Private iCommand360 staging. This workflow does not move money, cancel source-linked posted journal entries, return stock or generate supplier invoices.

## Why purchase orders are closed

An approved purchase order originally reserves its entire value against a configured branch / category / monthly budget. A supplier may only deliver part of the order, or deliver nothing. Head office may release **only the unfulfilled remainder** after checking independent delivery evidence and posted supplier liabilities.

## Controlled workflow

From **Purchasing & Payables → PO closures**, branch procurement or another authorized purchasing officer selects an approved, still-open order, enters a meaningful justification and a document reference (signed delivery note, vendor cancellation letter, or service acceptance evidence). The request becomes **pending** and does not free funds.

An independent head-office finance officer reviews it. The officer cannot be the closure requester, the PO's original author, or the officer who approved that original PO. Rejections require an explanation and remain in the permanent audit trail; a corrected request may subsequently be submitted.

Final approval transaction locks the **purchase order**, recalculates the disposition of **every original line**, and locks the corresponding branch budget row before storing the result. It requires all submitted delivery verifications and supplier invoices for that PO to have been approved/verified or rejected; any pending document blocks closure.

For each original line:

    verified_value = round_half_up(verified_received_quantity × original_PO_unit_price, 2)
    net_approved_billing = Σ(approved_invoice_line_amounts) − Σ(approved_supplier_credit_amounts)
    retained_value = max(verified_value, net_approved_billing)
    unused_value = original_PO_line_value − retained_value

The total amount that can be released is the original **budgeted** authorization minus the sum of retained values. For an **unbudgeted legacy order**, closing records its terminal status but never invents or releases a budget amount. A mismatch in quantity, billed liabilities or source valuation blocks closure and requires finance reconciliation.

**Crucial control:** A supplier credit note can reduce the accounting payable, but if goods were physically verified the budget remains committed for those goods. A credit note is not evidence that the goods were returned. Unverified or undelivered quantities may be released, but never independently verified quantities.

On approval:
- PO status becomes **closed**, with immutable closed-by and timestamp.
- Original `budget_committed` and original PO lines are **preserved**.
- `budget_released` is stored separately, with a database constraint requiring it to be between zero and the original PO budget commitment.
- The retained commitment is exactly `budget_committed − budget_released`.
- The closure-request audit snapshot records original, retained and released commitment, evidence reference, reason and the separate approving officer.
- Repeating the same approved closure decision is idempotent; a second request cannot release the funds twice.
- New goods receipts cannot be created or verified for a closed order. **Late supplier invoices are allowed only against delivery quantities independently verified before closure**, and their cumulative net amounts must remain within those verified quantities' agreed value. The backend repeats quantity and amount matching before invoice approval. A closed PO without any verified receipt cannot be invoiced. Outstanding supplier invoices must be decided before the initial closure; new invoices received afterward are independently matched and approved through the normal AP process.
- Original verified receipts, approved supplier invoices, supplier credit notes, AP journals and accounting-period controls are **untouched**. No bank payment/refund or journal reversal is created.

## Branch budget calculations

`committed_purchase_orders` now includes approved open POs **and closed POs' retained commitments**. Approved purchase orders remain in the same historical branch/month/category allocation; closing a prior-month PO frees only that original month's spending capacity, not the current month.

    po_committed = Σ(approved_PO_original) + Σ(closed_PO_original − closed_PO_released)
    po_released = Σ(closed_PO_released)
    po_original_authorised = po_committed + po_released
    available = budget_ceiling − committed_purchase_orders − approved_or_externally_settled_expense_allocations

A closed PO with fully verified receipt remains **fully retained** even when invoicing is incomplete. Late supplier invoice processing records the liability against that retained amount without increasing or releasing the original budget authorization. A partially delivered PO releases only the undelivered portion. The budget register shows original PO authorization, retained commitments, approved releases, invoices accrued in the general ledger, and amounts not yet invoiced.

**No double charging:** Matching and posting a supplier invoice does not incur a second budget commitment for the same PO. Approved supplier credit notes adjust the AP accrual figure but do not release original physical-delivery commitments.

## Access and APIs

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/purchase-order-closures/?organisation=<id>&branch=<id>` | Company/branch-scoped register, current releasable-value preview where safe |
| POST | `/api/v1/purchase-order-closures/` | Submit evidence-referenced proposed closure |
| POST | `/api/v1/purchase-order-closures/<id>/decision/` | Independent HQ approval or documented rejection |
| GET | `/api/v1/branch-budgets/?organisation=<id>` | Reconciled original, released and retained PO commitments |
| GET | `/api/v1/purchase-orders/?organisation=<id>` | Original order totals and terminal closed state with release detail |

All write endpoints are authenticated, audit logged, company/branch scoped, and apply the same source-locking pattern as verified receiving and invoice approval. Django admin offers read-only audit records.

## Unfinished production controls

- Full/partial return and inspection verification, stock movement and inventory valuation.
- PO variation, approval-threshold delegations, reopening by strictly controlled exceptional workflow (currently **not permitted**), and corrections to posted closure errors.
- Supplier payment/settlement allocation, creditor statements and bank reconciliation.
- Documentary upload with signed hashes and retention policies; the current document reference records only an externally maintained evidence ID.
- Accounting close-out reports, external fraud review, end-to-end browser UAT, security acceptance, and formal finance approval.

**Never treat a release as cash received, a supplier refund, or a change to posted company profit.**
