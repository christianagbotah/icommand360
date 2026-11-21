# iCommand360 — Controlled bank-return and supplier payment reversal

**Environment:** private staging. Sources are manually uploaded bank CSV exports; no bank-origin API authentication or automatic movement of money. This workflow now supports **full or partial returned bank transfers with source invoice attribution**. Bank fees, exchange differences and supplier refunds remain separate and unsupported. See `supplier-partial-bank-returns.md`.

## Why this exists

A supplier bank-transfer instruction may be matched to an apparent outgoing debit, approved independently and posted as **debit supplier accounts payable / credit bank asset**. If that bank later returns the transfer, simply changing the plan status or manually reversing its GL entry would corrupt AP balances and the original history.

## Workflow

1. Under **Purchasing & Payables → Bank reconciliation**, import the **new bank statement CSV** containing an **incoming credit**, using the same company, branch and bank asset ledger account used for the original outgoing debit. The original CSV and SHA-256 digest remain private and immutable. The bank credit must be dated no earlier than the original bank settlement, equal **at most the amount of the original payment not yet returned**, and its memo must quote the **original bank-debit transaction reference**.
2. Open **Supplier bank returns and chargebacks**. Pick the original independently confirmed supplier settlement and its matching **unused credit**. Enter an explanatory reason. This is a request only: **no GL or invoice balances change yet**.
3. A separate head-office reviewer examines the evidence and confirms or rejects. A reviewer cannot be the return requester, the new statement importer, or the officer who posted the original settlement. Rejection retains immutable audit evidence and allows a corrected matching request.
4. Independent confirmation requires an **open accounting period** and a posting date no earlier than the original settlement or the bank credit. It posts a new, balanced **debit bank asset / credit the original AP liability account(s)** journal. It links to the original posted payment using `reversal_of`; the original journal transitions to `reversed` but is **retained**.
5. The original payment plan transitions to `partially_returned` until all of its original invoice allocations have been returned, and then to `reversed`. **As-of historical reports** count the original paid amount until the correction's posting date, and restore the payable only from that date onward. Current invoice registers and future payment-plan capacity reflect the restored unpaid value.
6. Manually reversing either the source payment or its source-linked bank return in ordinary GL is blocked; another source-linked bank process is required. Original and correcting journals, original and incoming bank reference, original evidence digest, actor identities and decision notes remain audited.

## Data isolation and invariants

- Independent role/branch checks, source PO and invoice locks, serialized bank transaction locks, exact amount/direction/reference comparison and conditional database uniqueness prevent double claims and duplicate GL postings.
- Posting is idempotent: retrying a confirmed reversal returns the same source journal; submitting another reversal for an already returned payment is prohibited.
- Partial return amounts are attributed to original invoice allocations, and cumulative returns cannot exceed amounts originally paid. Disputes, bank fees, external refunds and non-bank-method corrections remain separate work.
- Authenticated bank connection, bank-account ownership verification, encryption at rest for original CSV, bank statement completeness and formal production treasury approval remain **outstanding production gates**.
