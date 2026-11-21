"""Bank exception coverage is read-only, scoped, CSV-safe, source authenticated."""
import csv
import io
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from operations import models
from . import test_bank_fee_refunds as fx


class BankReconciliationExceptionTests(TestCase):
    setUpTestData = fx.SupplierBankFeeRefundTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fx.SupplierBankFeeRefundTests.setUp(self)

    use = fx.SupplierBankFeeRefundTests.use
    new_supplier = fx.SupplierBankFeeRefundTests.new_supplier
    supplier = fx.SupplierBankFeeRefundTests.supplier
    po = fx.SupplierBankFeeRefundTests.po
    po_approved = fx.SupplierBankFeeRefundTests.po_approved
    receipt = fx.SupplierBankFeeRefundTests.receipt
    verify = fx.SupplierBankFeeRefundTests.verify
    invoice = fx.SupplierBankFeeRefundTests.invoice
    approve_invoice = fx.SupplierBankFeeRefundTests.approve_invoice
    setup_payable = fx.SupplierBankFeeRefundTests.setup_payable
    payment_plan = fx.SupplierBankFeeRefundTests.payment_plan
    approve_plan = fx.SupplierBankFeeRefundTests.approve_plan
    setup_match = fx.SupplierBankFeeRefundTests.setup_match
    match = fx.SupplierBankFeeRefundTests.match
    confirm = fx.SupplierBankFeeRefundTests.confirm
    original = fx.SupplierBankFeeRefundTests.original
    import_csv = fx.SupplierBankFeeRefundTests.import_csv
    statement_entry = fx.SupplierBankFeeRefundTests.statement_entry
    fee_debit = fx.SupplierBankFeeRefundTests.fee_debit
    submit_fee = fx.SupplierBankFeeRefundTests.submit_fee
    decide_fee = fx.SupplierBankFeeRefundTests.decide_fee
    ready = fx.SupplierBankFeeRefundTests.ready
    posted_fee = fx.SupplierBankFeeRefundTests.posted_fee
    credit = fx.SupplierBankFeeRefundTests.credit
    propose = fx.SupplierBankFeeRefundTests.propose
    review = fx.SupplierBankFeeRefundTests.review
    aging = fx.SupplierBankFeeRefundTests.aging

    def report(self, **query):
        self.use(self.hq)
        suffix = "".join(f"&{k}={v}" for k, v in query.items())
        return self.api.get(
            f"/api/v1/bank-reconciliation-exceptions/?organisation={self.org.pk}{suffix}"
        )

    def row(self, report, ref):
        return next(x for x in report.data["rows"] if x["reference"] == ref)

    def test_empty_report_is_explicitly_unauthenticated_and_has_zero_totals(self):
        result = self.report()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["summary"]["total_rows"], 0)
        self.assertEqual(result.data["summary"]["debit_amount"], "0.00")
        self.assertEqual(result.data["summary"]["credit_amount"], "0.00")
        self.assertEqual(result.data["source_basis"], "MANUALLY_IMPORTED_ENCRYPTED_CSV_NOT_BANK_API_AUTHENTICATED")
        self.assertIn("not", result.data["warning"].lower())
        self.assertEqual(result.data["accounts"], [])

    def test_unclassified_is_not_falsely_called_reconciled_or_fraudulent(self):
        self.assertEqual(self.import_csv(
            transaction_ref="BANK-UNCLASS-001", amount="9.25",
            direction="credit", memo="Receipt from unrelated customer"
        ).status_code, 201)
        result = self.report()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["summary"]["unclassified"], 1)
        self.assertEqual(result.data["summary"]["posted"], 0)
        self.assertEqual(result.data["summary"]["credit_amount"], "9.25")
        row = self.row(result, "BANK-UNCLASS-001")
        self.assertEqual(row["status"], "unclassified")
        self.assertEqual(row["source_integrity"], "verified")
        self.assertIsNone(row["journal"])
        self.assertEqual(result.data["summary"]["verified_imports"], 1)

    def test_supplier_payment_pending_and_posted_classification_uses_actual_gl(self):
        plan, invoice, line, entry, match = self.setup_match()
        pending = self.report()
        self.assertEqual(self.row(pending, "BANK-TXN-001")["status"], "pending")
        self.assertEqual(pending.data["summary"]["pending"], 1)
        approved = self.confirm(match)
        self.assertEqual(approved.status_code, 200, approved.data)
        posted = self.report()
        row = self.row(posted, "BANK-TXN-001")
        self.assertEqual(row["status"], "posted")
        self.assertEqual(row["workflow"], "supplier_payment")
        self.assertEqual(row["journal"], approved.data["journal"])
        self.assertEqual(posted.data["summary"]["posted_debit"], "50.00")
        self.assertEqual(posted.data["summary"]["posted"], 1)

    def test_bank_charge_pending_and_posted_are_separate_expense_outflows(self):
        plan, invoice, outgoing, rec, gl, charge, fee = self.ready()
        result = self.report()
        self.assertEqual(result.data["summary"]["pending"], 1)
        self.assertEqual(result.data["summary"]["posted"], 1)
        self.assertEqual(self.row(result, "BANK-FEE-001")["workflow"], "bank_charge")
        confirmed = self.decide_fee(fee)
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        result = self.report()
        self.assertEqual(self.row(result, "BANK-FEE-001")["status"], "posted")
        self.assertEqual(result.data["summary"]["posted"], 2)
        self.assertEqual(result.data["summary"]["posted_debit"], "52.75")
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")

    def test_bank_fee_refund_has_separate_incoming_credit_coverage(self):
        fee, original_fee_journal, rec, fee_entry, plan = self.posted_fee()
        credit = self.credit()
        proposed = self.propose(fee, credit)
        self.assertEqual(proposed.status_code, 201, proposed.data)
        self.assertEqual(self.row(self.report(), "BANK-FEE-REFUND-001")["status"], "pending")
        posted = self.review(proposed.data["id"])
        self.assertEqual(posted.status_code, 200, posted.data)
        result = self.report()
        self.assertEqual(self.row(result, "BANK-FEE-REFUND-001")["workflow"], "bank_fee_refund")
        self.assertEqual(self.row(result, "BANK-FEE-REFUND-001")["status"], "posted")
        self.assertEqual(result.data["summary"]["posted_credit"], "1.25")
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")

    def test_source_bank_return_coverage_is_separate_from_supplier_payment(self):
        plan, invoice, outgoing, rec, gl = self.original()
        imported = self.import_csv(
            amount="20.00", direction="credit", transaction_ref="BANK-COVERAGE-RETURN-001",
            memo="Partial bank return of BANK-TXN-001"
        )
        self.assertEqual(imported.status_code, 201, imported.data)
        credit = self.statement_entry()
        self.use(self.clerk)
        proposed = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": rec, "bank_entry": credit,
            "reason": "Credit returned after bank cancelled part of original transfer",
        }, format="json")
        self.assertEqual(proposed.status_code, 201, proposed.data)
        self.assertEqual(self.row(self.report(), "BANK-COVERAGE-RETURN-001")["status"], "pending")
        self.use(self.hq)
        decided = self.api.post(
            f"/api/v1/supplier-bank-reversals/{proposed.data['id']}/decision/",
            {"decision": "confirm", "posting_date": self.today.isoformat(),
             "reason": "Independent return evidence reviewed"},
            format="json"
        )
        self.assertEqual(decided.status_code, 200, decided.data)
        result = self.report()
        self.assertEqual(self.row(result, "BANK-COVERAGE-RETURN-001")["status"], "posted")
        self.assertEqual(self.row(result, "BANK-COVERAGE-RETURN-001")["workflow"], "supplier_return")
        self.assertEqual(result.data["summary"]["posted_credit"], "20.00")

    def test_encrypted_evidence_tamper_cannot_be_silently_reported_as_verified(self):
        self.assertEqual(self.import_csv(
            transaction_ref="BANK-INTEGRITY-001", amount="10.00"
        ).status_code, 201)
        record = models.BankStatementImport.objects.get()
        models.BankStatementImport.objects.filter(pk=record.pk).update(raw_csv=b"not-encrypted-source")
        result = self.report()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["summary"]["failed_imports"], 1)
        self.assertEqual(result.data["summary"]["integrity_alert"], 1)
        self.assertEqual(self.row(result, "BANK-INTEGRITY-001")["source_integrity"], "failed")

    def test_changed_imported_amount_is_detected_against_unmodified_source(self):
        self.assertEqual(self.import_csv(
            transaction_ref="BANK-MUTATED-001", amount="10.00"
        ).status_code, 201)
        models.BankStatementEntry.objects.filter(
            transaction_ref="BANK-MUTATED-001"
        ).update(amount=Decimal("11.00"))
        result = self.report()
        self.assertEqual(result.data["summary"]["integrity_alert"], 1)
        self.assertEqual(result.data["summary"]["failed_imports"], 1)

    def test_inconsistent_posted_gl_is_flagged_as_an_integrity_alert(self):
        plan, invoice, line, debit, rec = self.setup_match()
        posted = self.confirm(rec)
        self.assertEqual(posted.status_code, 200, posted.data)
        original = models.JournalEntry.objects.get(pk=posted.data["journal"])
        models.JournalLine.objects.filter(journal=original, account=self.bank).update(credit=Decimal("49.00"))
        result = self.report()
        self.assertEqual(result.data["summary"]["integrity_alert"], 1)
        self.assertEqual(self.row(result, "BANK-TXN-001")["source_integrity"], "verified")
        self.assertEqual(self.row(result, "BANK-TXN-001")["status"], "integrity_alert")

    def test_cross_workflow_double_claim_is_detected_and_not_marked_posted(self):
        plan, invoice, outgoing, rec, gl, debit, fee = self.ready()
        # Simulate a corrupted cross-table claimant that bypassed model.full_clean.
        models.SupplierBankFeeRefund.objects.create(
            organisation=self.org, branch=self.accra,
            fee=models.SupplierBankFee.objects.get(pk=fee),
            entry=models.BankStatementEntry.objects.get(pk=outgoing),
            reason="Unauthorized overlapping bank credit claim that must be detected",
            submitted_by=self.clerk,
        )
        result = self.report()
        self.assertEqual(result.data["summary"]["claim_conflict"], 1)
        self.assertEqual(self.row(result, "BANK-TXN-001")["status"], "claim_conflict")

    def test_rejected_match_remains_unclassified_with_rejection_count(self):
        plan, invoice, line, debit, match = self.setup_match()
        declined = self.confirm(match, action="reject")
        self.assertEqual(declined.status_code, 200, declined.data)
        record = self.row(self.report(), "BANK-TXN-001")
        self.assertEqual(record["status"], "unclassified")
        self.assertEqual(record["rejected_review_attempts"], 1)
        self.assertIsNone(record["journal"])

    def test_aged_unclassified_rows_are_prioritized_without_fraud_claim(self):
        old = self.today - timedelta(days=9)
        imported = self.import_csv(
            transaction_ref="BANK-AGED-001", amount="6.00", posted_on=old
        )
        self.assertEqual(imported.status_code, 201, imported.data)
        result = self.report(status="aged_unclassified")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["matched_rows"], 1)
        self.assertEqual(result.data["summary"]["aged_unclassified"], 1)
        self.assertGreaterEqual(result.data["rows"][0]["days_since_bank_posting"], 9)

    def test_pagination_and_status_filter_do_not_distort_aggregate_totals(self):
        self.assertEqual(self.import_csv(
            amount="11.00", transaction_ref="BANK-PAGE-001"
        ).status_code, 201)
        self.assertEqual(self.import_csv(
            amount="12.00", transaction_ref="BANK-PAGE-002"
        ).status_code, 201)
        first = self.report(page_size=1)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["summary"]["total_rows"], 2)
        self.assertEqual(first.data["matched_rows"], 2)
        self.assertTrue(first.data["has_next"])
        second = self.report(page_size=1, page=2)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertFalse(second.data["has_next"])
        self.assertNotEqual(first.data["rows"][0]["reference"], second.data["rows"][0]["reference"])
        empty = self.report(status="posted")
        self.assertEqual(empty.data["matched_rows"], 0)
        self.assertEqual(empty.data["summary"]["debit_amount"], "23.00")

    def test_source_date_and_bank_account_filters(self):
        first = self.import_csv(amount="11.00", transaction_ref="BANK-DATE-001",
                                posted_on=self.today - timedelta(days=2))
        self.assertEqual(first.status_code, 201, first.data)
        second = self.import_csv(amount="12.00", transaction_ref="BANK-DATE-002")
        self.assertEqual(second.status_code, 201, second.data)
        selected = self.report(**{"from": self.today.isoformat(), "to": self.today.isoformat(),
                                  "bank_account": self.bank.pk})
        self.assertEqual(selected.status_code, 200, selected.data)
        self.assertEqual(selected.data["summary"]["total_rows"], 1)
        self.assertEqual(selected.data["rows"][0]["reference"], "BANK-DATE-002")

    def test_export_csv_escapes_formula_content_and_never_contains_raw_bank_csv(self):
        imported = self.import_csv(
            transaction_ref="BANK-CSV-EX-001", amount="10.00",
            memo="=2+2 malicious spreadsheet content"
        )
        self.assertEqual(imported.status_code, 201, imported.data)
        self.use(self.hq)
        exported = self.api.get(f"/api/v1/bank-reconciliation-exceptions/?organisation={self.org.pk}&export=csv")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("text/csv", exported["Content-Type"])
        self.assertIn("attachment", exported["Content-Disposition"])
        self.assertEqual(exported["Cache-Control"], "private, no-store")
        rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["description"], "'=2+2 malicious spreadsheet content")
        self.assertNotIn("raw_csv", exported.content.decode("utf-8"))

    def test_foreign_tenant_and_nonfinance_roles_cannot_read_or_export(self):
        self.assertEqual(self.import_csv(
            transaction_ref="BANK-PRIVATE-001", amount="5.00"
        ).status_code, 201)
        for actor in (self.foreign, self.buyer):
            self.use(actor)
            for suffix in ("", "&export=csv"):
                forbidden = self.api.get(
                    f"/api/v1/bank-reconciliation-exceptions/?organisation={self.org.pk}{suffix}"
                )
                self.assertEqual(forbidden.status_code, 403)

    def test_invalid_dates_status_export_and_pagination_rejected_without_leaking_data(self):
        invalid = [
            {"from": self.today.isoformat(), "to": (self.today + timedelta(days=1)).isoformat()},
            {"from": (self.today - timedelta(days=400)).isoformat(), "to": self.today.isoformat()},
            {"status": "fraud"},
            {"page_size": 300},
            {"page": 0},
            {"bank_account": 0},
            {"export": "xlsx"},
        ]
        for params in invalid:
            with self.subTest(params=params):
                result = self.report(**params)
                self.assertEqual(result.status_code, 400, result.data)

    def test_original_bank_csv_multirow_inconsistency_marks_whole_import_untrusted(self):
        extra = f"BANK-ROW-TWO-001,{self.today.isoformat()},credit,2.00,Another independent payment\n"
        uploaded = self.import_csv(
            transaction_ref="BANK-ROW-ONE-001", amount="11.00", extra_rows=extra
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.data)
        report = self.report()
        self.assertEqual(report.data["summary"]["total_rows"], 2)
        self.assertEqual(report.data["summary"]["verified_imports"], 1)
        models.BankStatementEntry.objects.filter(
            transaction_ref="BANK-ROW-TWO-001"
        ).update(amount=Decimal("3.00"))
        failed = self.report()
        self.assertEqual(failed.data["summary"]["failed_imports"], 1)
        self.assertEqual(failed.data["summary"]["integrity_alert"], 2)

    def test_pending_source_with_illegally_linked_journal_is_flagged(self):
        plan, invoice, line, debit, rec = self.setup_match()
        unrelated = models.SupplierInvoice.objects.get(pk=invoice).journal
        models.SupplierPaymentReconciliation.objects.filter(pk=rec).update(
            journal=unrelated, posting_date=self.today
        )
        result = self.report()
        self.assertEqual(result.data["summary"]["integrity_alert"], 1)
        self.assertEqual(self.row(result, "BANK-TXN-001")["status"], "integrity_alert")

    def test_cross_branch_pending_claim_metadata_is_an_integrity_alert(self):
        plan, invoice, line, debit, rec = self.setup_match()
        models.SupplierPaymentReconciliation.objects.filter(pk=rec).update(
            branch=self.foreign_branch
        )
        result = self.report()
        self.assertEqual(result.data["summary"]["integrity_alert"], 1)
        self.assertEqual(self.row(result, "BANK-TXN-001")["status"], "integrity_alert")
