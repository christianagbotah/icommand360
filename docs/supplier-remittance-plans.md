# Supplier payment plans: auditable invoice allocations before payment

**Stage:** private iCommand360 staging. This feature *does not execute a bank or mobile-money payment*.

## Purpose

Finance can prepare a multi-invoice payment instruction for one vetted supplier and one branch. Every allocation references an **approved and posted supplier invoice**, with an exact 2-decimal amount. The system calculates each invoice's outstanding AP (original approved invoice less approved credit notes), and subtracts only previously **approved, nonexecuted payment instructions** to determine remaining schedulable capacity. Submission alone does not reserve capacity; independent head-office approval repeats all source checks and authorizes the planned allocation.

An instruction's stages are `pending`, `approved`, `rejected`, `cancelled`, or `requires_review`. A pending plan may be withdrawn by its currently authorized submitter. Approved instructions can only be cancelled by HQ following a documented confirmation that **no external transfer has been executed**. Records and audit events are retained permanently.

The creator cannot approve their own plan, and branch-specific finance rights do not imply cross-company or cross-branch access. All invoice allocations must belong to the named company, supplier and branch. All amounts, invoice ownership, statuses and approved existing plans are checked on the server under source purchase-order row locks. An overallocated second pending plan fails **at approval** even if it was valid when submitted.

If a *later supplier credit note* reduces a payable below the total already approved for payment instructions, affected instructions are automatically moved to `requires_review`, with an audit event referencing the supplier credit and changed balance. That prevents the originally approved plans from continuing to reserve AP scheduling capacity. Finance must create a corrected plan.

## Accounting versus payment execution

The **supplier-payables ageing** report deliberately remains *posted invoice AP less posted supplier credits*, unaffected by any payment-plan state. Plan status `approved` means authorized **for possible future external execution**, not paid or bank reconciled. A plan never creates a cash journal, bank instruction, mobile-money charge, payment receipt or proof of settlement. Consequently:

- **Gross AP liability**: remains exactly as previously posted in the source payable.
- **Supplier credits**: correct AP through their separately approved GL journal.
- **Approved payment plans**: affect only *future planned allocation capacity*, not booked AP or a bank account.
- **Bank settlement**: requires a separate verified bank-reference/evidence and source-matched cash/AP journal workflow before the system may show an amount as paid.

The UI intentionally labels approved instructions **NOT PAID**. Unexpected `bank_reconciled` or `executed` keys submitted by a client are ignored; all returned values remain false. Actual disbursement through any PSP or banking API is **not** claimed.

## Approval and security requirements

- Finance roles may prepare plans only against their authorized company/branch, an active supplier and an active branch.
- HQ's independent approval is required for a plan to become approved.
- A supplier invoice must be approved, source-linked to a real posted AP journal, and have a nonnegative net unpaid balance.
- Each plan allocates to at most 30 distinct same-company, same-branch, same-supplier invoices. Each positive amount is represented precisely in 2 decimals, never floating-point currency values.
- Duplicate invoice lines, duplicate company instruction references, invalid dates or over-allocations are rejected.
- The plan's scheduled date is within today and 365 days after today. Historical ledger dates are not used for scheduling.
- Posted source AP journals and all receipt, credit and closure history remain immutable.
- Any credit that changes scheduled obligations beyond available AP invalidates the previously approved plan(s), rather than blocking the legitimate credit or falsely claiming payment.

## Next operational milestones

1. Bank statement import with transaction fingerprinting, de-duplication and strict independent reconciliation before any invoice is marked **externally paid**.
2. Source-linked, balanced cash/AP journals with open accounting-period controls and reversal workflows; do not build them before bank matching and evidence retention are verified.
3. Tamper-evident supporting proof attachments, retention policies, supplier bank-account changes requiring dual authorization and privacy/security review.
4. Cross-invoice exception reports, exports, branch/HQ approval escalation and verified deployment acceptance.

**No supplier funds are disbursed in this release.**
