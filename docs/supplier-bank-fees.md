# iCommand360 — Independently reviewed supplier-payment bank charges

**Scope:** private staging, **separate outgoing bank-fee debit only**, linked to an already confirmed supplier bank transfer (including one subsequently partially or fully returned). The system never sends money, authenticates uploaded statements with a bank, or changes supplier accounts payable for fees.

## How to record a bank charge

1. Under **Purchasing & Payables → Bank reconciliation**, import the original separate bank-exported CSV containing a **debit** for the charge. The source file is AES-256-GCM encrypted before PostgreSQL storage, with an authenticated evidence tag, SHA-256 and immutable imported rows. The memo must unambiguously contain the **exact original outgoing bank transaction reference** and an explicit **fee, charge, commission or levy** descriptor.
2. Open **Supplier payment bank charges**. Choose the independently posted original supplier payment, the **unused bank charge debit** from the same tenant, branch and bank asset account, a posting-enabled **expense account** and a clear reason. The charge may not exceed the original transfer amount in this conservative phase; unusually large or disputed charges require a separate process. The starter chart includes `5700 Bank charges and transfer fees`, available via the existing **Seed accounts** action; nothing is force-overwritten.
3. Submitting creates a pending evidence link and **no GL journal or payable change**.
4. A head-office reviewer different from the fee requester, charge evidence importer and original settlement poster independently checks the banking evidence and confirms or rejects. Review requires an open accounting period, and a posting date no earlier than the fee statement debit or original settlement. Rejections make the bank debit available for a corrected request.
5. Confirmation atomically posts a **debit to bank-charge expense** and **credit to the original bank asset**. The posting has its own source reference `SYS-BANK-FEE-{id}`, original transfer linkage, imported evidence SHA-256, actors and immutable audit event. It does **not** debit or credit supplier payable accounts, alter invoice allocations, move money or falsely mark the original payment paid/returned. The original journal and supplier balances remain intact. Repeated confirmation returns the same journal even after an accounting month has been locked.
6. Financial reporting recognizes the bank charge as an **expense** through the existing trial balance and income statement. The current supplier payable and as-of ageing do not include bank charges. A generic GL reversal of the source-linked fee journal is prohibited. A separately evidenced bank fee refund can post a corrective journal (see `docs/supplier-bank-fee-refunds.md`).

## Safeguards

- The same statement debit can never be both a supplier payment and a bank fee, and one debit cannot be posted as a second bank fee. Active and confirmed claims use source row locks, uniqueness and idempotent posting references. Rejected claims remain audited but do not reserve the debit.
- Both original bank debit and fee debit are checked against **all rows of their original AES-GCM encrypted bank CSV** and the authenticated organisation, branch, bank account and plaintext SHA-256. Source amount, date, direction or description edits invalidate the transaction.
- Tenant/branch finance authorization, independent HQ decisions and active company-owned ledger accounts are mandatory.
- Fees must be recorded separately from returned supplier payments. Partial and full returned credits already have their own AP restoring journals and do not automatically refund bank fees.
- **Bank authenticity is still not established.** Manual uploaded statements, even when encrypted, can be fabricated by an authorized importer. A real bank feed, account ownership verification, fee disputes and verified key escrow are remaining production requirements.

## Automated checks

The focused suite covers balanced expense/bank postings, unchanged supplier AP, duplicate/replay prevention, source description and account matching, cross-company and non-finance isolation, reviewer segregation, locked months, source tampering, separately returned supplier credits and protection from generic GL reversal.
