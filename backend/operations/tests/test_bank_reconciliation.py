"""CSV-backed, independent supplier payment evidence reconciliation and AP postings."""
import base64
from io import StringIO
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from datetime import timedelta
from decimal import Decimal
from django.core.cache import cache
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from operations import models
from . import test_procurement as fixture


class SupplierBankReconciliationTests(TestCase):
    setUpTestData = fixture.ProcurementTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fixture.ProcurementTests.setUp(self)
        self.bank = models.LedgerAccount.objects.create(
            organisation=self.org, code="1010", name="Bank - operating account",
            type="asset"
        )
    use = fixture.ProcurementTests.use
    new_supplier = fixture.ProcurementTests.new_supplier
    supplier = fixture.ProcurementTests.supplier
    po = fixture.ProcurementTests.po
    po_approved = fixture.ProcurementTests.po_approved
    receipt = fixture.ProcurementTests.receipt
    verify = fixture.ProcurementTests.verify
    invoice = fixture.ProcurementTests.invoice
    approve_invoice = fixture.ProcurementTests.approve_invoice

    def setup_payable(self, number="PO-REC-001", invoice_number="INV-REC-001", supplier=None):
        supplier = supplier or self.supplier()
        order = self.po(supplier,number=number)
        self.assertEqual(order.status_code,201,order.data)
        self.po_approved(order.data["id"])
        delivery = self.receipt(order.data["id"],order.data["lines"][0]["id"],number="GR-"+number)
        self.assertEqual(delivery.status_code,201,delivery.data)
        self.assertEqual(self.verify(delivery.data["id"]).status_code,200)
        bill = self.invoice(order.data["id"],order.data["lines"][0]["id"],number=invoice_number)
        self.assertEqual(bill.status_code,201,bill.data)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,200)
        return supplier,order.data["id"],bill.data["id"],bill.data["lines"][0]["id"]

    def payment_plan(self,supplier,invoice,amount="50.00",reference="REMIT-TEST-001",
                     user=None,allocations=None):
        self.use(user or self.clerk)
        return self.api.post("/api/v1/supplier-payment-plans/",{
            "organisation":self.org.pk,"branch":self.accra.pk,
            "supplier":supplier,"reference":reference,
            "purpose":"External supplier payment under independently verified three way match",
            "channel":"bank_transfer","planned_date":self.today.isoformat(),
            "allocations":allocations or [{"invoice":invoice,"amount":amount}]
        },format="json")

    def approve_plan(self,plan,user=None):
        self.use(user or self.hq)
        return self.api.post(f"/api/v1/supplier-payment-plans/{plan}/decision/",{
            "decision":"approve"
        },format="json")

    def import_csv(self,plan_ref="REMIT-TEST-001",amount="50.00",
                   transaction_ref="BANK-TXN-001",direction="debit",
                   memo=None,bank=None,branch=None,source="ABC Bank signed CSV export",
                   user=None,posted_on=None,extra_rows=""):
        self.use(user or self.clerk)
        memo = memo or f"Transfer {plan_ref} supplier settlement"
        date = (posted_on or self.today).isoformat()
        raw = (
            "transaction_ref,posted_on,direction,amount,description\n"+
            f"{transaction_ref},{date},{direction},{amount},{memo}\n"+extra_rows
        )
        return self.api.post("/api/v1/bank-statement-imports/",{
            "organisation":self.org.pk,"branch":(branch or self.accra).pk,
            "bank_account":(bank or self.bank).pk,
            "source_label":source,
            "statement_file":SimpleUploadedFile("bank-export.csv",raw.encode("utf-8"),content_type="text/csv")
        },format="multipart")

    def statement_entry(self):
        self.use(self.clerk)
        result=self.api.get(f"/api/v1/bank-statement-entries/?organisation={self.org.pk}")
        self.assertEqual(result.status_code,200,result.data)
        return result.data[0]["id"]

    def match(self,plan,entry,user=None):
        self.use(user or self.clerk)
        return self.api.post("/api/v1/supplier-payment-reconciliations/",{
            "plan":plan,"bank_entry":entry
        },format="json")

    def confirm(self,rec,user=None,action="confirm",posting_date=None):
        self.use(user or self.hq2)
        payload={"decision":action,"reason":"External bank statement reviewed against approved remittance and invoice sources"}
        if action=="confirm":payload["posting_date"]=(posting_date or self.today).isoformat()
        return self.api.post(f"/api/v1/supplier-payment-reconciliations/{rec}/decision/",payload,format="json")

    def setup_match(self,amount="50.00"):
        supplier,po,invoice,line=self.setup_payable()
        plan=self.payment_plan(supplier,invoice,amount)
        self.assertEqual(plan.status_code,201,plan.data)
        approved=self.approve_plan(plan.data["id"])
        self.assertEqual(approved.status_code,200,approved.data)
        statement=self.import_csv(amount=amount)
        self.assertEqual(statement.status_code,201,statement.data)
        entry=self.statement_entry()
        match=self.match(plan.data["id"],entry)
        self.assertEqual(match.status_code,201,match.data)
        return plan.data["id"],invoice,line,entry,match.data["id"]

    def aging(self):
        self.use(self.hq)
        response=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(response.status_code,200,response.data)
        return response.data

    def test_independent_confirmation_posts_one_balanced_bank_ap_journal(self):
        plan,invoice,line,entry,match=self.setup_match()
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")
        confirmed=self.confirm(match)
        self.assertEqual(confirmed.status_code,200,confirmed.data)
        self.assertEqual(confirmed.data["status"],"confirmed")
        self.assertEqual(confirmed.data["reconciliation_basis"],"MANUAL_STATEMENT_ATTESTATION_NOT_BANK_API")
        journal=models.JournalEntry.objects.get(pk=confirmed.data["journal"])
        self.assertEqual(journal.status,"posted")
        self.assertEqual(journal.branch_id,self.accra.pk)
        legs=list(journal.lines.order_by("line_number"))
        self.assertEqual(len(legs),2)
        self.assertEqual(legs[0].account_id,self.ap.pk)
        self.assertEqual(legs[0].debit,Decimal("50.00"))
        self.assertEqual(legs[1].account_id,self.bank.pk)
        self.assertEqual(legs[1].credit,Decimal("50.00"))
        self.assertEqual(sum((x.debit for x in legs),Decimal("0")),sum((x.credit for x in legs),Decimal("0")))
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status,"settled")
        self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")
        self.assertEqual(self.aging()["invoices"][0]["reconciled_payments"],"50.00")
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertEqual(models.JournalEntry.objects.count(),2)

    def test_unapproved_evidence_match_never_reduces_payables(self):
        plan,invoice,line,entry,match=self.setup_match()
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")
        self.assertEqual(models.JournalEntry.objects.count(),1)
        record=models.SupplierPaymentReconciliation.objects.get(pk=match)
        self.assertIsNone(record.journal_id)
        self.assertEqual(record.status,"pending")
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status,"approved")

    def test_idempotent_confirmation_and_no_bank_duplicate_posting(self):
        plan,invoice,line,entry,match=self.setup_match()
        first=self.confirm(match)
        self.assertEqual(first.status_code,200,first.data)
        second=self.confirm(match)
        self.assertEqual(second.status_code,200,second.data)
        self.assertEqual(second.data["journal"],first.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(),2)
        self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")
        self.assertEqual(self.match(plan,entry).status_code,400)
        self.assertEqual(models.SupplierPaymentReconciliation.objects.count(),1)

    def test_imported_statement_is_private_and_not_bank_authenticated(self):
        plan,invoice,line,entry,match=self.setup_match()
        source=models.BankStatementImport.objects.get()
        # The original CSV is AES-GCM encrypted before any database write.
        from operations.bank_evidence_crypto import verify_statement
        self.assertTrue(bytes(source.raw_csv).startswith(b"ICB1:"))
        self.assertNotIn(b"BANK-TXN-001",bytes(source.raw_csv))
        self.assertIn(b"BANK-TXN-001",verify_statement(source))
        self.assertEqual(len(source.sha256),64)
        self.assertEqual(source.row_count,1)
        self.use(self.clerk)
        result=self.api.get(f"/api/v1/bank-statement-imports/?organisation={self.org.pk}")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data[0]["source"],"MANUAL_UPLOADED_CSV_NOT_BANK_API_VERIFIED")
        self.assertNotIn("raw_csv",result.data[0])
        self.assertNotIn("bank_details",result.data[0])
        self.assertFalse(models.SupplierPaymentPlan.objects.get(pk=plan).status=="settled")

    def test_duplicate_original_csv_or_transaction_reference_is_rejected(self):
        original=self.import_csv()
        self.assertEqual(original.status_code,201,original.data)
        self.assertEqual(self.import_csv().status_code,400)
        self.assertEqual(self.import_csv(transaction_ref="BANK-TXN-001",amount="51.00").status_code,400)
        self.assertEqual(models.BankStatementImport.objects.count(),1)
        self.assertEqual(models.BankStatementEntry.objects.count(),1)

    def test_malformed_csv_and_invalid_bank_account_blocked(self):
        cash=models.LedgerAccount.objects.create(
            organisation=self.org,code="1000",name="Cash till",type="asset"
        )
        self.assertEqual(self.import_csv(bank=cash).status_code,400)
        for amt in ("-1","NaN","Infinity","1.001","0"):
            self.assertEqual(self.import_csv(amount=amt).status_code,400,amt)
        self.assertEqual(self.import_csv(direction="withdrawal").status_code,400)
        self.assertEqual(self.import_csv(transaction_ref="a").status_code,400)
        self.assertEqual(self.import_csv(posted_on=self.today+timedelta(days=1)).status_code,400)
        self.assertEqual(models.BankStatementEntry.objects.count(),0)

    def test_duplicate_reference_inside_same_csv_is_atomic(self):
        result=self.import_csv(extra_rows=f"BANK-TXN-001,{self.today.isoformat()},debit,1.00,Duplicate bank reference\n")
        self.assertEqual(result.status_code,400,result.data)
        self.assertEqual(models.BankStatementImport.objects.count(),0)
        self.assertEqual(models.BankStatementEntry.objects.count(),0)

    def test_wrong_amount_credit_or_memo_cannot_match_approved_plan(self):
        supplier,po,invoice,line=self.setup_payable()
        plan=self.payment_plan(supplier,invoice)
        self.assertEqual(self.approve_plan(plan.data["id"]).status_code,200)
        a=self.import_csv(amount="48.00")
        self.assertEqual(a.status_code,201)
        self.assertEqual(self.match(plan.data["id"],self.statement_entry()).status_code,400)
        b=self.import_csv(direction="credit",transaction_ref="BANK-TXN-002")
        self.assertEqual(b.status_code,201)
        self.assertEqual(self.match(plan.data["id"],self.statement_entry()).status_code,400)
        c=self.import_csv(memo="Wrong supplier reference XYZ",transaction_ref="BANK-TXN-003")
        self.assertEqual(c.status_code,201)
        self.assertEqual(self.match(plan.data["id"],self.statement_entry()).status_code,400)
        self.assertEqual(models.SupplierPaymentReconciliation.objects.count(),0)

    def test_nonbank_payment_channels_are_not_statement_reconciled(self):
        supplier,po,invoice,line=self.setup_payable()
        self.use(self.clerk)
        plan=self.api.post("/api/v1/supplier-payment-plans/",{
            "organisation":self.org.pk,"branch":self.accra.pk,"supplier":supplier,
            "reference":"REMIT-TEST-001","purpose":"Mobile money payment scheduled against approved AP",
            "channel":"mobile_money","planned_date":self.today.isoformat(),
            "allocations":[{"invoice":invoice,"amount":"50.00"}]
        },format="json")
        self.assertEqual(plan.status_code,201,plan.data)
        self.assertEqual(self.approve_plan(plan.data["id"]).status_code,200)
        self.assertEqual(self.import_csv().status_code,201)
        self.assertEqual(self.match(plan.data["id"],self.statement_entry()).status_code,400)

    def test_independence_of_bank_importer_plan_approver_and_match_proposer(self):
        plan,invoice,line,entry,match=self.setup_match()
        self.assertEqual(self.confirm(match,user=self.clerk).status_code,403)
        self.assertEqual(self.confirm(match,user=self.hq).status_code,403)
        self.assertEqual(self.confirm(match,user=self.hq2).status_code,200)

    def test_locked_accounting_period_prevents_bank_settlement_posting(self):
        plan,invoice,line,entry,match=self.setup_match()
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(
            locked_at=timezone.now(),locked_by=self.hq
        )
        self.assertEqual(self.confirm(match).status_code,400)
        self.assertEqual(models.SupplierPaymentReconciliation.objects.get(pk=match).status,"pending")
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_rejected_match_can_be_replaced_without_reusing_journal(self):
        plan,invoice,line,entry,match=self.setup_match()
        rejected=self.confirm(match,action="reject")
        self.assertEqual(rejected.status_code,200,rejected.data)
        self.assertEqual(rejected.data["status"],"rejected")
        self.assertEqual(models.JournalEntry.objects.count(),1)
        reroute=self.match(plan,entry)
        self.assertEqual(reroute.status_code,201,reroute.data)
        self.assertEqual(self.confirm(reroute.data["id"]).status_code,200)
        self.assertEqual(models.SupplierPaymentReconciliation.objects.count(),2)
        self.assertEqual(models.JournalEntry.objects.count(),2)

    def test_confirmed_bank_payment_cannot_be_manually_reversed(self):
        plan,invoice,line,entry,match=self.setup_match()
        r=self.confirm(match)
        self.assertEqual(r.status_code,200,r.data)
        self.use(self.hq)
        reverse=self.api.post(f"/api/v1/ledger-journals/{r.data['journal']}/reverse/",{
            "reason":"Attempt to reverse source bank AP directly",
            "entry_date":self.today.isoformat()
        },format="json")
        self.assertEqual(reverse.status_code,400,reverse.data)
        self.assertEqual(models.JournalEntry.objects.count(),2)

    def test_supplier_credit_below_settled_AP_is_blocked(self):
        plan,invoice,line,entry,match=self.setup_match(amount="100.00")
        self.assertEqual(self.confirm(match).status_code,200)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice,"supplier_credit_number":"CN-SETTLEMENT-001",
            "issued_on":self.today.isoformat(),
            "reason":"Supplier corrected four units of billed consumption",
            "lines":[{"invoice_line":line,"quantity":"4.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        attempt=self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json")
        self.assertEqual(attempt.status_code,400,attempt.data)
        self.assertEqual(models.SupplierCreditNote.objects.get(pk=credit.data["id"]).status,"pending")
        self.assertEqual(self.aging()["totals"]["outstanding"],"25.00")

    def test_smaller_postsettlement_credit_reduces_only_remaining_unpaid_amount(self):
        plan,invoice,line,entry,match=self.setup_match(amount="50.00")
        self.assertEqual(self.confirm(match).status_code,200)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice,"supplier_credit_number":"CN-SETTLEMENT-002",
            "issued_on":self.today.isoformat(),
            "reason":"Supplier corrected one unit of billed consumption",
            "lines":[{"invoice_line":line,"quantity":"1.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        approved=self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json")
        self.assertEqual(approved.status_code,200,approved.data)
        self.assertEqual(self.aging()["totals"]["outstanding"],"62.50")
        self.assertEqual(models.JournalEntry.objects.count(),3)

    def test_payment_plan_capacity_uses_confirmed_settlements(self):
        plan,invoice,line,entry,match=self.setup_match(amount="100.00")
        self.assertEqual(self.confirm(match).status_code,200)
        supplier_id=models.SupplierInvoice.objects.get(pk=invoice).supplier_id
        another=self.payment_plan(supplier_id,invoice,"26.00",reference="REMIT-SECOND-001")
        self.assertEqual(another.status_code,400,another.data)
        allowed=self.payment_plan(supplier_id,invoice,"25.00",reference="REMIT-SECOND-002")
        self.assertEqual(allowed.status_code,201,allowed.data)
        self.assertEqual(self.approve_plan(allowed.data["id"]).status_code,200)

    def test_reconciler_cannot_post_to_foreign_bank_account_or_tenant(self):
        plan,invoice,line,entry,match=self.setup_match()
        foreign_bank=models.LedgerAccount.objects.create(
            organisation=self.foreign_org,code="1010",name="Foreign bank",type="asset"
        )
        self.assertEqual(self.import_csv(bank=foreign_bank,transaction_ref="OTHER-TXN-001").status_code,400)
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/bank-statement-imports/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/supplier-payment-reconciliations/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(self.confirm(match,user=self.foreign).status_code,403)

    def test_approved_remittance_has_no_paid_state_before_bank_review(self):
        supplier,po,invoice,line=self.setup_payable()
        plan=self.payment_plan(supplier,invoice)
        self.assertEqual(self.approve_plan(plan.data["id"]).status_code,200)
        self.use(self.clerk)
        rows=self.api.get(f"/api/v1/supplier-payment-plans/?organisation={self.org.pk}")
        self.assertEqual(rows.status_code,200,rows.data)
        self.assertEqual(rows.data[0]["bank_reconciled"],False)
        self.assertEqual(rows.data[0]["bank_api_verified"],False)
        self.assertEqual(rows.data[0]["ledger_posted"],False)
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")

    def test_multi_invoice_multi_liability_gl_balances(self):
        supplier,po,invoice,line=self.setup_payable()
        _,po2,invoice2,line2=self.setup_payable(
            number="PO-REC-002",invoice_number="INV-REC-002",supplier=supplier
        )
        plan=self.payment_plan(supplier,invoice,allocations=[
            {"invoice":invoice,"amount":"40.00"},
            {"invoice":invoice2,"amount":"60.00"},
        ],reference="REMIT-TEST-001")
        self.assertEqual(plan.status_code,201,plan.data)
        self.assertEqual(self.approve_plan(plan.data["id"]).status_code,200)
        self.assertEqual(self.import_csv(amount="100.00").status_code,201)
        result=self.match(plan.data["id"],self.statement_entry())
        self.assertEqual(result.status_code,201,result.data)
        confirmed=self.confirm(result.data["id"])
        self.assertEqual(confirmed.status_code,200,confirmed.data)
        legs=list(models.JournalLine.objects.filter(journal_id=confirmed.data["journal"]).order_by("line_number"))
        self.assertEqual(len(legs),3)
        self.assertEqual(sum((x.debit for x in legs),Decimal("0")),Decimal("100.00"))
        self.assertEqual(sum((x.credit for x in legs),Decimal("0")),Decimal("100.00"))
        self.assertEqual(self.aging()["totals"]["outstanding"],"150.00")

    def test_prior_asof_date_does_not_deduct_future_bank_settlement(self):
        if self.today.day == 1:
            self.skipTest("Prior day falls in a different accounting period.")
        plan,invoice,line,entry,match=self.setup_match()
        earlier=self.today-timedelta(days=1)
        source=models.SupplierInvoice.objects.get(pk=invoice)
        models.SupplierInvoice.objects.filter(pk=invoice).update(invoice_date=earlier)
        models.JournalEntry.objects.filter(pk=source.journal_id).update(entry_date=earlier)
        self.assertEqual(self.confirm(match).status_code,200)
        self.use(self.hq)
        old=self.api.get(
            f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}&as_of={earlier.isoformat()}"
        )
        self.assertEqual(old.status_code,200,old.data)
        self.assertEqual(old.data["totals"]["outstanding"],"125.00")
        self.assertEqual(old.data["invoices"][0]["reconciled_payments"],"0.00")
        self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")

    def test_future_settlement_date_rejected_without_ledger_change(self):
        plan,invoice,line,entry,match=self.setup_match()
        refused=self.confirm(match,posting_date=self.today+timedelta(days=1))
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status,"approved")

    def test_explicit_reviewer_cannot_be_evidence_importer_even_if_hq(self):
        supplier,po,invoice,line=self.setup_payable()
        plan=self.payment_plan(supplier,invoice)
        self.assertEqual(plan.status_code,201)
        self.assertEqual(self.approve_plan(plan.data["id"]).status_code,200)
        imported=self.import_csv(user=self.hq2)
        self.assertEqual(imported.status_code,201,imported.data)
        match=self.match(plan.data["id"],self.statement_entry())
        self.assertEqual(match.status_code,201,match.data)
        denied=self.confirm(match.data["id"],user=self.hq2)
        self.assertEqual(denied.status_code,403,denied.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_supplier_invoice_register_displays_actual_unpaid_after_settlement(self):
        plan,invoice,line,entry,match=self.setup_match()
        self.assertEqual(self.confirm(match).status_code,200)
        self.use(self.hq)
        result=self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}")
        self.assertEqual(result.status_code,200,result.data)
        row=next(x for x in result.data if x["id"]==invoice)
        self.assertEqual(row["total"],"125.00")
        self.assertEqual(row["net_accrued"],"125.00")
        self.assertEqual(row["reconciled_paid"],"50.00")
        self.assertEqual(row["net_payable"],"75.00")

    def test_stored_statement_hash_must_match_original_bytes_at_hq_posting(self):
        plan,invoice,line,entry,match=self.setup_match()
        statement_id=models.BankStatementEntry.objects.get(pk=entry).statement_id
        models.BankStatementImport.objects.filter(pk=statement_id).update(
            raw_csv=b"statement content unexpectedly modified"
        )
        attempted=self.confirm(match)
        self.assertEqual(attempted.status_code,400,attempted.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status,"approved")
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")

    def test_modified_bank_transaction_amount_cannot_be_posted_against_valid_ciphertext(self):
        plan,invoice,line,entry,match=self.setup_match()
        models.BankStatementEntry.objects.filter(pk=entry).update(amount=Decimal("49.00"))
        denied=self.confirm(match)
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")

    def test_statement_additional_imported_row_must_exist_in_original_ciphertext(self):
        plan,invoice,line,entry,match=self.setup_match()
        original=models.BankStatementEntry.objects.get(pk=entry)
        models.BankStatementEntry.objects.create(
            statement=original.statement,organisation=original.organisation,
            branch=original.branch,bank_account=original.bank_account,
            transaction_ref="INJECTED-TXN-002",posted_on=original.posted_on,
            direction="credit",amount=Decimal("1.00"),
            description="A bank record inserted without the original evidence"
        )
        refused=self.confirm(match)
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_legacy_unencrypted_statement_must_be_migrated_before_hq_posting(self):
        from operations.bank_evidence_crypto import verify_statement
        plan,invoice,line,entry,match=self.setup_match()
        record=models.BankStatementImport.objects.get()
        raw=verify_statement(record)
        models.BankStatementImport.objects.filter(pk=record.pk).update(raw_csv=raw)
        refused=self.confirm(match)
        self.assertEqual(refused.status_code,400,refused.data)
        out=StringIO()
        call_command("secure_bank_evidence",stdout=out)
        self.assertIn("1 legacy",out.getvalue())
        self.assertEqual(bytes(models.BankStatementImport.objects.get().raw_csv),raw)
        with self.assertRaises(CommandError):
            call_command("secure_bank_evidence","--fail-if-legacy",stdout=StringIO())
        call_command("secure_bank_evidence","--apply",stdout=StringIO())
        encrypted=models.BankStatementImport.objects.get()
        self.assertTrue(bytes(encrypted.raw_csv).startswith(b"ICB1:"))
        self.assertNotIn(b"BANK-TXN-001",bytes(encrypted.raw_csv))
        self.assertEqual(verify_statement(encrypted),raw)
        posted=self.confirm(match)
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")

    def test_old_statement_key_can_be_rotated_without_losing_source_links(self):
        from operations.bank_evidence_crypto import evidence_key_id
        import os
        old="initial:"+base64.urlsafe_b64encode(b"o"*32).decode("ascii")
        new="rotated:"+base64.urlsafe_b64encode(b"n"*32).decode("ascii")
        with patch.dict(os.environ,{"IC_BANK_EVIDENCE_KEYS":old}):
            plan,invoice,line,entry,match=self.setup_match()
            record=models.BankStatementImport.objects.get()
            self.assertEqual(evidence_key_id(record.raw_csv),"initial")
        before=models.BankStatementImport.objects.get().sha256
        with patch.dict(os.environ,{"IC_BANK_EVIDENCE_KEYS":new+","+old}):
            dry=StringIO()
            call_command("secure_bank_evidence",stdout=dry)
            self.assertIn("1 older-key",dry.getvalue())
            call_command("secure_bank_evidence","--apply",stdout=StringIO())
            self.assertEqual(evidence_key_id(models.BankStatementImport.objects.get().raw_csv),"rotated")
        with patch.dict(os.environ,{"IC_BANK_EVIDENCE_KEYS":new}):
            result=self.confirm(match)
            self.assertEqual(result.status_code,200,result.data)
            self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")
        self.assertEqual(models.BankStatementImport.objects.get().sha256,before)
        self.assertEqual(models.BankStatementEntry.objects.count(),1)
