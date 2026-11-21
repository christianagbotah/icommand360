"""Source-linked supplier credits, safe AP reductions, period close and ageing."""
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models


class SupplierCreditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = models.Organisation.objects.create(name="Cedar AP Control", slug="cedar-ap-control")
        cls.other = models.Organisation.objects.create(name="Different Enterprise", slug="different-enterprise")
        cls.accra = models.Branch.objects.create(organisation=cls.org, name="Accra", code="ACC")
        cls.tema = models.Branch.objects.create(organisation=cls.org, name="Tema", code="TMA")
        cls.other_branch = models.Branch.objects.create(organisation=cls.other, name="Outside", code="OTH")
        User = get_user_model()
        cls.ops1 = User.objects.create_user("credit-ops1", password="TestSecure#11")
        cls.ops2 = User.objects.create_user("credit-ops2", password="TestSecure#11")
        cls.branch_fin = User.objects.create_user("credit-branchfin", password="TestSecure#11")
        cls.finance2 = User.objects.create_user("credit-fin2", password="TestSecure#11")
        cls.hq = User.objects.create_user("credit-hq", password="TestSecure#11")
        cls.hq2 = User.objects.create_user("credit-hq2", password="TestSecure#11")
        cls.tema_fin = User.objects.create_user("credit-tema", password="TestSecure#11")
        cls.foreign = User.objects.create_user("credit-foreign", password="TestSecure#11")
        cls.guard = User.objects.create_user("credit-guard", password="TestSecure#11")
        for user, org, branch, role in (
            (cls.ops1,cls.org,cls.accra,"operations"),
            (cls.ops2,cls.org,cls.accra,"operations"),
            (cls.branch_fin,cls.org,cls.accra,"finance"),
            (cls.finance2,cls.org,cls.accra,"finance"),
            (cls.hq,cls.org,None,"finance"),
            (cls.hq2,cls.org,None,"executive"),
            (cls.tema_fin,cls.org,cls.tema,"finance"),
            (cls.foreign,cls.other,None,"finance"),
            (cls.guard,cls.org,cls.accra,"guard"),
        ):
            models.AccessGrant.objects.create(organisation=org,branch=branch,user=user,role=role)
        cls.expense = models.LedgerAccount.objects.create(organisation=cls.org,code="5100",name="Patrol fuel",type="expense")
        cls.asset = models.LedgerAccount.objects.create(organisation=cls.org,code="1500",name="Equipment",type="asset")
        cls.ap = models.LedgerAccount.objects.create(organisation=cls.org,code="2000",name="Supplier liabilities",type="liability")
        cls.supplier = models.Supplier.objects.create(organisation=cls.org,code="SUP",name="Equipment provider",created_by=cls.hq)
        cls.today = timezone.localdate()
        cls.month = cls.today.replace(day=1)
        cls.period = models.AccountingPeriod.objects.create(organisation=cls.org,month=cls.month,created_by=cls.hq)

    def setUp(self):
        # Isolate test scenarios without disabling the deployed rate limiter.
        cache.clear()
        self.api=APIClient()
        self.use(self.branch_fin)

    def use(self,user):
        self.api.force_authenticate(user=user)

    def prepared_order(self,number="PO-TEST",quantity="10.000",price="12.50",branch=None,account=None):
        self.use(self.ops1 if branch is None or branch.pk==self.accra.pk else self.hq)
        branch=branch or self.accra
        r=self.api.post("/api/v1/purchase-orders/",{
            "organisation":self.org.pk,"branch":branch.pk,"supplier":self.supplier.pk,
            "number":number,"purpose":"Equipment and fuel for active patrol operations",
            "lines":[{"description":"Fuel vouchers","unit":"litre","quantity":quantity,
                "unit_price":price,"debit_account":(account or self.expense).pk}]
        },format="json")
        self.assertEqual(r.status_code,201,r.data)
        self.use(self.hq)
        approval=self.api.post(f"/api/v1/purchase-orders/{r.data['id']}/decision/",{"decision":"approve"},format="json")
        if branch.pk==self.accra.pk:
            self.assertEqual(approval.status_code,200,approval.data)
        else:
            # The HQ creating an order cannot approve their own request.
            self.assertEqual(approval.status_code,403)
            self.use(self.hq2)
            approval=self.api.post(f"/api/v1/purchase-orders/{r.data['id']}/decision/",{"decision":"approve"},format="json")
            self.assertEqual(approval.status_code,200,approval.data)
        return r.data["id"],r.data["lines"][0]["id"]

    def verified_order(self,**kwargs):
        po,line=self.prepared_order(**kwargs)
        self.use(self.ops1)
        r=self.api.post("/api/v1/goods-receipts/",{
            "order":po,"number":f"GR-{po}","received_on":self.today.isoformat(),
            "lines":[{"order_line":line,"quantity":kwargs.get("quantity","10.000")}]
        },format="json")
        self.assertEqual(r.status_code,201,r.data)
        self.use(self.ops2)
        ver=self.api.post(f"/api/v1/goods-receipts/{r.data['id']}/decision/",{"decision":"verify"},format="json")
        self.assertEqual(ver.status_code,200,ver.data)
        return po,line

    def accrued_invoice(self,number="INV-TEST",quantity="10.000",price="12.50",branch=None):
        po,line=self.verified_order(number="PO-"+number,quantity=quantity,price=price,branch=branch)
        self.use(self.branch_fin if branch is None else self.hq)
        amount=(Decimal(quantity)*Decimal(price)).quantize(Decimal(".01"))
        r=self.api.post("/api/v1/supplier-invoices/",{
            "order":po,"supplier_invoice_number":number,
            "invoice_date":self.today.isoformat(),"due_date":(self.today+timedelta(days=15)).isoformat(),
            "claimed_total":str(amount),
            "lines":[{"order_line":line,"quantity":quantity}]
        },format="json")
        self.assertEqual(r.status_code,201,r.data)
        self.use(self.hq2 if branch is not None else self.hq)
        approved=self.api.post(f"/api/v1/supplier-invoices/{r.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat(),"ap_account":self.ap.pk,
        },format="json")
        self.assertEqual(approved.status_code,200,approved.data)
        return r.data["id"],r.data["lines"][0]["id"],po,line,approved.data["journal"]

    def note(self,invoice_id,invoice_line_id,quantity="4.000",number="CN-TEST",user=None,
             issued_on=None,reason="Correct supplier billing quantity after audit"):
        self.use(user or self.branch_fin)
        return self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice_id,"supplier_credit_number":number,
            "issued_on":(issued_on or self.today).isoformat(),"reason":reason,
            "lines":[{"invoice_line":invoice_line_id,"quantity":quantity}]
        },format="json")

    def approve(self,note_id,user=None,when=None,decision="approve",reason=""):
        self.use(user or self.hq)
        return self.api.post(f"/api/v1/supplier-credits/{note_id}/decision/",{
            "decision":decision,"posting_date":(when or self.today).isoformat(),"reason":reason,
        },format="json")

    def test_credit_submission_requires_original_approved_invoice(self):
        self.use(self.ops1)
        po,line=self.prepared_order()
        self.use(self.branch_fin)
        pending=self.api.post("/api/v1/supplier-invoices/",{
            "order":po,"supplier_invoice_number":"INV-PENDING",
            "invoice_date":self.today.isoformat(),"due_date":self.today.isoformat(),
            "claimed_total":"125.00","lines":[{"order_line":line,"quantity":"10.000"}]
        },format="json")
        self.assertEqual(pending.status_code,201)
        denied=self.note(pending.data["id"],pending.data["lines"][0]["id"])
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertFalse(models.SupplierCreditNote.objects.exists())

    def test_credit_source_and_balance_are_tenant_scoped(self):
        inv,line,po,pol,journal=self.accrued_invoice()
        denied=self.note(inv,line,user=self.foreign)
        self.assertEqual(denied.status_code,403)
        denied2=self.note(inv,line,user=self.tema_fin)
        self.assertEqual(denied2.status_code,403)
        self.use(self.guard)
        self.assertEqual(self.api.get(f"/api/v1/supplier-credits/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}").status_code,403)
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/supplier-credits/?organisation={self.org.pk}").status_code,403)

    def test_credit_note_independent_approval_and_ledger_reduction(self):
        inv,line,po,pol,journal=self.accrued_invoice()
        submitted=self.note(inv,line)
        self.assertEqual(submitted.status_code,201,submitted.data)
        self.assertEqual(submitted.data["status"],"pending")
        self.assertIsNone(submitted.data["total"])
        self.assertEqual(submitted.data["estimated_total"],"50.00")
        self.assertEqual(self.approve(submitted.data["id"],user=self.branch_fin).status_code,403)
        approved=self.approve(submitted.data["id"])
        self.assertEqual(approved.status_code,200,approved.data)
        self.assertEqual(approved.data["status"],"approved")
        self.assertEqual(approved.data["total"],"50.00")
        credit_journal=models.JournalEntry.objects.get(pk=approved.data["journal"])
        self.assertEqual(credit_journal.status,"posted")
        self.assertEqual(credit_journal.branch_id,self.accra.pk)
        self.assertEqual(credit_journal.created_by_id,self.branch_fin.pk)
        self.assertEqual(credit_journal.posted_by_id,self.hq.pk)
        self.assertEqual([(x.account.code,x.debit,x.credit) for x in credit_journal.lines.select_related("account")],[
            ("2000",Decimal("50.00"),Decimal("0.00")),
            ("5100",Decimal("0.00"),Decimal("50.00"))
        ])
        original=models.JournalEntry.objects.get(pk=journal)
        self.assertEqual(original.status,"posted")
        self.use(self.branch_fin)
        invoice=self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}").data[0]
        self.assertEqual(invoice["total"],"125.00")
        self.assertEqual(invoice["credited_total"],"50.00")
        self.assertEqual(invoice["net_payable"],"75.00")
        trial=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(trial.status_code,200,trial.data)
        self.assertEqual(trial.data["totals"]["credit"],"75.00")
        self.assertEqual(trial.data["totals"]["balanced"],True)

    def test_credit_approval_idempotence_and_credit_note_ledger_immutable(self):
        inv,line,*_=self.accrued_invoice()
        note=self.note(inv,line)
        approved=self.approve(note.data["id"])
        self.assertEqual(approved.status_code,200)
        self.assertEqual(self.approve(note.data["id"]).data["journal"],approved.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(),2)
        self.assertEqual(models.SupplierCreditLine.objects.get(note_id=note.data["id"]).posted_amount,Decimal("50.00"))
        self.use(self.hq2)
        reversing=self.api.post(f"/api/v1/ledger-journals/{approved.data['journal']}/reverse/",{
            "reason":"Try manual supplier-credit reversal bypass",
            "entry_date":self.today.isoformat()
        },format="json")
        self.assertEqual(reversing.status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),2)

    def test_full_credit_then_approved_reinvoice_with_verified_receipt(self):
        inv,line,po,pol,journal=self.accrued_invoice()
        note=self.note(inv,line,quantity="10.000")
        posted=self.approve(note.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["total"],"125.00")
        self.use(self.branch_fin)
        first=self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}").data[0]
        self.assertEqual(first["net_payable"],"0.00")
        replacement=self.api.post("/api/v1/supplier-invoices/",{
            "order":po,"supplier_invoice_number":"INV-CORRECTED",
            "invoice_date":self.today.isoformat(),"due_date":self.today.isoformat(),
            "claimed_total":"125.00",
            "lines":[{"order_line":pol,"quantity":"10.000"}]
        },format="json")
        self.assertEqual(replacement.status_code,201,replacement.data)
        self.use(self.hq)
        accepted=self.api.post(f"/api/v1/supplier-invoices/{replacement.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat(),"ap_account":self.ap.pk,
        },format="json")
        self.assertEqual(accepted.status_code,200,accepted.data)
        self.assertEqual(models.JournalEntry.objects.count(),3)
        self.use(self.hq)
        tb=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(tb.data["totals"]["credit"],"125.00")

    def test_credit_quantity_cannot_exceed_original_invoice(self):
        inv,line,*_=self.accrued_invoice()
        bad=self.note(inv,line,quantity="10.001")
        self.assertEqual(bad.status_code,400)
        self.assertFalse(models.SupplierCreditNote.objects.exists())

    def test_approved_partial_credit_prevents_overcredit(self):
        inv,line,*_=self.accrued_invoice()
        a=self.note(inv,line,quantity="6.000",number="CN-01")
        self.assertEqual(self.approve(a.data["id"]).status_code,200)
        b=self.note(inv,line,quantity="5.000",number="CN-02")
        self.assertEqual(b.status_code,400)
        remaining=self.note(inv,line,quantity="4.000",number="CN-02")
        self.assertEqual(remaining.status_code,201,remaining.data)
        self.assertEqual(self.approve(remaining.data["id"]).status_code,200)
        self.assertEqual(models.SupplierCreditLine.objects.filter(note__status="approved").count(),2)
        self.assertEqual(sum((x.posted_amount for x in models.SupplierCreditLine.objects.all()),Decimal("0")),Decimal("125.00"))

    def test_two_pending_credits_cannot_jointly_overcredit_when_approved(self):
        inv,line,*_=self.accrued_invoice()
        a=self.note(inv,line,quantity="6.000",number="CN-01")
        b=self.note(inv,line,quantity="6.000",number="CN-02")
        self.assertEqual(a.status_code,201)
        self.assertEqual(b.status_code,201)
        self.assertEqual(self.approve(a.data["id"]).status_code,200)
        reject=self.approve(b.data["id"])
        self.assertEqual(reject.status_code,400,reject.data)
        self.assertEqual(models.SupplierCreditNote.objects.get(pk=b.data["id"]).status,"pending")
        self.assertEqual(models.JournalEntry.objects.count(),2)

    def test_credit_issued_date_cannot_precede_original_invoice_or_future(self):
        inv,line,*_=self.accrued_invoice()
        self.assertEqual(self.note(inv,line,issued_on=self.today-timedelta(days=1)).status_code,400)
        self.assertEqual(self.note(inv,line,issued_on=self.today+timedelta(days=1)).status_code,400)

    def test_credit_posting_date_cannot_precede_original_ap_or_supplier_note(self):
        inv,line,*_=self.accrued_invoice()
        note=self.note(inv,line)
        self.assertEqual(self.approve(note.data["id"],when=self.today-timedelta(days=1)).status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_requires_open_period_and_allows_closed_original_month_correction(self):
        inv,line,*_=self.accrued_invoice()
        note=self.note(inv,line)
        self.period.locked_at=timezone.now()
        self.period.locked_by=self.hq2
        self.period.save(update_fields=["locked_at","locked_by"])
        self.assertEqual(self.approve(note.data["id"]).status_code,400)
        # Closing the current period is permanent; eligible note can be posted
        # after the first day of next month, which is not yet available today.
        self.assertEqual(models.SupplierCreditNote.objects.get(pk=note.data["id"]).status,"pending")

    def test_approved_retry_succeeds_after_financial_period_closed(self):
        inv,line,*_=self.accrued_invoice()
        note=self.note(inv,line)
        approved=self.approve(note.data["id"])
        self.assertEqual(approved.status_code,200)
        self.period.locked_at=timezone.now()
        self.period.locked_by=self.hq2
        self.period.save(update_fields=["locked_at","locked_by"])
        self.assertEqual(self.approve(note.data["id"]).data["journal"],approved.data["journal"])

    def test_credit_reject_reason_required_and_corrected_reference_reusable(self):
        inv,line,*_=self.accrued_invoice()
        a=self.note(inv,line)
        self.assertEqual(self.approve(a.data["id"],decision="reject",reason="short").status_code,400)
        rejected=self.approve(a.data["id"],decision="reject",reason="Wrong supplier delivery note attached")
        self.assertEqual(rejected.status_code,200,rejected.data)
        self.assertEqual(rejected.data["status"],"rejected")
        self.assertEqual(self.approve(a.data["id"]).status_code,400)
        correction=self.note(inv,line)
        self.assertEqual(correction.status_code,201,correction.data)
        self.assertEqual(self.approve(correction.data["id"]).status_code,200)
        self.assertEqual(models.JournalEntry.objects.count(),2)

    def test_credit_reference_unique_among_active_notes_of_same_supplier(self):
        inv,line,*_=self.accrued_invoice()
        a=self.note(inv,line)
        self.assertEqual(a.status_code,201)
        self.assertEqual(self.note(inv,line).status_code,400)
        self.assertEqual(models.SupplierCreditNote.objects.count(),1)

    def test_credit_rejects_negative_fractional_nan_and_zero_quantities(self):
        inv,line,*_=self.accrued_invoice()
        for index,quantity in enumerate(("0","-1","NaN","Infinity","0.0001")):
            bad=self.note(inv,line,quantity=quantity,number=f"CN-INVALID-{index}")
            self.assertEqual(bad.status_code,400,quantity)
        self.assertEqual(models.SupplierCreditNote.objects.count(),0)

    def test_credit_line_ownership_cannot_reference_another_invoice(self):
        inv,line,*_=self.accrued_invoice()
        inv2,line2,*_=self.accrued_invoice(number="INV-SECOND")
        self.use(self.branch_fin)
        bad=self.api.post("/api/v1/supplier-credits/",{
            "invoice":inv,"supplier_credit_number":"CN-FOREIGN-LINE",
            "issued_on":self.today.isoformat(),"reason":"Incorrect credit line reference",
            "lines":[{"invoice_line":line2,"quantity":"1.000"}]
        },format="json")
        self.assertEqual(bad.status_code,400)
        self.assertFalse(models.SupplierCreditNote.objects.exists())

    def test_supplier_credit_aging_shows_gross_credit_net(self):
        inv,line,*_=self.accrued_invoice()
        self.use(self.hq)
        before=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(before.status_code,200,before.data)
        self.assertEqual(before.data["totals"]["outstanding"],"125.00")
        self.assertEqual(before.data["invoices"][0]["posted_credits"],"0.00")
        note=self.note(inv,line,quantity="4.000")
        self.assertEqual(self.approve(note.data["id"]).status_code,200)
        self.use(self.hq)
        after=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(after.status_code,200,after.data)
        self.assertEqual(after.data["totals"]["outstanding"],"75.00")
        self.assertEqual(after.data["invoices"][0]["gross_amount"],"125.00")
        self.assertEqual(after.data["invoices"][0]["posted_credits"],"50.00")
        self.assertEqual(after.data["invoices"][0]["unpaid_balance"],"75.00")
        self.assertEqual(after.data["supplier_count"],1)
        self.assertEqual(after.data["basis"],"posted_AP_less_credits_and_manual_bank_payments_plus_confirmed_bank_returns")

    def test_aging_as_of_before_invoice_excludes_postings(self):
        inv,line,*_=self.accrued_invoice()
        self.use(self.hq)
        before=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}&as_of={(self.today-timedelta(days=1)).isoformat()}")
        self.assertEqual(before.status_code,200,before.data)
        self.assertEqual(before.data["totals"]["outstanding"],"0.00")
        self.assertEqual(len(before.data["invoices"]),0)

    def test_aging_future_cutoff_rejected(self):
        self.use(self.hq)
        future=(self.today+timedelta(days=1)).isoformat()
        result=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}&as_of={future}")
        self.assertEqual(result.status_code,400)

    def test_aging_scoped_to_granted_branch_and_other_tenant_denied(self):
        inv,line,*_=self.accrued_invoice()
        self.use(self.tema_fin)
        results=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(results.status_code,200)
        self.assertEqual(results.data["totals"]["outstanding"],"0.00")
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}").status_code,403)
        self.use(self.hq)
        results=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(results.data["totals"]["outstanding"],"125.00")

    def test_credit_not_a_bank_refund_or_payment(self):
        inv,line,*_=self.accrued_invoice()
        note=self.note(inv,line)
        self.assertEqual(self.approve(note.data["id"]).status_code,200)
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertEqual(models.ExpenseRequest.objects.count(),0)
        self.assertEqual(models.JournalEntry.objects.count(),2)
        self.assertEqual(models.JournalLine.objects.filter(account=self.ap,debit="50.00").count(),1)

    def test_credit_zero_rounded_value_cannot_be_submitted(self):
        inv,line,*_=self.accrued_invoice(number="INV-TINY",quantity="10.000",price="0.01")
        bad=self.note(inv,line,quantity="0.001")
        self.assertEqual(bad.status_code,400)
        self.assertEqual(models.SupplierCreditNote.objects.count(),0)

    def test_original_invoice_journal_remains_unreversible_after_credit(self):
        inv,line,po,pol,journal=self.accrued_invoice()
        note=self.note(inv,line)
        self.assertEqual(self.approve(note.data["id"]).status_code,200)
        self.use(self.hq2)
        result=self.api.post(f"/api/v1/ledger-journals/{journal}/reverse/",{
            "reason":"Attempt to reverse payable without credit source",
            "entry_date":self.today.isoformat()
        },format="json")
        self.assertEqual(result.status_code,400)
        self.assertEqual(models.JournalEntry.objects.get(pk=journal).status,"posted")

    def test_rounding_residual_on_final_full_credit_matches_original_posted_value(self):
        inv,line,*_=self.accrued_invoice(number="INV-ROUND",quantity="1.000",price="99.99")
        a=self.note(inv,line,quantity="0.333",number="CN-A")
        self.assertEqual(a.status_code,201,a.data)
        self.assertEqual(self.approve(a.data["id"]).data["total"],"33.30")
        b=self.note(inv,line,quantity="0.333",number="CN-B")
        self.assertEqual(b.status_code,201,b.data)
        self.assertEqual(self.approve(b.data["id"]).data["total"],"33.30")
        c=self.note(inv,line,quantity="0.334",number="CN-C")
        self.assertEqual(c.status_code,201,c.data)
        final=self.approve(c.data["id"])
        self.assertEqual(final.status_code,200,final.data)
        self.assertEqual(final.data["total"],"33.39")
        self.use(self.hq)
        aging=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(aging.status_code,200,aging.data)
        self.assertEqual(aging.data["totals"]["outstanding"],"0.00")
        self.assertEqual(models.JournalEntry.objects.count(),4)

    def test_original_locked_month_can_be_corrected_in_new_open_month(self):
        inv,line,po,pol,journal=self.accrued_invoice()
        prev_end=self.month-timedelta(days=1)
        prev_month=prev_end.replace(day=1)
        prior=models.AccountingPeriod.objects.create(
            organisation=self.org,month=prev_month,created_by=self.hq,
            locked_at=timezone.now(),locked_by=self.hq2
        )
        # Set up a historical original posting as if it had been posted
        # in the prior month; no API is permitted to alter that posted record.
        models.SupplierInvoice.objects.filter(pk=inv).update(invoice_date=prev_end)
        models.JournalEntry.objects.filter(pk=journal).update(entry_date=prev_end,period=prior)
        submitted=self.note(inv,line,quantity="4.000")
        self.assertEqual(submitted.status_code,201,submitted.data)
        credit=self.approve(submitted.data["id"],when=self.today)
        self.assertEqual(credit.status_code,200,credit.data)
        self.use(self.hq)
        prior_balance=self.api.get(
            f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}&as_of={prev_end.isoformat()}"
        )
        self.assertEqual(prior_balance.status_code,200,prior_balance.data)
        self.assertEqual(prior_balance.data["totals"]["outstanding"],"125.00")
        current=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(current.data["totals"]["outstanding"],"75.00")
        self.assertTrue(models.AccountingPeriod.objects.get(pk=prior.pk).locked_at)

    def test_one_invoice_many_lines_can_be_credited_with_balanced_journal(self):
        self.use(self.ops1)
        order=self.api.post("/api/v1/purchase-orders/",{
            "organisation":self.org.pk,"branch":self.accra.pk,"supplier":self.supplier.pk,
            "number":"PO-TWO-LINES","purpose":"Security uniforms and patrol services",
            "lines":[
                {"description":"Field fuel vouchers","unit":"litre","quantity":"4.000","unit_price":"20.00","debit_account":self.expense.pk},
                {"description":"Body cameras","unit":"unit","quantity":"2.000","unit_price":"100.00","debit_account":self.asset.pk}
            ]
        },format="json")
        self.assertEqual(order.status_code,201,order.data)
        self.use(self.hq)
        self.assertEqual(self.api.post(f"/api/v1/purchase-orders/{order.data['id']}/decision/",{
            "decision":"approve"
        },format="json").status_code,200)
        self.use(self.ops1)
        receipt=self.api.post("/api/v1/goods-receipts/",{
            "order":order.data["id"],"number":"GR-TWO","received_on":self.today.isoformat(),
            "lines":[{"order_line":x["id"],"quantity":x["quantity"]} for x in order.data["lines"]]
        },format="json")
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.use(self.ops2)
        self.assertEqual(self.api.post(f"/api/v1/goods-receipts/{receipt.data['id']}/decision/",{
            "decision":"verify"
        },format="json").status_code,200)
        self.use(self.branch_fin)
        inv=self.api.post("/api/v1/supplier-invoices/",{
            "order":order.data["id"],"supplier_invoice_number":"INV-TWO",
            "invoice_date":self.today.isoformat(),"due_date":self.today.isoformat(),
            "claimed_total":"280.00",
            "lines":[{"order_line":x["id"],"quantity":x["quantity"]} for x in order.data["lines"]]
        },format="json")
        self.assertEqual(inv.status_code,201,inv.data)
        self.use(self.hq)
        self.assertEqual(self.api.post(f"/api/v1/supplier-invoices/{inv.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat(),"ap_account":self.ap.pk
        },format="json").status_code,200)
        self.use(self.branch_fin)
        note=self.api.post("/api/v1/supplier-credits/",{
            "invoice":inv.data["id"],"supplier_credit_number":"CN-TWO",
            "issued_on":self.today.isoformat(),
            "reason":"Reduced fuel and equipment invoice quantities after reconciliation",
            "lines":[
                {"invoice_line":inv.data["lines"][0]["id"],"quantity":"2.000"},
                {"invoice_line":inv.data["lines"][1]["id"],"quantity":"1.000"}
            ]
        },format="json")
        self.assertEqual(note.status_code,201,note.data)
        posted=self.approve(note.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["total"],"140.00")
        legs=list(models.JournalLine.objects.filter(journal_id=posted.data["journal"]).select_related("account").order_by("line_number"))
        self.assertEqual([(l.account.code,l.debit,l.credit) for l in legs],[
            ("2000",Decimal("140.00"),Decimal("0.00")),
            ("5100",Decimal("0.00"),Decimal("40.00")),
            ("1500",Decimal("0.00"),Decimal("100.00")),
        ])
        self.use(self.hq)
        trial=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertTrue(trial.data["totals"]["balanced"])
        aging=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(aging.data["totals"]["outstanding"],"140.00")
