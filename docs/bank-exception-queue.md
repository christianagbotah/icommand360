# iCommand360 — Bank import coverage and exception dashboard

**Environment:** private staging. This dashboard is a read-only analysis of **manually imported bank statement rows**, not a verification of bank-origin authenticity, statement completeness, external bank balance, or overall company bank reconciliation.

## Finance workflow

Open **Purchasing & Payables → Bank reconciliation → Bank evidence coverage & exception queue**. Select a bank statement posting date range (up to 367 days), ledger bank asset account and classification, then apply. The initial view covers the latest 90 days and the current review/GL state.

The dashboard gives six understandable measures: imported transaction count, posted to supported workflows, pending independent review, unclassified, aged unclassified at least seven calendar days, and integrity/claim alerts. It also shows original imported debits/credits, source files successfully validated, and coverage by bank ledger account.

Supported source-linked workflows are:

- Supplier bank payouts: original outgoing debit, approved journal crediting the bank
- Supplier payment returns: incoming credit, independently approved correcting journal debiting the bank
- Supplier bank charges: separate outgoing debit, independently approved expense/bank journal
- Supplier bank-fee refunds: incoming credit, independently approved bank/expense correction

A statement row is **posted** only if its supporting workflow is confirmed and its corresponding bank asset journal line, direction, amount, journal balance, company, branch and dates match. A **pending** claim has no posted journal. A **claim conflict** arises when more than one active claimant across these workflows references the same row. A **source integrity alert** appears if the full original AES-256-GCM authenticated CSV fails hash or row-by-row validation, or a posted journal fails checks. Rejected claims remain visible in the relevant record's review-attempt count but do not reserve the bank reference.

**Unclassified** means only that the imported row has no current claim in these *supplier* workflows. It may be an entirely legitimate customer receipt, payroll, tax payment or other banking activity that this particular feature does not yet classify. The seven-day indicator is an investigation priority—not a declaration of wrongdoing.

## Accurate reporting and privacy

- Revalidate each imported source file's AES-GCM integrity tag, original SHA-256 and **every** persisted bank transaction against the original file before reporting source integrity. If a source file is corrupt, every imported row from it is visibly flagged, even if a workflow was previously posted.
- Record counts and money totals cover **all source rows in the chosen period**, independent of pagination or status filter. The returned listing is paginated at most 200 rows per page. Limit reports to 10,000 imported rows per date window; large requests must be narrowed rather than silently truncating totals.
- Date filters select **original bank transaction dates**. Posted/pending classification is an explicit **current snapshot**, not an assertion of historical workflow status as of a past date.
- Export verified financial metadata to CSV with the same account/status/date scope and escaping against spreadsheet formula injection. The export never includes original decrypted CSV file bytes, encryption keys, user passwords or unrestricted company data. Exports over 5,000 rows must use a narrower filter.
- Endpoints are **finance-role and tenant/branch scoped**. The dashboard cannot create records, approve claims, reverse any journal, import statements or perform any bank transfer.

## Production boundaries

No bank-specific certified feed, original statement coverage attestation, opening or closing bank balances, statement-period continuity, signed bank records, account ownership verification or bank balance tie-out exists in this phase. This dashboard verifies **internal evidence and source-linked ledger coverage** only, and cannot determine whether uploaded statement files omit bank activity.

Security testing includes unauthorized and foreign-tenant access, source tampering, changed database bank rows, inconsistent posted bank journal legs, overlapping claimants, unclassified/pending/posted states, multiple source rows per file, date/ledger/status filters, CSV formula sanitization, pagination and unchanged supplier AP. All changes are additive and read-only; no new database schema migration is required.
