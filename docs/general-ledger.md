# iCommand360: Double-entry general ledger and consolidated financial reporting

**Milestone:** 20 November 2026
**State:** Private staging foundation, **not** a full statutory accounting or payment solution.

## Accounting design

iCommand360 stores accounting data per legal company (`Organisation`) with every journal attributed to one independently managed operating branch. Head office can consolidate or inspect any branch; a branch finance manager can only see and prepare journals for branches explicitly granted to their account.

The **company-wide chart of accounts** supports asset, liability, equity, revenue and expense account types, subaccounts and account codes unique to each company. Head-office finance can create individual accounts or apply a starter security-company template. The template adds missing records without overriding an existing code/name; it is idempotent and refuses conflicting account types. Branch finance can read the shared chart, not rewrite it.

Journal entries have a unique company reference, an accounting date, an open accounting period, an operating branch, description, author, and 2–50 debit/credit posting lines. Every line has exactly one positive debit or credit (stored as decimal money, two places). Journal creation rejects unbalanced totals, self-offsetting single-account journals, foreign-company accounts, inactive accounts, and accounts unavailable for posting. **Creation saves a draft, not a ledger posting.**

### Controls and roles

| Action | Branch finance | Head-office finance / executive / admin |
|---|---|---|
| Read company chart and accounting-period directory | Yes | Yes |
| Create company account or month | No | Yes |
| Create draft in authorized branch | Yes | Yes |
| Read own branch journals/reports | Yes | Yes |
| Read all branches and consolidate | No | Yes |
| Post draft journal | No | Yes, **not its author** |
| Void unposted draft | Yes, only its author within current branch permissions | Yes |
| Reverse a posted journal | No | Yes, **not its original posting officer** |
| Lock accounting month | No | Yes, after all drafts are posted or voided |

Posting is atomic. The service locks the accounting-period row and the draft journal row, then validates double-entry balance, posting account availability, author/poster separation, permitted date and open month. The original debit/credit lines are not edited by posting. Django admin registers journal records as **read-only** for operational safety; there is no update/delete journal API.

A correction creates an equal and opposite, **separately posted reversing journal** in an open month; it never deletes or overwrites the old journal or its lines. The original record becomes `reversed`, but its historical postings remain in reports until the reversal date. A reversal may be entered after the original month has been locked, but not earlier than the original journal date and never in a locked month. Reverse and original journals are linked by a one-to-one relationship to prevent double reversal.

Accounting-month locking is **permanent in this milestone**. A month with unresolved drafts cannot be locked, and no new journal can be prepared or posted in a locked month.

### Reporting

- **Trial balance**: for company/all branches or an authorized branch as of a selected day. All posted + reversed-status journal lines up to the cutoff contribute. Reports include individual debit/credit **ending balances**, gross debit/credit movement, and a balance integrity indicator.
- **Income statement / branch performance**: posted revenue minus posted expenses within a selected date interval, broken down by operating branch and consolidated for HQ.
- **CSV**: Trial-balance and branch-results exports, with formula-like cell contents escaped for spreadsheet safety.
- The portal displays values in Ghana cedis (**₵**) with thousands separators and two decimals.

There is no fictional seed accounting balance. The starter account **names** do not create money or transactions.

### APIs

| Endpoint | Method | Behavior |
|---|---|---|
| `/api/v1/ledger-accounts/` | GET, POST | Company chart listing / HQ account creation |
| `/api/v1/ledger-accounts/starter/` | POST | Add missing standard chart codes, HQ only |
| `/api/v1/ledger-periods/` | GET, POST | Accounting month directory / HQ open |
| `/api/v1/ledger-periods/<id>/lock/` | POST | Permanently lock month |
| `/api/v1/ledger-journals/` | GET, POST | Scoped journal register / draft creation |
| `/api/v1/ledger-journals/<id>/post/` | POST | Independent HQ posting |
| `/api/v1/ledger-journals/<id>/void/` | POST | Cancel unresolved draft, with reason |
| `/api/v1/ledger-journals/<id>/reverse/` | POST | HQ correcting entry, with reason |
| `/api/v1/ledger-trial-balance/` | GET | Posted-only trial balance |
| `/api/v1/ledger-income-statement/` | GET | Branch and consolidated posted-income report |

The ledger endpoints require an authenticated, CSRF-protected session for writes and check the user's tenant role at the API layer (not just by hiding UI). Financial posting and reversals create `AuditEvent` records.

### Explicit scope boundaries

**No automatic postings yet.** Existing expense approvals, external disbursement references, receivables, payments and payroll do **not** automatically generate general-ledger journal lines. This is an intentional safeguard until accounting mappings, idempotency and reconciliation are implemented and tested. An externally settled expense does not magically become a confirmed bank payment or an accounting posting.

Still required for complete production accounting:

1. Configurable fiscal years, company opening balances, journal numbering sequences and proper branch cost-center hierarchy.
2. Supplier ledger, purchase orders, delivery/receipt, invoices, three-way matching and approvals.
3. Idempotent source-to-GL posting adapters for verified expenses, customer invoices, cash receipts and payroll.
4. Bank statements, reconciliation and verified settlement; tax/VAT/withholding reporting for the relevant jurisdiction.
5. Balance sheet, cash flow statement, retained earnings roll-forward, year-end close and opening balances.
6. HQ finance MFA, formal authorization matrix, period closing reviews, segregation-of-duties across users, per-account permissions and tamper-evident audit storage.
7. Additional PostgreSQL concurrency/load tests, backup restoration drills, audit export and external financial assurance.

Do **not** present the current income statement as the company's final statutory profit or loss until source transactions, journal mappings, reconciliation, and opening balances are complete.
