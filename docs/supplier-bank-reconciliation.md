# iCommand360 — Supplier statement evidence, manual reconciliation and AP settlement

**Status:** Private staging, release 0015. The statement evidence comes from an uploaded CSV. No connected live bank API, direct payment execution, or independent bank authentication is implemented.

## Practical workflow

1. Finance creates a supplier payment plan against **posted and approved supplier invoices**, with exact allocations, and an independent HQ officer approves it. Merely approving this plan **does not pay a supplier**.
2. An authorized finance officer downloads a real source CSV from the bank portal and uploads it into **Purchasing & Payables → Bank reconciliation**. Choose the relevant branch and an active bank **asset ledger account**. The source CSV columns must be exactly:
   `transaction_ref,posted_on,direction,amount,description`.
   - Original UTF-8 source file is at most 256 KiB and up to 100 transactions.
   - Each row has a distinct bank reference (six or more standard characters), date no later than today, debit/credit indicator, positive amount in two decimals, and description.
   - System retains original source bytes privately in PostgreSQL and a SHA-256 digest. The original file is **AES-256-GCM encrypted before it is stored** and is never available via a public URL or general API response; see `docs/bank-evidence-encryption.md`. A repeated file or transaction reference is rejected.
3. Authorized finance selects a previously approved **bank-transfer** plan and one **unmatched outgoing bank debit** with an amount equal to the plan's total. The transaction description must contain the exact remittance plan reference. The company, branch and bank ledger account are independently checked on the backend.
4. A different HQ finance/executive officer reviews the actual evidence, confirms the source bank debit and chooses a date in an **open accounting period** on or after bank posting and the original payable accrual. The reviewer **cannot** be the bank-file importer, match submitter, payment-plan author or original plan approver.
5. Only after HQ confirmation does the system create **one immutable, balanced source-linked journal**, with **debit** to the exact original supplier invoice AP liability account(s) and **credit** to the nominated bank asset account. The original invoice and credit-note journals remain untouched. The approved payment plan changes to `settled`.
6. Payables ageing is recalculated from the original posted AP **less posted supplier credits and independently reconciled, posted settlements** as of the selected reporting date. Pending or approved-but-unexecuted plans do **not** reduce invoice liabilities. The UI labels these settlements **manually statement-reconciled**, not authenticated through a bank API.

## Financial correctness and security

- Row locks serialize AP source changes, supplier credits, bank evidence and settlement confirmation. A bank transaction or approved plan cannot be confirmed twice; rejected requests remain in the audit trail and can be replaced with a new independent review.
- A statement entry must be a **debit** for exactly the planned amount. Invalid CSV, duplicate file, duplicate transaction reference, mismatched memo, inactive or foreign bank account, wrong branch, or overpayment is rejected without partially importing or posting cash.
- An approval retry returns the original source journal without duplicating any financial posting. The statement file's evidence hash, transaction reference and decision officers are recorded in tenant-scoped audit events.
- Manual journal reversal of a source-linked supplier AP settlement is blocked. The independently reviewed **full or partial bank-credit return** workflow is implemented separately (see `docs/supplier-bank-returns.md` and `docs/supplier-partial-bank-returns.md`). Fees, supplier refunds and disputes remain outside scope.
- Once a supplier payment is settled, a later supplier credit is **blocked if it would reduce net AP below already settled amounts**. A partial credit that leaves sufficient net AP can still be independently posted. Supplier refunds and overpayment recovery are not silently handled.
- Direct PSP payouts, imported statement authenticity, automatic bank-origin verification, account ownership checks, statement total-to-bank balance reconciliation, authenticated bank origins, audited encrypted key custody and bank adjustment journals **remain outside this milestone**. Users must not interpret a reviewer signing off a CSV as a live bank confirmation. Do not use this staging workflow as a substitute for official accounting or banking verification.

## Deployment and remaining production gates

- Private loopback-only staging is the current environment. Never expose raw CSV or bank account details through public web, downloads or log messages.
- Require verified bank-API/secure bank statement channel, tamper-evident audit retention, encrypted evidence, signed bank account ownership, bank statement completeness, bank chargeback/refund/reversal management, treasury controls and full UAT before any production financial processing.
- Country currency display uses **₵**, while backend integration code is GHS when required; all financial computations use exact Decimal values.
