# iCommand360 — Branch purchasing budget commitments

**Milestone:** 20 November 2026. Private staging only; no bank settlement or automatic budget cash disbursement.

## Policy and workflow

Head-office finance configures monthly spending ceilings for each branch and spending category in **Budgets & Expenses**. Once any monthly allocation exists for a branch, every new purchase order for that branch and month must reference an **active current-month branch-category budget**. No request may point to a foreign company, different branch or old month's allocation. A disabled budget blocks both new linked orders and approval of pending linked orders. Legacy unbudgeted orders remain supported **only if no budget has been configured for that branch in the current month**; an unbudgeted pending order cannot evade a subsequently configured current-month allocation.

When a branch submits a PO, the system captures its exact original approved-order candidate value (sum of decimal-precise, 2-decimal rounded individual lines). The amount is shown under **PO pending**, but does **not** consume available allocation until independently approved by HQ. Rejections and cancellations release pending requests without ever using the budget. An approving officer cannot be the PO author.

HQ approval locks the purchase order and its selected budget row, then checks available capacity:

    available = ceiling - approved_or_settled_operating_expense_requests - approved_purchase_order_commitments

Only if the new PO amount fits the remaining allocation is its status changed to **approved**, with an auditable reference to the budget and exact commitment amount. Approved expense requests perform the same budget-row lock and the same joint remaining-capacity check. HQ cannot lower the budget ceiling beneath already approved PO plus expense commitments.

At month transition, a pending PO cannot be approved using an expired budget. A new budget allocation and new PO are required; no backdating or automatic period rollover.

## Financial semantics

An **approved PO is a purchasing commitment**, not an asset purchase, bank payout, expense journal or supplier invoice. Its full original value continues to consume the monthly budget even after receiving and invoice posting. This conservative encumbrance remains until a future controlled PO close / release workflow is implemented. No automatic release happens on supplier credit notes, quantity corrections, or accrual posting.

Finance budget cards show these distinct figures:
- **Total committed**: approved/externally-settled operating expense allocations **plus** approved POs, exactly once each.
- **Purchase order committed**: approved POs at original approved values.
- **Expense committed**: approved/settled expense allocations only; these are not necessarily GL expenses or bank-verified costs.
- **Pending**: pending expense requests plus pending PO values, not included in committed amounts.
- **PO invoices accrued**: net source-linked posted supplier invoice GL debits **minus** approved supplier credit-note amounts, against the budget-linked PO. These are accounting accruals, **not cash paid**.
- **Committed PO value not yet invoiced**: total PO commitments less net accrued supplier invoice amounts. This is informational and is **not** automatically released to available spending.
- **Available**: ceiling minus all committed amounts, including original PO reservations. No double-counting when receipts are verified or invoices posted.

The budget and PO screens disclose current-month category, available funds, proposed order cost, remaining amount if HQ approves, and separately label unbudgeted POs. Currency is formatted as **₵** with two decimals.

## Security and consistency

- All authorization and budget-ceiling checks run on the backend; browser selections are advisory only.
- Original linked order amounts are recorded at submission and protected from ordinary admin editing. Original PO pricing, receipts, source-linked AP journals and credit notes remain independently audited.
- One active branch budget row is locked whenever approving a PO, adjusting a budget ceiling or approving an expense request. This prevents sequential overcommitment across the two approval paths. PostgreSQL handles row-lock serialization in staging; tests cover successive over-limit approvals and role/tenant isolation.
- A different company or branch budget cannot be selected by ID. Ordinary branch operations officers may see only their granted branch and its allocations; company HQ sees authorized consolidated data.
- All order creation and approval decisions include budget IDs and commitments in company-scoped audit events.

## Limitations and next milestones

- Budgets **are not globally mandatory** in branches with no monthly allocation configured. Headquarters should create monthly allocations to activate enforcement; this avoids silently retrofitting historical unbudgeted purchase orders.
- One PO is assigned to one budget category; line-level cost-center allocation and automatic category derivation from the chart of accounts are not yet implemented. Mixed-category POs should be split into separate purchase orders.
- No PO variation, approved unspent remainder release, full/partial close, cancellation of already approved commitments, forecast reallocation, or purchase carry-forward between months yet.
- Existing ExpenseRequest records and supplier-invoice GL postings represent **different sources**; they are both visible but not automatically reconciled as the same expense. A standalone approved operating-expense request may overlap a separately created PO if users enter duplicates. Cross-source duplicate commitment prevention and source linking remain future work.
- No real cash, bank, mobile-money settlement, VAT certification, invoice tax computation, or stock valuation is implied.
- Production needs audited approvals, capacity/concurrency stress tests on real PostgreSQL, delegated approval matrices, evidence uploads, secure HTTPS and business acceptance testing.
