"""Source-linked, independent supplier bank-credit returns and dated AP corrections."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from operations import models
from . import test_bank_reconciliation as fixture


class SupplierBankReturnTests(TestCase):
    setUpTestData = fixture.SupplierBankReconciliationTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fixture.SupplierBankReconciliationTests.setUp(self)

    use = fixture.SupplierBankReconciliationTests.use
    new_supplier = fixture.SupplierBankReconciliationTests.new_supplier
    supplier = fixture.SupplierBankReconciliationTests.supplier
    po = fixture.SupplierBankReconciliationTests.po
    po_approved = fixture.SupplierBankReconciliationTests.po_approved
    receipt = fixture.SupplierBankReconciliationTests.receipt
    verify = fixture.SupplierBankReconciliationTests.verify
    invoice = fixture.SupplierBankReconciliationTests.invoice
    approve_invoice = fixture.SupplierBankReconciliationTests.approve_invoice
    setup_payable = fixture.SupplierBankReconciliationTests.setup_payable
    payment_plan = fixture.SupplierBankReconciliationTests.payment_plan
    approve_plan = fixture.SupplierBankReconciliationTests.approve_plan
    import_csv = fixture.SupplierBankReconciliationTests.import_csv
    statement_entry = fixture.SupplierBankReconciliationTests.statement_entry
    match = fixture.SupplierBankReconciliationTests.match
    confirm = fixture.SupplierBankReconciliationTests.confirm
    setup_match = fixture.SupplierBankReconciliationTests.setup_match
    aging = fixture.SupplierBankReconciliationTests.aging

    def original_settlement(self, amount="50.00"):
        plan, invoice, line, debit, match = self.setup_match(amount=amount)
        confirmed = self.confirm(match)
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        return plan, invoice, line, debit, match, confirmed.data["journal"]

    def bank_credit(self, amount="50.00", reference="BANK-RETURN-001",
                    memo="Bank reversal of original BANK-TXN-001 transfer",
                    direction="credit", account=None, user=None, posted_on=None):
        result = self.import_csv(
            plan_ref="REMIT-TEST-001", amount=amount,
            transaction_ref=reference, direction=direction, memo=memo,
            bank=account, user=user, posted_on=posted_on,
            source="Verified finance copy of originating bank reversal CSV",
        )
        self.assertEqual(result.status_code, 201, result.data)
        return self.statement_entry()

    def propose_return(self, match, bank_credit, reason=None, user=None):
        self.use(user or self.clerk)
        return self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": match,
            "bank_entry": bank_credit,
            "reason": reason or "Original outgoing supplier payment has been returned by the bank",
        }, format="json")

    def decide_return(self, pk, decision="confirm", user=None, date=None):
        self.use(user or self.hq)
        body = {
            "decision": decision,
            "reason": "Bank statement credit independently checked against the source debit and ledger",
        }
        if decision == "confirm":
            body["posting_date"] = (date or self.today).isoformat()
        return self.api.post(f"/api/v1/supplier-bank-reversals/{pk}/decision/", body, format="json")

    def prepare_return(self, amount="50.00"):
        plan, invoice, line, debit, match, journal = self.original_settlement(amount=amount)
        credit = self.bank_credit(amount=amount)
        submitted = self.propose_return(match, credit)
        self.assertEqual(submitted.status_code, 201, submitted.data)
        return plan, invoice, line, debit, match, journal, credit, submitted.data["id"]

    def test_full_bank_credit_restores_liability_with_balanced_ap_credit_bank_debit(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        posted = self.decide_return(reversal)
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(posted.data["status"], "confirmed")
        self.assertEqual(posted.data["original_journal"], original)
        self.assertEqual(posted.data["amount"], "50.00")
        self.assertEqual(posted.data["evidence_basis"], "MANUAL_BANK_CREDIT_ATTESTATION_NOT_BANK_API")
        correction = models.JournalEntry.objects.get(pk=posted.data["journal"])
        self.assertEqual(correction.status, "posted")
        self.assertEqual(correction.reversal_of_id, original)
        self.assertEqual(correction.branch_id, self.accra.pk)
        legs = list(correction.lines.all().order_by("line_number"))
        self.assertEqual(len(legs), 2)
        self.assertEqual(legs[0].account_id, self.ap.pk)
        self.assertEqual(legs[0].credit, Decimal("50.00"))
        self.assertEqual(legs[1].account_id, self.bank.pk)
        self.assertEqual(legs[1].debit, Decimal("50.00"))
        self.assertEqual(
            sum((x.debit for x in legs), Decimal("0.00")),
            sum((x.credit for x in legs), Decimal("0.00")),
        )
        self.assertEqual(models.JournalEntry.objects.get(pk=original).status, "reversed")
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "reversed")
        self.assertEqual(models.SupplierPaymentReconciliation.objects.get(pk=match).status, "confirmed")
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")
        self.assertEqual(self.aging()["invoices"][0]["historical_bank_payments"], "50.00")
        self.assertEqual(self.aging()["invoices"][0]["bank_returns"], "50.00")
        self.assertEqual(self.aging()["invoices"][0]["reconciled_payments"], "0.00")
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_pending_return_does_not_touch_any_journal_or_ap(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(models.SupplierBankReversal.objects.get(pk=reversal).status, "pending")
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "settled")

    def test_confirm_retry_is_idempotent_and_second_reversal_blocked(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        first = self.decide_return(reversal)
        self.assertEqual(first.status_code, 200, first.data)
        again = self.decide_return(reversal)
        self.assertEqual(again.status_code, 200, again.data)
        self.assertEqual(first.data["journal"], again.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        self.assertEqual(self.propose_return(match, credit).status_code, 400)
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")
        self.assertEqual(models.SupplierBankReversal.objects.count(), 1)

    def test_bank_credit_must_match_original_transaction_exactly(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        entries = [
            self.bank_credit(amount="49.00", reference="RET-0001"),
            self.bank_credit(reference="RET-0002", memo="Credit unrelated transfer"),
            self.bank_credit(reference="RET-0003", direction="debit"),
        ]
        for entry in entries:
            refused = self.propose_return(match, entry)
            self.assertEqual(refused.status_code, 400, refused.data)
        self.assertEqual(models.SupplierBankReversal.objects.count(), 0)
        self.assertEqual(models.JournalEntry.objects.count(), 2)

    def test_returned_funds_must_arrive_in_original_company_bank_account(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        secondary = models.LedgerAccount.objects.create(
            organisation=self.org, code="1011", name="Bank secondary", type="asset"
        )
        wrong = self.bank_credit(account=secondary)
        self.assertEqual(self.propose_return(match, wrong).status_code, 400)
        self.assertEqual(models.SupplierBankReversal.objects.count(), 0)

    def test_statement_credit_cannot_be_matched_twice_or_replayed_as_debit(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        again = self.propose_return(match, credit)
        self.assertEqual(again.status_code, 400, again.data)
        self.use(self.clerk)
        entries = self.api.get(f"/api/v1/bank-statement-entries/?organisation={self.org.pk}")
        self.assertEqual(entries.status_code, 200, entries.data)
        row = next(e for e in entries.data if e["id"] == credit)
        self.assertTrue(row["matched"])
        self.assertTrue(row["matched_return"])
        self.assertEqual(row["matched_plan"], plan)

    def test_rejected_return_frees_bank_credit_and_preserves_original_payment(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        rejected = self.decide_return(reversal, decision="reject")
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assertEqual(rejected.data["status"], "rejected")
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        later = self.propose_return(match, credit)
        self.assertEqual(later.status_code, 201, later.data)
        self.assertEqual(self.decide_return(later.data["id"]).status_code, 200)
        self.assertEqual(models.SupplierBankReversal.objects.count(), 2)
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_approval_requires_independent_hq_reviewer_not_original_settlement_poster(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(self.decide_return(reversal, user=self.clerk).status_code, 403)
        self.assertEqual(self.decide_return(reversal, user=self.hq2).status_code, 403)
        self.assertEqual(self.decide_return(reversal, user=self.hq).status_code, 200)

    def test_bank_credit_importing_officer_cannot_approve_own_evidence(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        credit = self.bank_credit(user=self.hq)
        request = self.propose_return(match, credit)
        self.assertEqual(request.status_code, 201)
        denied = self.decide_return(request.data["id"], user=self.hq)
        self.assertEqual(denied.status_code, 403, denied.data)
        self.assertEqual(models.JournalEntry.objects.count(), 2)

    def test_future_posting_or_locked_month_blocks_without_partial_correction(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(
            self.decide_return(reversal, date=self.today + timedelta(days=1)).status_code,
            400,
        )
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(
            locked_at=timezone.now(), locked_by=self.hq
        )
        self.assertEqual(self.decide_return(reversal).status_code, 400)
        self.assertEqual(models.SupplierBankReversal.objects.get(pk=reversal).status, "pending")
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "settled")
        self.assertEqual(models.JournalEntry.objects.count(), 2)

    def test_original_and_correcting_bank_journals_both_protected_from_manual_reversal(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        decided = self.decide_return(reversal)
        self.assertEqual(decided.status_code, 200, decided.data)
        for journal_id in (original, decided.data["journal"]):
            self.use(self.hq2)
            denied = self.api.post(f"/api/v1/ledger-journals/{journal_id}/reverse/", {
                "reason": "Attempt to bypass supplier bank evidence workflow",
                "entry_date": self.today.isoformat(),
            }, format="json")
            self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_after_confirmed_return_new_payment_instruction_can_use_restored_capacity(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(self.decide_return(reversal).status_code, 200)
        supplier = models.SupplierInvoice.objects.get(pk=invoice).supplier_id
        next_plan = self.payment_plan(
            supplier, invoice, amount="125.00", reference="REMIT-RETRY-AFTER-RETURN",
        )
        self.assertEqual(next_plan.status_code, 201, next_plan.data)
        self.assertEqual(self.approve_plan(next_plan.data["id"]).status_code, 200)
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")

    def test_original_payment_approval_retry_after_return_remains_idempotent(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(self.decide_return(reversal).status_code, 200)
        result = self.confirm(match)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["journal"], original)
        self.assertTrue(result.data["bank_return_confirmed"])
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_current_invoice_register_shows_returned_bank_payment_not_still_paid(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(self.decide_return(reversal).status_code, 200)
        self.use(self.hq)
        result = self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}")
        self.assertEqual(result.status_code, 200, result.data)
        row = next(x for x in result.data if x["id"] == invoice)
        self.assertEqual(row["net_accrued"], "125.00")
        self.assertEqual(row["reconciled_paid"], "0.00")
        self.assertEqual(row["net_payable"], "125.00")

    def test_unauthorized_roles_and_foreign_tenant_cannot_read_or_create_bank_returns(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        for user in (self.foreign, self.buyer):
            self.use(user)
            result = self.api.get(
                f"/api/v1/supplier-bank-reversals/?organisation={self.org.pk}"
            )
            self.assertEqual(result.status_code, 403, result.data)
            self.assertEqual(self.propose_return(match, credit, user=user).status_code, 403)
        self.assertEqual(self.decide_return(reversal, user=self.foreign).status_code, 403)

    def test_bank_return_restores_liability_only_from_return_date_in_aging(self):
        if self.today.day == 1:
            self.skipTest("Historical test requires same open month.")
        previous = self.today - timedelta(days=1)
        # Import genuinely yesterday-dated CSV; never mutate historical bank rows.
        supplier, order, invoice, line = self.setup_payable()
        source = models.SupplierInvoice.objects.get(pk=invoice)
        models.SupplierInvoice.objects.filter(pk=invoice).update(invoice_date=previous)
        models.JournalEntry.objects.filter(pk=source.journal_id).update(entry_date=previous)
        planned = self.payment_plan(supplier, invoice)
        self.assertEqual(planned.status_code, 201, planned.data)
        plan = planned.data["id"]
        models.SupplierPaymentPlan.objects.filter(pk=plan).update(
            submitted_at=timezone.now() - timedelta(days=1)
        )
        self.assertEqual(self.approve_plan(plan).status_code, 200)
        statement = self.import_csv(posted_on=previous)
        self.assertEqual(statement.status_code, 201, statement.data)
        debit = self.statement_entry()
        matching = self.match(plan, debit)
        self.assertEqual(matching.status_code, 201, matching.data)
        match = matching.data["id"]
        original_posting = self.confirm(match, posting_date=previous)
        self.assertEqual(original_posting.status_code, 200, original_posting.data)
        original = original_posting.data["journal"]
        credit = self.bank_credit()
        review = self.propose_return(match, credit)
        self.assertEqual(review.status_code, 201, review.data)
        self.assertEqual(self.decide_return(review.data["id"]).status_code, 200)
        self.use(self.hq)
        past = self.api.get(
            f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}&as_of={previous.isoformat()}"
        )
        self.assertEqual(past.status_code, 200, past.data)
        self.assertEqual(past.data["totals"]["outstanding"], "75.00")
        self.assertEqual(past.data["invoices"][0]["reconciled_payments"], "50.00")
        self.assertEqual(past.data["invoices"][0]["bank_returns"], "0.00")
        present = self.aging()
        self.assertEqual(present["totals"]["outstanding"], "125.00")
        self.assertEqual(present["invoices"][0]["bank_returns"], "50.00")
        self.assertEqual(present["invoices"][0]["reconciled_payments"], "0.00")

    def test_correcting_bank_credit_never_auto_sends_supplier_refund_or_cash(self):
        plan, invoice, line, debit, match, original, credit, reversal = self.prepare_return()
        self.assertEqual(self.decide_return(reversal).status_code, 200)
        self.assertEqual(models.Payment.objects.count(), 0)
        self.assertEqual(models.SupplierBankReversal.objects.filter(status="confirmed").count(), 1)
        self.assertEqual(models.AuditEvent.objects.filter(
            resource="SupplierBankReversal", action="confirm"
        ).count(), 1)

    def test_corrupt_return_statement_bytes_block_approval_and_cash_change(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        credit = self.bank_credit()
        statement_id = models.BankStatementEntry.objects.get(pk=credit).statement_id
        models.BankStatementImport.objects.filter(pk=statement_id).update(raw_csv=b"modified bank evidence bytes")
        refused = self.propose_return(match, credit)
        self.assertEqual(refused.status_code, 400, refused.data)
        self.assertEqual(models.SupplierBankReversal.objects.count(), 0)
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")

    def test_altered_original_evidence_blocks_return_even_when_credit_matches(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        credit = self.bank_credit()
        original_id = models.BankStatementEntry.objects.get(pk=debit).statement_id
        models.BankStatementImport.objects.filter(pk=original_id).update(raw_csv=b"changed original bank debit")
        denied = self.propose_return(match, credit)
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(models.JournalEntry.objects.count(), 2)
