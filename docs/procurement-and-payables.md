# iCommand360 — Controlled procurement and accounts payable

**Milestone:** 20 November 2026

**Deployment:** private staging. This provides a controlled **purchase-to-pay intake and accrual workflow**, not an integrated bank-disbursement, tax or complete ERP procurement package.

## Supported workflow

1. **Company supplier registry:** HQ finance/executive/admin registers suppliers with unique company-local codes, identity and contact details. Authorized branch purchasers can read company supplier profiles but cannot enumerate suppliers belonging to another company. HQ may edit a supplier's identity/contact fields or disable new purchasing. Historical orders and matching documents remain intact; supplier codes are immutable.
2. **Purchase order (PO):** Branch operations or branch/HQ finance creates an immutable, numbered order with 1–30 lines, quantities to 3 decimals, negotiated unit prices to 2 decimals, unit of measure, and a same-company posting account. Debit coding must use an active **asset or expense** ledger account. Each line's amount is rounded to 2 decimals; lines rounding to zero are rejected.
3. **PO authorization:** An independent HQ finance/executive/admin approves or rejects the pending PO. The PO creator cannot approve their own order. Pending orders may be cancelled by their creator or HQ. An unapproved PO cannot be received or invoiced.
4. **Goods and services receipt:** A branch operations officer records delivered quantities for 1–30 PO lines, date, delivery reference and notes. A **different** authorized operations officer verifies the receipt. Rejected receipts are not eligible for invoice matching. Verification serializes on the order and prevents cumulative verified quantity exceeding the PO.
5. **Supplier invoice:** Authorized branch finance enters an original supplier invoice number, invoice date, due date, claimed total, and allocated PO-line quantities. The system **calculates** expected invoice total using PO agreed unit prices, not client-supplied item prices. Mismatched invoice values are rejected. Supplier invoice numbers are unique among pending or approved invoices for each company+supplier; if an invoice is rejected, a corrected version with the same supplier-issued number can be submitted while the rejected historical record remains available for audit.
6. **HQ three-way match and accrual posting:** A head-office finance approver distinct from the invoice submitter selects the accounting posting date and active company liability account. The system validates the approved PO, verified receipt quantities and already-approved invoices. It serializes on the PO to prevent two invoices consuming the same delivered quantities. If all checks pass, it atomically posts a 2-sided journal: debit the PO line's expense/asset account; credit the selected accounts-payable liability account. This journal is linked one-to-one with its invoice. The journal is recorded as **posted**, with invoice submitter as its author and HQ approver as the posting officer.
7. **Retry/idempotence:** Reapproving an approved invoice returns its original journal linkage. Neither retry nor parallel review should produce another posting. The posting is not subject to manually reversing a linked invoice journal; source-side credit note and payable correction will be required in a later stage.
8. **No payment is initiated.** Supplier invoice `approved` means matched **and accrued**, not cash/bank/MoMo paid. No settlement details are stored on an invoice in this milestone.

Every create/approve/reject/verify operation has a company-bound audit event. Django platform-admin screens for all procurement documents and lines are read-only, protecting the audit trail from conventional administrative edits.

## Roles and access

| Operation | Branch operations | Branch finance | HQ finance / executive / admin |
|---|---|---|---|
| View shared supplier registry | Yes | Yes | Yes |
| Register/edit/suspend supplier | No | No | Yes |
| Prepare branch PO | Yes | Yes | Yes |
| Approve/reject PO | No | No | Yes, if different author |
| Record and independently verify receipt | Yes, if different receiver | No | HQ operations/admin/executive can verify; pure finance cannot |
| Submit supplier invoice | No | Yes | Yes |
| Approve invoice and post accrual | No | No | Yes, if different submitter |
| Read other branches' POs, receipts, supplier invoices | No | No | Yes, within granted company only |
| Read other companies' procurement data | No | No | No |

The procurement account-picker shows only active asset and expense accounts to authorized purchasers; it does not provide unrestricted access to general-ledger finance administration.

## Financial treatment and limitations

- **No tax computation.** Claimed supplier totals must exactly match approved order quantities × their PO unit costs. Taxes, levies, discounts, freight or FX differences are not automatically modeled. Such invoices must be returned for review rather than silently misposted.
- **No purchase-order budget reservation** against the previously implemented branch operating budgets. PO controls and expense budgets currently coexist but have not been joined by a committed encumbrance engine.
- **No supplier payments or bank verification.** AP entries are accruals only. No automated Hubtel, bank, wallet, cheque or cash instruction is sent.
- **No supplier credit note, credit balance reversal, payment allocation, AP ageing, inventory valuation or stock posting** yet. An approved invoice cannot be changed or manually reversed, to avoid divergence between the payable source and the ledger. Full period-end reconciliation remains outstanding.
- **No uploaded delivery evidence** in this iteration; receipt references and comments are recorded. Document attachments, antivirus scanning and signed inspection evidence are follow-up work.
- **No automatic recognition for invoices outside this new matching flow**. The earlier billing, payroll and operating-expense records do not automatically create GL entries.

Accounting uses precise `Decimal` and renders Ghana-cedi amounts as **₵**, with thousands separators and two decimal places. Records are never pre-populated with fabricated purchasing or financial balances.

## APIs

- `GET, POST /api/v1/suppliers/` — supplier directory and HQ-only creation
- `PATCH /api/v1/suppliers/<id>/` — HQ-only profile update / activation
- `GET /api/v1/procurement-accounts/?organisation=<id>` — restricted debit coding directory
- `GET, POST /api/v1/purchase-orders/` — branch-scoped PO register / draft request
- `POST /api/v1/purchase-orders/<id>/decision/` — HQ PO approve, reject, or authorized cancel
- `GET, POST /api/v1/goods-receipts/` — branch receipt register / delivery evidence
- `POST /api/v1/goods-receipts/<id>/decision/` — independent receipt verification or rejection
- `GET, POST /api/v1/supplier-invoices/` — branch payable invoice register / submission
- `POST /api/v1/supplier-invoices/<id>/decision/` — HQ matching approval + automatic accrued journal or rejection

## Next milestones

1. Vendor tax/withholding configuration and exact line/tax reconciliation.
2. Supplier credit notes with controlled original invoice reversal and associated receipt/quantity restoration.
3. Purchase order encumbrances, expense-budget linkage and delegated approvals with cost-center rules.
4. Document upload, evidence checks, scan and authorized digital signatures.
5. Verified payment allocation, bank statement reconciliation, AP ageing and cash flows.
6. Production-grade pagination, search, distributed locking tests and end-to-end browser UAT.
