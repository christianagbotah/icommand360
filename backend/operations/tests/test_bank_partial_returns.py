"""Partial independently approved bank returns, original invoice attribution and AP reporting."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from operations import models
from . import test_bank_reversals as fx


class PartialSupplierBankReturnTests(TestCase):
    setUpTestData = fx.SupplierBankReturnTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fx.SupplierBankReturnTests.setUp(self)

    use = fx.SupplierBankReturnTests.use
    new_supplier = fx.SupplierBankReturnTests.new_supplier
    supplier = fx.SupplierBankReturnTests.supplier
    po = fx.SupplierBankReturnTests.po
    po_approved = fx.SupplierBankReturnTests.po_approved
    receipt = fx.SupplierBankReturnTests.receipt
    verify = fx.SupplierBankReturnTests.verify
    invoice = fx.SupplierBankReturnTests.invoice
    approve_invoice = fx.SupplierBankReturnTests.approve_invoice
    setup_payable = fx.SupplierBankReturnTests.setup_payable
    payment_plan = fx.SupplierBankReturnTests.payment_plan
    approve_plan = fx.SupplierBankReturnTests.approve_plan
    import_csv = fx.SupplierBankReturnTests.import_csv
    statement_entry = fx.SupplierBankReturnTests.statement_entry
    match = fx.SupplierBankReturnTests.match
    confirm = fx.SupplierBankReturnTests.confirm
    setup_match = fx.SupplierBankReturnTests.setup_match
    aging = fx.SupplierBankReturnTests.aging
    original_settlement = fx.SupplierBankReturnTests.original_settlement
    bank_credit = fx.SupplierBankReturnTests.bank_credit
    decide_return = fx.SupplierBankReturnTests.decide_return

    def return_request(self, match, amount, bank_ref, allocations=None):
        credit = self.bank_credit(amount=amount, reference=bank_ref)
        self.use(self.clerk)
        request = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": match,
            "bank_entry": credit,
            "reason": "Bank supplied an independently verifiable part-return evidence record",
            **({"allocations": allocations} if allocations is not None else {}),
        }, format="json")
        return request, credit

    def test_partial_bank_credit_posts_only_actual_return_and_preserves_original_payment(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        allocation = models.SupplierPaymentAllocation.objects.get(plan_id=plan)
        request, credit = self.return_request(match, "20.00", "BANK-PARTIAL-201")
        self.assertEqual(request.status_code, 201, request.data)
        self.assertEqual(request.data["allocations"], [{
            "allocation": allocation.pk, "invoice": invoice,
            "invoice_number": models.SupplierInvoice.objects.get(pk=invoice).supplier_invoice_number,
            "amount": "20.00",
        }])
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        confirmed = self.decide_return(request.data["id"])
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "partially_returned")
        self.assertEqual(models.JournalEntry.objects.get(pk=original).status, "posted")
        correction = models.JournalEntry.objects.get(pk=confirmed.data["journal"])
        self.assertIsNone(correction.reversal_of_id)
        self.assertEqual([(l.account_id, l.debit, l.credit) for l in correction.lines.order_by("line_number")], [
            (self.ap.pk, Decimal("0.00"), Decimal("20.00")),
            (self.bank.pk, Decimal("20.00"), Decimal("0.00")),
        ])
        aging = self.aging()
        self.assertEqual(aging["totals"]["outstanding"], "95.00")
        self.assertEqual(aging["invoices"][0]["historical_bank_payments"], "50.00")
        self.assertEqual(aging["invoices"][0]["bank_returns"], "20.00")
        self.assertEqual(aging["invoices"][0]["reconciled_payments"], "30.00")
        self.use(self.hq)
        invoices = self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}")
        row = next(x for x in invoices.data if x["id"] == invoice)
        self.assertEqual(row["reconciled_paid"], "30.00")
        self.assertEqual(row["net_payable"], "95.00")
        self.assertEqual(self.decide_return(request.data["id"]).data["journal"], correction.pk)

    def test_multiple_partial_credits_can_exactly_complete_original_return_without_replay(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        refs = [("20.00", "BANK-PARTIAL-211"), ("10.00", "BANK-PARTIAL-212"), ("20.00", "BANK-PARTIAL-213")]
        for index, (amount, ref) in enumerate(refs):
            submitted, credit = self.return_request(match, amount, ref)
            self.assertEqual(submitted.status_code, 201, submitted.data)
            posted = self.decide_return(submitted.data["id"])
            self.assertEqual(posted.status_code, 200, posted.data)
            self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status,
                             "reversed" if index == 2 else "partially_returned")
            self.assertEqual(posted.data["amount"], amount)
        self.assertEqual(models.JournalEntry.objects.count(), 5)
        self.assertEqual(models.JournalEntry.objects.get(pk=original).status, "posted")
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")
        self.assertEqual(self.aging()["invoices"][0]["bank_returns"], "50.00")
        denied, _ = self.return_request(match, "1.00", "BANK-PARTIAL-214")
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(models.SupplierBankReversal.objects.filter(status="confirmed").count(), 3)

    def test_over_return_rejected_before_posting_with_remaining_source_amount(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        part, _ = self.return_request(match, "30.00", "BANK-PARTIAL-221")
        self.assertEqual(part.status_code, 201)
        self.assertEqual(self.decide_return(part.data["id"]).status_code, 200)
        over, _ = self.return_request(match, "25.00", "BANK-PARTIAL-222")
        self.assertEqual(over.status_code, 400, over.data)
        self.assertEqual(self.aging()["totals"]["outstanding"], "105.00")
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_pending_second_claim_is_blocked_until_first_decided(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        first, _ = self.return_request(match, "10.00", "BANK-PARTIAL-231")
        self.assertEqual(first.status_code, 201, first.data)
        second, _ = self.return_request(match, "10.00", "BANK-PARTIAL-232")
        self.assertEqual(second.status_code, 400, second.data)
        self.assertEqual(models.SupplierBankReversal.objects.count(), 1)
        self.assertEqual(self.decide_return(first.data["id"], decision="reject").status_code, 200)
        allowed, _ = self.return_request(match, "10.00", "BANK-PARTIAL-233")
        self.assertEqual(allowed.status_code, 201, allowed.data)

    def test_full_original_credit_after_partial_return_is_not_silently_double_posted(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        first, _ = self.return_request(match, "20.00", "BANK-PARTIAL-241")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(self.decide_return(first.data["id"]).status_code, 200)
        rest, _ = self.return_request(match, "30.00", "BANK-PARTIAL-242")
        self.assertEqual(rest.status_code, 201, rest.data)
        self.assertEqual(self.decide_return(rest.data["id"]).status_code, 200)
        self.assertEqual(self.decide_return(first.data["id"]).status_code, 200)
        self.assertEqual(models.JournalEntry.objects.count(), 4)
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")

    def test_return_releases_exact_capacity_for_new_approved_payment_instruction(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        first, _ = self.return_request(match, "20.00", "BANK-PARTIAL-251")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(self.decide_return(first.data["id"]).status_code, 200)
        supplier = models.SupplierInvoice.objects.get(pk=invoice).supplier_id
        too_much = self.payment_plan(supplier, invoice, amount="95.01", reference="REMIT-OVER-RETURNED")
        self.assertEqual(too_much.status_code, 400, too_much.data)
        correct = self.payment_plan(supplier, invoice, amount="95.00", reference="REMIT-RETURNED-CAPACITY")
        self.assertEqual(correct.status_code, 201, correct.data)
        self.assertEqual(self.approve_plan(correct.data["id"]).status_code, 200)

    def test_partially_returned_ap_asof_remains_historically_correct(self):
        if self.today.day == 1:
            self.skipTest("Historical as-of test requires same-month prior day")
        previous = self.today - timedelta(days=1)
        supplier, order, invoice, line = self.setup_payable()
        invoice_source = models.SupplierInvoice.objects.get(pk=invoice)
        models.SupplierInvoice.objects.filter(pk=invoice).update(invoice_date=previous)
        models.JournalEntry.objects.filter(pk=invoice_source.journal_id).update(entry_date=previous)
        planned = self.payment_plan(supplier, invoice)
        self.assertEqual(planned.status_code, 201, planned.data)
        plan = planned.data["id"]
        models.SupplierPaymentPlan.objects.filter(pk=plan).update(submitted_at=timezone.now()-timedelta(days=1))
        self.assertEqual(self.approve_plan(plan).status_code, 200)
        outgoing = self.import_csv(posted_on=previous)
        self.assertEqual(outgoing.status_code, 201, outgoing.data)
        entry = self.statement_entry()
        matched = self.match(plan, entry)
        self.assertEqual(matched.status_code, 201, matched.data)
        match = matched.data["id"]
        posted = self.confirm(match, posting_date=previous)
        self.assertEqual(posted.status_code, 200, posted.data)
        first, _ = self.return_request(match, "20.00", "BANK-PARTIAL-261")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(self.decide_return(first.data["id"]).status_code, 200)
        self.use(self.hq)
        history = self.api.get(
            f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}&as_of={previous.isoformat()}"
        )
        self.assertEqual(history.status_code, 200, history.data)
        self.assertEqual(history.data["totals"]["outstanding"], "75.00")
        self.assertEqual(history.data["invoices"][0]["reconciled_payments"], "50.00")
        self.assertEqual(history.data["invoices"][0]["bank_returns"], "0.00")
        self.assertEqual(self.aging()["invoices"][0]["bank_returns"], "20.00")
        self.assertEqual(self.aging()["totals"]["outstanding"], "95.00")

    def test_multi_invoice_partial_return_requires_exact_source_invoice_attribution(self):
        supplier, order1, invoice1, line1 = self.setup_payable()
        supplier, order2, invoice2, line2 = self.setup_payable(
            number="PO-REC-MULTI-02", invoice_number="INV-REC-MULTI-02", supplier=supplier
        )
        planned = self.payment_plan(
            supplier, invoice1, amount="40.00", reference="REMIT-MULTI-001",
            allocations=[{"invoice": invoice1, "amount": "40.00"},
                         {"invoice": invoice2, "amount": "60.00"}],
        )
        self.assertEqual(planned.status_code, 201, planned.data)
        plan = planned.data["id"]
        self.assertEqual(self.approve_plan(plan).status_code, 200)
        bank = self.import_csv(
            amount="100.00", plan_ref="REMIT-MULTI-001", transaction_ref="BANK-MULTI-DEBIT-001"
        )
        self.assertEqual(bank.status_code, 201, bank.data)
        statement_entry = self.statement_entry()
        matched = self.match(plan, statement_entry)
        self.assertEqual(matched.status_code, 201, matched.data)
        match = matched.data["id"]
        self.assertEqual(self.confirm(match).status_code, 200)
        original_allocations = list(models.SupplierPaymentAllocation.objects.filter(plan_id=plan).order_by("pk"))
        credit = self.import_csv(
            amount="25.00", transaction_ref="BANK-MULTI-CREDIT-001",
            direction="credit", memo="Partial bank return of BANK-MULTI-DEBIT-001",
        )
        self.assertEqual(credit.status_code, 201, credit.data)
        incoming = self.statement_entry()
        self.use(self.clerk)
        missing = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": match, "bank_entry": incoming, "reason": "Insufficient attribution for two supplier invoice lines",
        }, format="json")
        self.assertEqual(missing.status_code, 400, missing.data)
        wrong = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": match, "bank_entry": incoming, "reason": "Incorrect sum for source invoice splits",
            "allocations": [{"allocation": original_allocations[0].pk, "amount": "11.00"},
                            {"allocation": original_allocations[1].pk, "amount": "15.00"}],
        }, format="json")
        self.assertEqual(wrong.status_code, 400, wrong.data)
        good = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": match, "bank_entry": incoming, "reason": "Bank returned invoice-attributed partial payment",
            "allocations": [{"allocation": original_allocations[0].pk, "amount": "10.00"},
                            {"allocation": original_allocations[1].pk, "amount": "15.00"}],
        }, format="json")
        self.assertEqual(good.status_code, 201, good.data)
        self.assertEqual(self.decide_return(good.data["id"]).status_code, 200)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "partially_returned")
        aging = self.aging()
        rows = {row["invoice"]: row for row in aging["invoices"]}
        self.assertEqual(rows[invoice1]["reconciled_payments"], "30.00")
        self.assertEqual(rows[invoice1]["bank_returns"], "10.00")
        self.assertEqual(rows[invoice2]["reconciled_payments"], "45.00")
        self.assertEqual(rows[invoice2]["bank_returns"], "15.00")
        self.assertEqual(aging["totals"]["outstanding"], "175.00")

    def test_allocations_for_other_source_plan_are_never_accepted(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        credit = self.bank_credit(amount="10.00", reference="BANK-PARTIAL-271")
        self.use(self.clerk)
        bad = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": match, "bank_entry": credit,
            "reason": "Incorrect source allocation supplied",
            "allocations": [{"allocation": 999999999, "amount": "10.00"}],
        }, format="json")
        self.assertEqual(bad.status_code, 400, bad.data)
        self.assertEqual(models.SupplierBankReversal.objects.count(), 0)


    def test_migration_0016_legacy_full_bank_return_without_allocation_rows_preserves_ap(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        first, _ = self.return_request(match, "50.00", "BANK-LEGACY-FULL-001")
        self.assertEqual(first.status_code, 201, first.data)
        settled = self.decide_return(first.data["id"])
        self.assertEqual(settled.status_code, 200, settled.data)
        # Legacy migration 0016 full-return records had no line allocations.
        models.SupplierBankReturnAllocation.objects.filter(reversal_id=first.data["id"]).delete()
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")
        self.assertEqual(self.aging()["invoices"][0]["bank_returns"], "50.00")
        self.use(self.hq)
        listed = self.api.get(f"/api/v1/supplier-bank-reversals/?organisation={self.org.pk}")
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual(listed.data[0]["allocations"], [])
        blocked, _ = self.return_request(match, "1.00", "BANK-LEGACY-REPLAY-001")
        self.assertEqual(blocked.status_code, 400, blocked.data)

    def test_partial_return_original_ledger_cannot_be_manually_reversed(self):
        plan, invoice, line, debit, match, original = self.original_settlement()
        requested, _ = self.return_request(match, "20.00", "BANK-LOCK-PARTIAL-001")
        self.assertEqual(requested.status_code, 201)
        posted = self.decide_return(requested.data["id"])
        self.assertEqual(posted.status_code, 200, posted.data)
        for source_id in (original, posted.data["journal"]):
            self.use(self.hq2)
            denied = self.api.post(f"/api/v1/ledger-journals/{source_id}/reverse/", {
                "reason": "Attempt generic reversal of a source-linked partial bank return",
                "entry_date": self.today.isoformat()
            }, format="json")
            self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(self.aging()["totals"]["outstanding"], "95.00")
