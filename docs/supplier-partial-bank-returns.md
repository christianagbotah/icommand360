# iCommand360 — Source-linked partial supplier bank returns

**Release scope:** manually imported bank statement credit(s) returned to an originally independently reconciled supplier bank debit. Supports **partial and full return credits**, multiple credits against the same debit, and exact original-invoice attribution. No real transfers, bank API identity verification, automatic bank fee offsets within AP, or overpayment refunds. Separate reviewed bank fee expense postings are supported through `supplier-bank-fees.md`.

## Accounting design

1. An original posted supplier payment uses an independently attested bank-statement **debit**, linked to an approved bank-transfer plan with source-invoice allocations. Posting debits the original AP liability account for each invoice and credits the bank asset for the entire approved payment.
2. A new original **bank statement credit** (same organisation, branch, bank account, memo citing exact original outgoing transaction reference, amount no more than the unreturned original) may be proposed for independent review.
3. Each proposed bank-return record contains **invoice-attributed return allocations** referencing the **specific payment plan allocation**. The sum **must equal the new incoming bank credit**, and each source allocation may never cumulatively receive more than originally paid. Multiple invoice lines are explicitly entered; a single unambiguous invoice may be filled automatically.
4. Only one pending return review can exist for a particular original payment. After an independent HQ officer confirms/rejects it, a new credit may be reviewed. A bank credit cannot be matched twice, and return evidence undergoes AES-GCM integrity, original CSV SHA-256 and bank-row matching checks before approval.
5. Each confirmation creates a **new balanced journal** crediting only the original invoice AP liability account(s) for the attributed amounts, and debiting the original bank ledger asset for the incoming credit. Posting is idempotent. The **original journal is preserved**.
6. The plan moves to `partially_returned` while some of the original payout remains effective, and `reversed` only when all invoice allocations have been returned. A single full-return journal links via `reversal_of` and changes original journal status to `reversed`. When multiple partial journals cumulatively return everything, the original journal remains posted and each return has its own source link; the original and corrections net to zero.
7. Supplier AP ageing as-of a given date, finance invoice balances, supplier-credit limits and capacity for a separately approved new payment plan use **original source payments minus returns posted by that date**, at each specific supplier invoice. This preserves historical accuracy and avoids releasing another invoice's payment capacity.
8. Legacy full returns from migration 0016 remain valid without allocation rows. They are treated as complete original-source returns by invoice, with no rewrite to their original bank or journal records.

## Authorization and security

- Confirmation requires an open accounting period, bank credit receipt no later than posting, company and branch equality, finance and independent HQ roles, and a reviewer distinct from evidence importer, return submitter and original bank settlement poster.
- Source purchase orders, invoices, original bank and new credit transactions, original plan and return request are serialized and locked in consistent order. Matching checks current original-paid remainder again when posting, blocking simultaneous or replayed claims.
- Only 1–30 valid return allocations per transaction are permitted. Each must reference a real source-plan invoice allocation and use a positive amount with exactly two decimals.
- No generic journal reversal is permitted on posted source-bank returns or original supplier payment journals; corrections must remain linked to bank evidence.
- Manual CSV upload does **not prove bank authenticity** even with encryption at rest. Authenticated bank feeds, bank fees, disputed reversals and supplier refunds require further production work.

## Finance UX

Under **Purchasing & Payables → Bank reconciliation → Supplier bank returns**, choose a settled or partially returned supplier payment, an unused matching incoming credit, and the precise original-invoice split. The interface shows how much of the original transfer has already been returned, how much remains and each original invoice's remaining return allowance. Independent HQ review creates an auditable correcting journal.

Automated tests cover full/partial sequential returns, invoice-level allocation accuracy, over-return and double-reference prevention, segregation of duties, exact GL debits/credits, current and historical AP, original journal immutability, and plan-capacity release.
