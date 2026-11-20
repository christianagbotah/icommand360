# iCommand360 — Source-linked supplier credits and payable ageing

**Milestone:** 20 November 2026
**Deployment target:** Internal, loopback-only private staging. This is a controlled accounts-payable correction, not a cash refund, inventory return or statutory tax credit-note issuance service.

## Correcting a posted supplier invoice

An authorized branch finance user opens **Purchasing & Payables → Supplier credit notes** and selects an *already approved, posted* supplier invoice. The user records the supplier's unique credit-note reference, issue date, documented reason, and the quantity to credit against each original invoice line. Values are based strictly on the original approved purchase-order unit prices. Free-form credit amounts are never accepted.

The correction first remains **pending**. Head-office finance/executive/admin may approve or reject it; the same person who submitted the note cannot approve it. HQ selects a posting date in an existing **open** accounting month, on or after both the original payable journal posting and the supplier's credit-note date.

On approval, one atomic database transaction:

1. Locks the chosen financial period and purchase order, then the individual credit note.
2. Verifies original invoice and posting linkage, each invoice-line reference, and available credited quantities/value after **every prior approved supplier credit**. Several concurrent or pending credits cannot jointly exceed original invoice quantity or amount.
3. Identifies the actual original payable liability account from the source invoice journal. Does **not** accept a client-requested replacement liability account.
4. Builds a **new balanced posted journal**: **debit original accounts payable liability**; **credit each original expense/asset account** for the approved correction amount. The original invoice and original posted journal are not overwritten, deleted or marked reversed.
5. Saves final credit amounts per line, links a unique correction journal to the note, marks it approved, and writes the HQ review to the audit trail.
6. Makes an approved retry **idempotent**: repeated requests return the same journal and do not add a second liability reduction.

A full final credit on a line uses the exact remaining original accrued amount to absorb earlier fractional-cent rounding. Partial quantity credits are rejected if they cannot represent at least one cent in posted accounting. No over-credit, zero-value, NaN/Infinity quantity, unapproved original invoice, cross-tenant invoice or foreign line is accepted.

**Restored invoiceable quantity:** An approved credit represents a **billing-quantity correction**, not proof of a physical return. The original PO's verified delivery quantity is *not changed*, but the invoice approval matching calculation subtracts already approved credit quantities from formerly approved invoice allocations. A genuine corrected supplier invoice can therefore be submitted using previously verified quantities released by the billing credit, subject to the same independent review, approved PO pricing and full three-way match. Stock returns require a separate inventory and inspection workflow.

**Rejection and resubmission:** Rejected notes remain immutable for audit, and a corrected credit note may reuse the same supplier credit reference. Pending/approved references must remain unique per company and supplier.

## Accounts-payable ageing

Under **Purchasing & Payables → Payables ageing**, HQ can view all branches, or an authorized branch finance user sees only granted branch scope. The report includes only supplier invoices whose AP journal was posted on or before the cutoff date and deducts only source-linked supplier credits **posted by** that date.

The report shows supplier, invoice, branch, due date, gross billed amount, posted supplier credits, net payable and ageing buckets: current, 1–30, 31–60, 61–90, and 91+ days overdue. Dates and money are validated and all values use precise decimal storage; the portal displays **₵** with two decimal places and commas, plus formula-escaped CSV download.

**Important financial caveat:** Supplier payments and bank statement reconciliation are not yet connected. Consequently, `unpaid_balance` is an *accrued liability balance net of credits, without recorded cash settlements*, not bank-verified unpaid debt. The label in the portal explains this; no bank, MoMo, wallet, refund, receipt or payment API is called from either feature.

## Access and audit controls

- Branch finance: create a pending credit for an original invoice belonging to their authorized branch; see original invoices, branch credit history and own branch ageing.
- HQ finance/executive/admin: see all company branches, approve/reject other people's pending credits, post journal corrections.
- Operations staff, clients and guards: no credit-note or ageing access.
- No user may change a credit journal through the ordinary general-ledger reversing endpoint. Both linked original AP invoice journals **and** source-linked credit correction journals are protected from standalone manual reversal.
- Django admin procurement and credit models are read-only; the API offers no update/delete for finalized credits. Every create/decision is audited.
- Accounting-period locking, double-entry journal balance and company isolation are checked by the backend, not just by frontend role visibility.

## APIs

| Method | Endpoint | Purpose |
|---|---|---|
| GET, POST | `/api/v1/supplier-credits/` | View scoped credit notes / submit source-referenced credit |
| POST | `/api/v1/supplier-credits/<id>/decision/` | Independent HQ approval + ledger correction, or rejection |
| GET | `/api/v1/supplier-payables-aging/?organisation=<id>&as_of=YYYY-MM-DD` | Branch-scoped or HQ consolidated ageing |

## Remaining production gates

- Actual supplier tax credit-note documents, jurisdiction-specific VAT/withholding rules and audited document attachments.
- Stock return and replacement receiving workflow, full inventory valuation, and differentiating quantity corrections from purely price-related rebates.
- Verified bank/cash/MoMo payout and refund allocation, including payment reversals, refunds, and reconciliation against settlement statements.
- Accounts payable month-end reconciliation with signed evidence, scalable pagination/search and audited accounting export.
- Production authorization matrix, MFA, HTTPS, external security review, backups/restore exercises, browser end-to-end UAT, and statutory finance review.

**Do not use this report as a certified statutory outstanding-payables statement** until cash payments, supplier confirmations and taxation are fully reconciled.
