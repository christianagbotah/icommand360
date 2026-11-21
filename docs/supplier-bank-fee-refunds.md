# iCommand360 — Source-linked bank charge refunds (private staging)

A bank may later reimburse some or all of an **independently approved bank charge**. This workflow records that event using a *new, distinct incoming bank statement credit*, rather than changing the original supplier transfer, bank fee, AP invoice or historical ledger entries. It is a **bank expense correction**, not a supplier-payment return or a refund paid out by iCommand360.

## Operation

1. Confirm the original fee was independently approved under **Purchasing & Payables → Bank reconciliation → Supplier payment bank charges** and has a posted expense/bank journal.
2. Import the original evidence file for the **incoming credit** in the existing statement importer. Its memo must explicitly include the **exact original fee debit transaction reference**, and **refund, refunded, reversal, reimbursement, rebate, or correction**.
3. Open **Bank charge refunds**. Choose the original approved fee and a distinct **unclaimed bank credit on exactly the same company, branch and bank asset account**. The credit may be partial or full, but never more than the original fee less earlier confirmed refunds.
4. Give an explanation and submit. This creates an **audited pending** link only: no journal, AP or bank movement occurs.
5. A **different HQ reviewer** independently reviews evidence. The reviewer cannot be the requester, refund evidence importer, original fee evidence importer or original bank fee approver. Rejection releases the incoming credit claim.
6. Confirmation requires an **open accounting month**, posting date at least as late as the credit and original fee, and integrity checks against the **full AES-256-GCM authenticated original CSV** for both source records. An immutable correcting journal posts:
   - **Debit** original bank asset by refund amount.
   - **Credit** original bank-charge expense by the same amount.
   - Source reference: `SYS-BANK-FEE-REFUND-{id}`.
7. **Multiple partial refunds** are supported against distinct credits; only one pending refund per fee is permitted. Confirm retries are idempotent even after the accounting month is locked. Generic reversal of source-linked refund journals is blocked.
8. In the statement register, claimed incoming credits have `matched_fee_refund` and cannot also be submitted as a supplier-payment return.

## Accounting boundaries and limitations

- **Supplier AP, invoice allocations, credits, supplier ageing and original remittance plans remain untouched.** The original bank charge is **never rewritten**.
- The new entry corrects net bank-charge expense and bank asset; trial balance and income statement reflect that correction.
- CSVs are **manually uploaded**, **not authenticated by a live bank API**. Encryption preserves in-system integrity but cannot establish bank provenance.
- Excess credits, wrong bank, ambiguous source descriptions and tampered evidence are rejected.
- Charge disputes, tax, FX, external account ownership verification and authenticated bank feeds remain future scope.

## Verification

Run `cd backend && DJANGO_TESTING=1 .venv/bin/python manage.py test operations.tests.test_bank_fee_refunds`. Full operations tests, schema check, frontend build, CI and private staging health checks are required before release.
