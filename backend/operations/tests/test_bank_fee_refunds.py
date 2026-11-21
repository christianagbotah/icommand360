"""Regression tests for source-locked bank-charge refunds and AP isolation."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from operations import models
from . import test_bank_fees as fixture


class SupplierBankFeeRefundTests(TestCase):
    setUpTestData = fixture.SupplierBankFeeTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fixture.SupplierBankFeeTests.setUp(self)

    use = fixture.SupplierBankFeeTests.use
    new_supplier = fixture.SupplierBankFeeTests.new_supplier
    supplier = fixture.SupplierBankFeeTests.supplier
    po = fixture.SupplierBankFeeTests.po
    po_approved = fixture.SupplierBankFeeTests.po_approved
    receipt = fixture.SupplierBankFeeTests.receipt
    verify = fixture.SupplierBankFeeTests.verify
    invoice = fixture.SupplierBankFeeTests.invoice
    approve_invoice = fixture.SupplierBankFeeTests.approve_invoice
    setup_payable = fixture.SupplierBankFeeTests.setup_payable
    payment_plan = fixture.SupplierBankFeeTests.payment_plan
    approve_plan = fixture.SupplierBankFeeTests.approve_plan
    match = fixture.SupplierBankFeeTests.match
    confirm = fixture.SupplierBankFeeTests.confirm
    setup_match = fixture.SupplierBankFeeTests.setup_match
    original = fixture.SupplierBankFeeTests.original
    fee_debit = fixture.SupplierBankFeeTests.fee_debit
    submit_fee = fixture.SupplierBankFeeTests.submit_fee
    decide_fee = fixture.SupplierBankFeeTests.decide_fee
    ready = fixture.SupplierBankFeeTests.ready
    import_csv = fixture.SupplierBankFeeTests.import_csv
    statement_entry = fixture.SupplierBankFeeTests.statement_entry
    aging = fixture.SupplierBankFeeTests.aging

    def posted_fee(self):
        plan, invoice, original, rec, journal, entry, fee_id = self.ready()
        posted = self.decide_fee(fee_id)
        self.assertEqual(posted.status_code, 200, posted.data)
        return fee_id, posted.data["journal"], rec, entry, plan

    def credit(self, amount="1.25", ref="BANK-FEE-REFUND-001",
               memo="Bank charge REFUND for BANK-FEE-001",
               direction="credit", bank=None, branch=None, user=None, posted_on=None):
        imported = self.import_csv(
            amount=amount, transaction_ref=ref, direction=direction, memo=memo,
            bank=bank, branch=branch, user=user, posted_on=posted_on,
            source="Bank CSV evidence of a separately reimbursed supplier transfer fee",
        )
        self.assertEqual(imported.status_code, 201, imported.data)
        return self.statement_entry()

    def propose(self, fee, entry, user=None):
        self.use(user or self.clerk)
        return self.api.post("/api/v1/supplier-bank-fee-refunds/", {
            "fee": fee, "bank_entry": entry,
            "reason": "Financial institution has reimbursed the separately debited bank charge",
        }, format="json")

    def review(self, pk, action="confirm", user=None, when=None):
        self.use(user or self.hq2)
        payload = {
            "decision": action,
            "reason": "Independent bank source and original fee journal checked before correction",
        }
        if action == "confirm":
            payload["posting_date"] = (when or self.today).isoformat()
        return self.api.post(
            f"/api/v1/supplier-bank-fee-refunds/{pk}/decision/", payload, format="json"
        )

    def test_partial_refund_posts_bank_debit_original_expense_credit_and_preserves_ap(self):
        fee, charge_journal, rec, entry, plan = self.posted_fee()
        before = self.aging()["totals"]["outstanding"]
        incoming = self.credit()
        sent = self.propose(fee, incoming)
        self.assertEqual(sent.status_code, 201, sent.data)
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        self.assertFalse(sent.data["supplier_ap_affected"])
        result = self.review(sent.data["id"])
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["status"], "confirmed")
        self.assertEqual(result.data["original_fee_journal"], charge_journal)
        self.assertEqual(result.data["evidence_basis"], "ENCRYPTED_MANUAL_BANK_CREDIT_NOT_BANK_API_AUTHENTICATED")
        correcting = models.JournalEntry.objects.get(pk=result.data["journal"])
        self.assertEqual(correcting.status, "posted")
        self.assertIsNone(correcting.reversal_of_id)
        self.assertEqual([
            (leg.account_id, leg.debit, leg.credit)
            for leg in correcting.lines.order_by("line_number")
        ], [
            (self.bank.pk, Decimal("1.25"), Decimal("0.00")),
            (self.expense.pk, Decimal("0.00"), Decimal("1.25")),
        ])
        self.assertEqual(self.aging()["totals"]["outstanding"], before)
        self.assertEqual(models.JournalEntry.objects.get(pk=charge_journal).status, "posted")
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "settled")
        self.assertEqual(models.JournalEntry.objects.count(), 4)
        self.assertTrue(models.AuditEvent.objects.filter(
            resource="SupplierBankFeeRefund", resource_id=str(sent.data["id"]), action="confirm"
        ).exists())

    def test_multiple_partial_refunds_cannot_exceed_original_fee(self):
        fee, charge, rec, original, plan = self.posted_fee()
        a = self.credit(amount="1.25")
        b = self.credit(amount="1.50", ref="BANK-FEE-REFUND-002",
                        memo="Bank REFUND on BANK-FEE-001 corrected")
        c = self.credit(amount="0.01", ref="BANK-FEE-REFUND-003",
                        memo="Bank REFUND of BANK-FEE-001")
        first = self.propose(fee, a)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(self.propose(fee, b).status_code, 400)
        self.assertEqual(self.review(first.data["id"]).status_code, 200)
        second = self.propose(fee, b)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(self.review(second.data["id"]).status_code, 200)
        self.assertEqual(self.propose(fee, c).status_code, 400)
        self.assertEqual(models.SupplierBankFeeRefund.objects.filter(status="confirmed").count(), 2)
        self.assertEqual(models.JournalEntry.objects.count(), 5)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")

    def test_refund_credit_cannot_be_claimed_twice_or_reassigned_to_supplier_payment_return(self):
        fee, charge, rec, original, plan = self.posted_fee()
        incoming = self.credit()
        first = self.propose(fee, incoming)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(self.propose(fee, incoming).status_code, 400)
        self.use(self.clerk)
        return_claim = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": rec, "bank_entry": incoming,
            "reason": "Try to claim bank fee refund as a supplier AP refund"
        }, format="json")
        self.assertEqual(return_claim.status_code, 400, return_claim.data)
        self.assertEqual(self.review(first.data["id"]).status_code, 200)
        self.assertEqual(self.propose(fee, incoming).status_code, 400)
        self.use(self.clerk)
        bank = self.api.get(f"/api/v1/bank-statement-entries/?organisation={self.org.pk}")
        self.assertEqual(bank.status_code, 200, bank.data)
        source = next(x for x in bank.data if x["id"] == incoming)
        self.assertTrue(source["matched"])
        self.assertTrue(source["matched_fee_refund"])
        self.assertFalse(source["matched_return"])

    def test_credit_requires_exact_original_fee_reference_and_incoming_direction(self):
        fee, charge, rec, original, plan = self.posted_fee()
        wrong = (
            ("credit", "Bank REFUND for BANK-FEE-001-FAKE", "BANK-WRONG-REF-01"),
            ("credit", "Bank REFUND for another charge", "BANK-WRONG-REF-02"),
            ("credit", "Bank fee charged for BANK-FEE-001", "BANK-WRONG-REF-03"),
            ("debit", "Bank REFUND for BANK-FEE-001", "BANK-WRONG-REF-04"),
        )
        for direction, memo, ref in wrong:
            bank_entry = self.credit(ref=ref, direction=direction, memo=memo)
            result = self.propose(fee, bank_entry)
            self.assertEqual(result.status_code, 400, result.data)
        self.assertEqual(models.SupplierBankFeeRefund.objects.count(), 0)

    def test_cross_branch_cross_account_future_credit_and_excess_refunds_blocked(self):
        fee, charge, rec, original, plan = self.posted_fee()
        other = models.LedgerAccount.objects.create(
            organisation=self.org, code="1011", name="Other bank", type="asset"
        )
        wrong_account = self.credit(ref="BANK-WRONG-ACCOUNT", bank=other)
        self.assertEqual(self.propose(fee, wrong_account).status_code, 400)
        over = self.credit(amount="2.76", ref="BANK-OVER-FEE-001")
        self.assertEqual(self.propose(fee, over).status_code, 400)
        old = self.credit(amount="0.20", ref="BANK-OLD-FEE-001",
                          posted_on=self.today - timedelta(days=3))
        self.assertEqual(self.propose(fee, old).status_code, 400)

    def test_reviewer_must_be_independent_and_refund_cannot_post_to_locked_month(self):
        fee, charge, rec, original, plan = self.posted_fee()
        refund = self.propose(fee, self.credit())
        self.assertEqual(refund.status_code, 201, refund.data)
        pk = refund.data["id"]
        self.assertEqual(self.review(pk, user=self.clerk).status_code, 403)
        self.assertEqual(self.review(pk, user=self.hq).status_code, 403)
        self.assertEqual(self.review(pk, when=self.today+timedelta(days=1)).status_code, 400)
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(
            locked_at=timezone.now(), locked_by=self.hq
        )
        self.assertEqual(self.review(pk).status_code, 400)
        self.assertEqual(models.SupplierBankFeeRefund.objects.get(pk=pk).status, "pending")

    def test_reject_releases_bank_credit_without_posting(self):
        fee, charge, rec, original, plan = self.posted_fee()
        credit = self.credit()
        first = self.propose(fee, credit)
        self.assertEqual(first.status_code, 201, first.data)
        denied = self.review(first.data["id"], action="reject")
        self.assertEqual(denied.status_code, 200, denied.data)
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        second = self.propose(fee, credit)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(self.review(second.data["id"]).status_code, 200)
        self.assertEqual(models.JournalEntry.objects.count(), 4)

    def test_confirmed_retry_is_idempotent_even_after_month_lock(self):
        fee, charge, rec, original, plan = self.posted_fee()
        incoming = self.credit()
        request = self.propose(fee, incoming)
        first = self.review(request.data["id"])
        self.assertEqual(first.status_code, 200, first.data)
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(
            locked_at=timezone.now(), locked_by=self.hq
        )
        again = self.review(request.data["id"])
        self.assertEqual(again.status_code, 200, again.data)
        self.assertEqual(first.data["journal"], again.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(), 4)

    def test_source_evidence_corruption_blocks_posting(self):
        fee, charge, rec, original, plan = self.posted_fee()
        credit = self.credit()
        req = self.propose(fee, credit)
        statement = models.BankStatementEntry.objects.get(pk=credit).statement
        models.BankStatementImport.objects.filter(pk=statement.pk).update(raw_csv=b"edited")
        failure = self.review(req.data["id"])
        self.assertEqual(failure.status_code, 400, failure.data)
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        self.assertEqual(models.SupplierBankFeeRefund.objects.get(pk=req.data["id"]).status, "pending")

    def test_generic_ledger_reversal_blocked(self):
        fee, charge, rec, original, plan = self.posted_fee()
        req = self.propose(fee, self.credit())
        paid = self.review(req.data["id"])
        self.assertEqual(paid.status_code, 200, paid.data)
        self.use(self.hq)
        result = self.api.post(f"/api/v1/ledger-journals/{paid.data['journal']}/reverse/", {
            "reason": "Try bypassing source-linked bank charge refund audit",
            "entry_date": self.today.isoformat()
        }, format="json")
        self.assertEqual(result.status_code, 400, result.data)
        self.assertEqual(models.JournalEntry.objects.count(), 4)

    def test_foreign_tenant_and_nonfinance_cannot_read_or_post_fee_refunds(self):
        fee, charge, rec, original, plan = self.posted_fee()
        credit = self.credit()
        refund = self.propose(fee, credit)
        self.assertEqual(refund.status_code, 201, refund.data)
        for person in (self.foreign, self.buyer):
            self.use(person)
            self.assertEqual(self.api.get(
                f"/api/v1/supplier-bank-fee-refunds/?organisation={self.org.pk}"
            ).status_code, 403)
            self.assertEqual(self.propose(fee, credit, user=person).status_code, 403)
            self.assertEqual(self.review(refund.data["id"], user=person).status_code, 403)
