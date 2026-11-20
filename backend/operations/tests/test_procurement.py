"""Purchase-to-pay three-way matching, segregation of duties and idempotent GL posting."""
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations import models


class ProcurementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org=models.Organisation.objects.create(name="Cedar Procurement",slug="cedar-procurement")
        cls.foreign_org=models.Organisation.objects.create(name="Foreign Partner",slug="foreign-partner")
        cls.accra=models.Branch.objects.create(organisation=cls.org,name="Accra",code="ACC")
        cls.tema=models.Branch.objects.create(organisation=cls.org,name="Tema",code="TMA")
        cls.foreign_branch=models.Branch.objects.create(organisation=cls.foreign_org,name="Kumasi",code="KSI")
        User=get_user_model()
        cls.buyer=User.objects.create_user("buyer",password="TestSecure#11")
        cls.verifier=User.objects.create_user("verifier",password="TestSecure#11")
        cls.clerk=User.objects.create_user("invoice-clerk",password="TestSecure#11")
        cls.hq=User.objects.create_user("hq-finance",password="TestSecure#11")
        cls.hq2=User.objects.create_user("hq-executive",password="TestSecure#11")
        cls.foreign=User.objects.create_user("foreign-user",password="TestSecure#11")
        cls.tema_ops=User.objects.create_user("tema-operations",password="TestSecure#11")
        cls.stranger=User.objects.create_user("stranger",password="TestSecure#11")
        for user,org,branch,role in [
            (cls.buyer,cls.org,cls.accra,"operations"),
            (cls.verifier,cls.org,cls.accra,"operations"),
            (cls.clerk,cls.org,cls.accra,"finance"),
            (cls.hq,cls.org,None,"finance"),
            (cls.hq2,cls.org,None,"executive"),
            (cls.foreign,cls.foreign_org,None,"finance"),
            (cls.tema_ops,cls.org,cls.tema,"operations"),
        ]:
            models.AccessGrant.objects.create(organisation=org,user=user,branch=branch,role=role)
        cls.expense=models.LedgerAccount.objects.create(organisation=cls.org,code="5100",name="Patrol fuel",type="expense")
        cls.asset=models.LedgerAccount.objects.create(organisation=cls.org,code="1500",name="Equipment",type="asset")
        cls.ap=models.LedgerAccount.objects.create(organisation=cls.org,code="2000",name="Accounts payable",type="liability")
        cls.foreign_expense=models.LedgerAccount.objects.create(organisation=cls.foreign_org,code="5100",name="Outside",type="expense")
        cls.today=timezone.localdate()
        cls.month=cls.today.replace(day=1)
        cls.period=models.AccountingPeriod.objects.create(organisation=cls.org,month=cls.month,created_by=cls.hq)
    def setUp(self):
        # Keep production 300/min throttling enabled, but prevent one test's
        # synthetic API calls from consuming the next test's rate budget.
        cache.clear()
        self.api=APIClient()
        self.use(self.hq)
    def use(self,user):
        self.api.force_authenticate(user=user)
    def new_supplier(self,code="SUP-001",user=None):
        self.use(user or self.hq)
        return self.api.post("/api/v1/suppliers/",{
            "organisation":self.org.pk,"code":code,"name":"Fuel and equipment depot",
            "email":"sales@example.org","phone":"0240001000"
        },format="json")
    def supplier(self):
        result=self.new_supplier()
        self.assertEqual(result.status_code,201,result.data)
        return result.data["id"]
    def po(self,supplier,branch=None,user=None,number="PO-001",price="12.50",quantity="10.000",debit_account=None,budget=None):
        self.use(user or self.buyer)
        payload={
            "organisation":self.org.pk,"branch":(branch or self.accra).pk,
            "supplier":supplier,"number":number,"purpose":"Fuel and supplies for contract field operations",
            "lines":[{"description":"Fuel coupons","unit":"litre","quantity":quantity,
                      "unit_price":price,"debit_account":(debit_account or self.expense).pk}]
        }
        if budget is not None:payload["budget"]=budget
        return self.api.post("/api/v1/purchase-orders/",payload,format="json")

    def create_budget(self,ceiling="250.00",category="transport",branch=None,month=None):
        self.use(self.hq)
        return self.api.post("/api/v1/branch-budgets/",{
            "organisation":self.org.pk,"branch":(branch or self.accra).pk,
            "category":category,"period_month":(month or self.month).isoformat(),
            "ceiling":ceiling,
        },format="json")
    def po_approved(self,po):
        self.use(self.hq)
        result=self.api.post(f"/api/v1/purchase-orders/{po}/decision/",{"decision":"approve"},format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["status"],"approved")
    def receipt(self,po,po_line,quantity="10.000",user=None,number="GR-001"):
        self.use(user or self.buyer)
        return self.api.post("/api/v1/goods-receipts/",{
            "order":po,"number":number,"received_on":self.today.isoformat(),
            "notes":"Physical fuel or service confirmed at branch",
            "lines":[{"order_line":po_line,"quantity":quantity}]
        },format="json")
    def verify(self,receipt,user=None):
        self.use(user or self.verifier)
        return self.api.post(f"/api/v1/goods-receipts/{receipt}/decision/",{"decision":"verify"},format="json")
    def invoice(self,po,po_line,quantity="10.000",number="INV-001",user=None,claimed_total="125.00"):
        self.use(user or self.clerk)
        return self.api.post("/api/v1/supplier-invoices/",{
            "order":po,"supplier_invoice_number":number,"invoice_date":self.today.isoformat(),
            "due_date":(self.today+timedelta(days=21)).isoformat(),
            "claimed_total":claimed_total,
            "lines":[{"order_line":po_line,"quantity":quantity}]
        },format="json")
    def approve_invoice(self,invoice,user=None,ap_account=None,posting_date=None):
        self.use(user or self.hq)
        return self.api.post(f"/api/v1/supplier-invoices/{invoice}/decision/",{
            "decision":"approve","posting_date":(posting_date or self.today).isoformat(),
            "ap_account":(ap_account or self.ap).pk
        },format="json")
    def setup_order(self,quantity="10.000",price="12.50",number="PO-001"):
        supplier=self.supplier()
        order=self.po(supplier,quantity=quantity,price=price,number=number)
        self.assertEqual(order.status_code,201,order.data)
        self.po_approved(order.data["id"])
        return order.data["id"],order.data["lines"][0]["id"]
    def setup_verified(self):
        po,line=self.setup_order()
        receipt=self.receipt(po,line)
        self.assertEqual(receipt.status_code,201,receipt.data)
        verified=self.verify(receipt.data["id"])
        self.assertEqual(verified.status_code,200,verified.data)
        return po,line

    def test_supplier_creation_is_hq_only_and_org_isolated(self):
        self.assertEqual(self.new_supplier(user=self.buyer).status_code,403)
        created=self.new_supplier()
        self.assertEqual(created.status_code,201,created.data)
        self.use(self.buyer)
        directory=self.api.get(f"/api/v1/suppliers/?organisation={self.org.pk}")
        self.assertEqual(directory.status_code,200)
        self.assertEqual(len(directory.data),1)
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/suppliers/?organisation={self.org.pk}").status_code,403)

    def test_supplier_duplicate_code_rejected(self):
        self.assertEqual(self.new_supplier().status_code,201)
        self.assertEqual(self.new_supplier().status_code,400)

    def test_po_approval_requires_different_hq_officer(self):
        supplier=self.supplier()
        self.use(self.hq)
        self.assertEqual(self.po(supplier,user=self.hq,number="PO-HQ").status_code,201)
        own=models.PurchaseOrder.objects.get(number="PO-HQ")
        self.assertEqual(self.api.post(f"/api/v1/purchase-orders/{own.pk}/decision/",
            {"decision":"approve"},format="json").status_code,403)
        created=self.po(supplier)
        self.assertEqual(created.status_code,201,created.data)
        self.use(self.buyer)
        self.assertEqual(self.api.post(f"/api/v1/purchase-orders/{created.data['id']}/decision/",
            {"decision":"approve"},format="json").status_code,403)
        self.po_approved(created.data["id"])
        self.assertEqual(self.api.post(f"/api/v1/purchase-orders/{created.data['id']}/decision/",
            {"decision":"approve"},format="json").status_code,400)

    def test_po_foreign_supplier_account_or_branch_rejected(self):
        supplier=self.supplier()
        foreign_supplier=models.Supplier.objects.create(organisation=self.foreign_org,code="FS",name="Foreign",created_by=self.foreign)
        self.assertEqual(self.po(foreign_supplier.pk).status_code,400)
        self.assertEqual(self.po(supplier,debit_account=self.foreign_expense).status_code,400)
        self.assertIn(self.po(supplier,branch=self.foreign_branch).status_code,(400,403))
        self.assertEqual(models.PurchaseOrder.objects.count(),0)

    def test_po_price_and_quantity_rejected_when_invalid(self):
        supplier=self.supplier()
        for val in ("-1","0","NaN","0.0001","Infinity"):
            self.assertEqual(self.po(supplier,quantity=val,number="Q-"+val).status_code,400,val)
        for val in ("-1","0","NaN","0.001"):
            self.assertEqual(self.po(supplier,price=val,number="P-"+val).status_code,400,val)
        # Sub-cent line extension is not an invoiceable PO line.
        self.assertEqual(self.po(supplier,price="0.01",quantity="0.001",number="SUB-CENT").status_code,400)

    def test_receipt_requires_approved_order(self):
        supplier=self.supplier()
        order=self.po(supplier)
        self.assertEqual(order.status_code,201)
        attempt=self.receipt(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(attempt.status_code,400)
        self.po_approved(order.data["id"])
        self.assertEqual(self.receipt(order.data["id"],order.data["lines"][0]["id"]).status_code,201)

    def test_receipt_verification_is_independent_and_quantity_bounded(self):
        po,line=self.setup_order()
        first=self.receipt(po,line,quantity="6.000")
        self.assertEqual(first.status_code,201)
        self.assertEqual(self.verify(first.data["id"],user=self.buyer).status_code,403)
        self.assertEqual(self.verify(first.data["id"]).status_code,200)
        second=self.receipt(po,line,quantity="5.000",number="GR-002")
        self.assertEqual(second.status_code,201)
        over=self.verify(second.data["id"])
        self.assertEqual(over.status_code,400,over.data)
        self.assertEqual(models.GoodsReceipt.objects.get(pk=second.data["id"]).status,"pending")
        self.assertEqual(self.verify(first.data["id"]).status_code,400)

    def test_receipt_other_branch_cannot_create_or_verify(self):
        po,line=self.setup_order()
        self.assertEqual(self.receipt(po,line,user=self.tema_ops).status_code,403)
        first=self.receipt(po,line)
        self.assertEqual(first.status_code,201)
        self.assertEqual(self.verify(first.data["id"],user=self.tema_ops).status_code,403)
        self.assertEqual(models.GoodsReceipt.objects.get(pk=first.data["id"]).status,"pending")

    def test_invoice_cannot_approve_before_independently_verified_receipt(self):
        po,line=self.setup_order()
        bill=self.invoice(po,line)
        self.assertEqual(bill.status_code,201,bill.data)
        self.assertEqual(bill.data["status"],"pending")
        refused=self.approve_invoice(bill.data["id"])
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertEqual(models.JournalEntry.objects.count(),0)
        received=self.receipt(po,line)
        self.assertEqual(received.status_code,201)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,400)
        self.assertEqual(self.verify(received.data["id"]).status_code,200)
        posted=self.approve_invoice(bill.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["status"],"approved")

    def test_three_way_matched_invoice_posts_precisely_one_balanced_journal(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        self.assertEqual(bill.status_code,201,bill.data)
        self.assertEqual(bill.data["total"],"125.00")
        self.assertIsNone(bill.data["journal"])
        posted=self.approve_invoice(bill.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        journal=models.JournalEntry.objects.get(pk=posted.data["journal"])
        self.assertEqual(journal.status,"posted")
        self.assertEqual(journal.branch_id,self.accra.pk)
        self.assertEqual(journal.created_by_id,self.clerk.pk)
        self.assertEqual(journal.posted_by_id,self.hq.pk)
        legs=list(journal.lines.order_by("line_number"))
        self.assertEqual(len(legs),2)
        self.assertEqual(legs[0].debit,Decimal("125.00"))
        self.assertEqual(legs[0].account_id,self.expense.pk)
        self.assertEqual(legs[1].credit,Decimal("125.00"))
        self.assertEqual(legs[1].account_id,self.ap.pk)
        twice=self.approve_invoice(bill.data["id"])
        self.assertEqual(twice.status_code,200,twice.data)
        self.assertEqual(twice.data["journal"],journal.pk)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.JournalLine.objects.count(),2)

    def test_invoice_must_use_order_price_not_user_claim(self):
        po,line=self.setup_verified()
        self.assertEqual(self.invoice(po,line,claimed_total="126.00").status_code,400)
        self.assertEqual(models.SupplierInvoice.objects.count(),0)
        self.assertEqual(self.invoice(po,line,claimed_total="125.00").status_code,201)

    def test_invoice_submitter_cannot_self_approve_even_if_hq(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line,user=self.hq)
        self.assertEqual(bill.status_code,201)
        self.assertEqual(self.approve_invoice(bill.data["id"],user=self.hq).status_code,403)
        self.assertEqual(self.approve_invoice(bill.data["id"],user=self.hq2).status_code,200)

    def test_invoice_rejected_with_reason_does_not_post(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        self.use(self.hq)
        rejected=self.api.post(f"/api/v1/supplier-invoices/{bill.data['id']}/decision/",{
            "decision":"reject","reason":"Delivery evidence is inconsistent with supplier claim"
        },format="json")
        self.assertEqual(rejected.status_code,200,rejected.data)
        self.assertEqual(rejected.data["status"],"rejected")
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,400)
        self.assertFalse(models.JournalEntry.objects.exists())

    def test_frozen_period_blocks_payable_posting_until_open_month(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        self.period.locked_at=timezone.now();self.period.locked_by=self.hq2
        self.period.save(update_fields=["locked_at","locked_by"])
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,400)
        self.assertEqual(models.SupplierInvoice.objects.get(pk=bill.data["id"]).status,"pending")
        self.assertEqual(models.JournalEntry.objects.count(),0)

    def test_overinvoicing_verified_quantity_blocked(self):
        po,line=self.setup_order()
        r=self.receipt(po,line,quantity="6.000")
        self.assertEqual(self.verify(r.data["id"]).status_code,200)
        bill=self.invoice(po,line)
        self.assertEqual(bill.status_code,201)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,400)

    def test_partial_invoices_cannot_exceed_verified_received_quantity(self):
        po,line=self.setup_verified()
        a=self.invoice(po,line,quantity="6.000",number="INV-A",claimed_total="75.00")
        b=self.invoice(po,line,quantity="5.000",number="INV-B",claimed_total="62.50")
        self.assertEqual(a.status_code,201,a.data)
        self.assertEqual(b.status_code,201,b.data)
        self.assertEqual(self.approve_invoice(a.data["id"]).status_code,200)
        self.assertEqual(self.approve_invoice(b.data["id"]).status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_supplier_invoice_number_must_be_unique_per_supplier(self):
        po,line=self.setup_verified()
        self.assertEqual(self.invoice(po,line).status_code,201)
        self.assertEqual(self.invoice(po,line).status_code,400)
        self.assertEqual(models.SupplierInvoice.objects.count(),1)

    def test_ledger_balance_and_branch_profit_after_posting(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,200)
        self.use(self.hq)
        trial=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(trial.status_code,200,trial.data)
        self.assertTrue(trial.data["totals"]["balanced"])
        self.assertEqual(trial.data["totals"]["movement_debit"],"125.00")
        pl=self.api.get(f"/api/v1/ledger-income-statement/?organisation={self.org.pk}&from={self.month.isoformat()}&to={self.today.isoformat()}")
        self.assertEqual(pl.status_code,200,pl.data)
        self.assertEqual(pl.data["totals"]["expenses"],"125.00")
        self.assertEqual(pl.data["totals"]["net_result"],"-125.00")

    def test_cannot_manually_reverse_linked_supplier_payable_journal(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        approved=self.approve_invoice(bill.data["id"])
        self.use(self.hq2)
        reversal=self.api.post(f"/api/v1/ledger-journals/{approved.data['journal']}/reverse/",{
            "reason":"Attempt to bypass vendor credit-note workflow",
            "entry_date":self.today.isoformat()
        },format="json")
        self.assertEqual(reversal.status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_supplier_invoice_other_tenant_cannot_approve_or_read(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        self.assertEqual(self.approve_invoice(bill.data["id"],user=self.foreign).status_code,403)
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/purchase-orders/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(models.JournalEntry.objects.count(),0)

    def test_branch_visibility_excludes_other_branches(self):
        supplier=self.supplier()
        accra=self.po(supplier)
        self.assertEqual(accra.status_code,201)
        tema=self.po(supplier,branch=self.tema,user=self.tema_ops,number="PO-TEMA")
        self.assertEqual(tema.status_code,201)
        self.use(self.buyer)
        qs=self.api.get(f"/api/v1/purchase-orders/?organisation={self.org.pk}")
        self.assertEqual(qs.status_code,200)
        self.assertEqual([po["number"] for po in qs.data],["PO-001"])
        self.use(self.hq)
        qs=self.api.get(f"/api/v1/purchase-orders/?organisation={self.org.pk}")
        self.assertEqual(len(qs.data),2)

    def test_payment_does_not_occur_and_invoice_is_accrual_only(self):
        po,line=self.setup_verified()
        bill=self.invoice(po,line)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,200)
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertEqual(models.ExpenseRequest.objects.count(),0)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.JournalLine.objects.filter(account__code="2000",credit="125.00").count(),1)

    def test_po_creator_can_cancel_pending_but_not_after_approval(self):
        supplier=self.supplier()
        pending=self.po(supplier)
        self.use(self.buyer)
        cancelled=self.api.post(f"/api/v1/purchase-orders/{pending.data['id']}/decision/",{
            "decision":"cancel","reason":"Procurement request was duplicated"
        },format="json")
        self.assertEqual(cancelled.status_code,200,cancelled.data)
        self.assertEqual(cancelled.data["status"],"cancelled")
        self.assertEqual(self.api.post(f"/api/v1/purchase-orders/{pending.data['id']}/decision/",{
            "decision":"approve"
        },format="json").status_code,403)

    def test_receipt_rejection_not_eligible_for_invoice_match(self):
        po,line=self.setup_order()
        receipt=self.receipt(po,line)
        self.use(self.verifier)
        rejected=self.api.post(f"/api/v1/goods-receipts/{receipt.data['id']}/decision/",{
            "decision":"reject","reason":"No delivery evidence found at receiving dock"
        },format="json")
        self.assertEqual(rejected.status_code,200)
        bill=self.invoice(po,line)
        self.assertEqual(bill.status_code,201)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,400)

    def test_head_office_can_deactivate_supplier_without_rewriting_history(self):
        supplier_id=self.supplier()
        purchase=self.po(supplier_id)
        self.assertEqual(purchase.status_code,201)
        self.use(self.buyer)
        self.assertEqual(self.api.patch(f"/api/v1/suppliers/{supplier_id}/",{
            "active":False},format="json").status_code,403)
        self.use(self.hq)
        paused=self.api.patch(f"/api/v1/suppliers/{supplier_id}/",{
            "active":False,"phone":"0241231234"},format="json")
        self.assertEqual(paused.status_code,200,paused.data)
        self.assertFalse(paused.data["active"])
        self.assertEqual(models.PurchaseOrder.objects.get(pk=purchase.data["id"]).supplier_id,supplier_id)
        self.assertEqual(self.po(supplier_id,number="PO-NEW").status_code,400)
        self.use(self.hq)
        self.assertEqual(self.api.patch(f"/api/v1/suppliers/{supplier_id}/",{
            "active":True,"code":"OTHER"},format="json").status_code,400)
        self.assertEqual(self.api.patch(f"/api/v1/suppliers/{supplier_id}/",{
            "active":True},format="json").status_code,200)

    def test_three_way_match_rejects_non_liability_ap_account(self):
        po,line=self.setup_verified()
        invoice=self.invoice(po,line)
        self.assertEqual(invoice.status_code,201)
        blocked=self.approve_invoice(invoice.data["id"],ap_account=self.expense)
        self.assertEqual(blocked.status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),0)
        self.assertEqual(self.approve_invoice(invoice.data["id"]).status_code,200)

    def test_procurement_account_directory_exposes_only_same_org_valid_debit_accounts(self):
        self.use(self.buyer)
        result=self.api.get(f"/api/v1/procurement-accounts/?organisation={self.org.pk}")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual({x["code"] for x in result.data},{"5100","1500"})
        self.assertFalse(any(x["type"]=="liability" for x in result.data))
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/procurement-accounts/?organisation={self.org.pk}").status_code,403)

    def test_approved_invoice_retry_after_month_close_keeps_original_posting(self):
        po,line=self.setup_verified()
        invoice=self.invoice(po,line)
        approved=self.approve_invoice(invoice.data["id"])
        self.assertEqual(approved.status_code,200)
        self.period.locked_by=self.hq2
        self.period.locked_at=timezone.now()
        self.period.save(update_fields=["locked_by","locked_at"])
        again=self.approve_invoice(invoice.data["id"])
        self.assertEqual(again.status_code,200,again.data)
        self.assertEqual(again.data["journal"],approved.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_invoice_posting_cannot_precede_supplier_invoice_date(self):
        po,line=self.setup_verified()
        invoice=self.invoice(po,line)
        self.assertEqual(invoice.status_code,201)
        earlier=self.today-timedelta(days=1)
        forbidden=self.approve_invoice(invoice.data["id"],posting_date=earlier)
        self.assertEqual(forbidden.status_code,400)
        self.assertEqual(models.JournalEntry.objects.count(),0)

    def test_invoice_rejects_cross_company_receipt_and_order_lines(self):
        po,line=self.setup_verified()
        second_supplier=self.new_supplier(code="SUP-002")
        self.assertEqual(second_supplier.status_code,201)
        second_po=self.po(second_supplier.data["id"],number="PO-SECOND")
        self.assertEqual(second_po.status_code,201)
        other_line=second_po.data["lines"][0]["id"]
        self.use(self.clerk)
        attempted=self.api.post("/api/v1/supplier-invoices/",{
            "order":po,"supplier_invoice_number":"INCORRECT-SOURCE",
            "invoice_date":self.today.isoformat(),"due_date":self.today.isoformat(),
            "lines":[{"order_line":other_line,"quantity":"1.000"}]
        },format="json")
        self.assertEqual(attempted.status_code,400)
        self.assertFalse(models.SupplierInvoice.objects.filter(supplier_invoice_number="INCORRECT-SOURCE").exists())

    def test_purchase_order_and_supplier_invoice_stay_branch_scoped(self):
        po,line=self.setup_verified()
        inv=self.invoice(po,line)
        self.assertEqual(inv.status_code,201)
        self.use(self.clerk)
        seen=self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}")
        self.assertEqual(seen.status_code,200)
        self.assertEqual(len(seen.data),1)
        self.assertEqual(seen.data[0]["branch"],self.accra.pk)
        self.use(self.tema_ops)
        self.assertEqual(self.api.get(f"/api/v1/supplier-invoices/?organisation={self.org.pk}").status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/goods-receipts/?organisation={self.org.pk}").status_code,200)
        self.assertEqual(len(self.api.get(f"/api/v1/goods-receipts/?organisation={self.org.pk}").data),0)

    def test_rejected_invoice_can_be_corrected_and_resubmitted_under_same_supplier_number(self):
        po,line=self.setup_verified()
        original=self.invoice(po,line)
        self.assertEqual(original.status_code,201)
        self.use(self.hq)
        rejected=self.api.post(f"/api/v1/supplier-invoices/{original.data['id']}/decision/",{
            "decision":"reject","reason":"Received supplier document was unclear, send corrected original"
        },format="json")
        self.assertEqual(rejected.status_code,200,rejected.data)
        correction=self.invoice(po,line)
        self.assertEqual(correction.status_code,201,correction.data)
        self.assertNotEqual(correction.data["id"],original.data["id"])
        approved=self.approve_invoice(correction.data["id"])
        self.assertEqual(approved.status_code,200,approved.data)
        self.assertEqual(models.SupplierInvoice.objects.filter(
            organisation=self.org,supplier_invoice_number="INV-001",status="rejected").count(),1)
        self.assertEqual(models.SupplierInvoice.objects.filter(
            organisation=self.org,supplier_invoice_number="INV-001",status="approved").count(),1)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_purchase_order_total_overflow_is_rejected_before_approval(self):
        supplier=self.supplier()
        first=self.po(supplier,number="PO-GIANT",quantity="999999999.999",price="99999999.99")
        self.assertEqual(first.status_code,400)
        self.assertFalse(models.PurchaseOrder.objects.filter(number="PO-GIANT").exists())

    def test_invoice_accrual_never_records_a_bank_payment(self):
        po,line=self.setup_verified()
        inv=self.invoice(po,line)
        posted=self.approve_invoice(inv.data["id"])
        self.assertEqual(posted.status_code,200)
        debit=models.JournalLine.objects.get(journal_id=posted.data["journal"],account=self.expense)
        liability=models.JournalLine.objects.get(journal_id=posted.data["journal"],account=self.ap)
        self.assertEqual(debit.debit,liability.credit)
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertFalse(hasattr(models.SupplierInvoice.objects.get(pk=inv.data["id"]),"paid_at"))

    def test_invoice_requires_actual_supplier_claimed_amount_even_direct_api(self):
        po,line=self.setup_verified()
        self.use(self.clerk)
        response=self.api.post("/api/v1/supplier-invoices/",{
            "order":po,"supplier_invoice_number":"INV-NO-TOTAL",
            "invoice_date":self.today.isoformat(),"due_date":self.today.isoformat(),
            "lines":[{"order_line":line,"quantity":"10.000"}]
        },format="json")
        self.assertEqual(response.status_code,400,response.data)
        self.assertFalse(models.SupplierInvoice.objects.filter(supplier_invoice_number="INV-NO-TOTAL").exists())


    def test_po_budget_reservation_respects_same_month_category_and_shared_expense_limits(self):
        budget=self.create_budget("200.00")
        self.assertEqual(budget.status_code,201,budget.data)
        supplier=self.supplier()
        order=self.po(supplier,budget=budget.data["id"])
        self.assertEqual(order.status_code,201,order.data)
        self.assertEqual(order.data["budget_committed"],"125.00")
        self.assertEqual(order.data["budget_category"],"transport")
        self.use(self.hq)
        before=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(before.data[0]["po_pending"],"125.00")
        self.assertEqual(before.data[0]["committed"],"0.00")
        self.assertEqual(before.data[0]["available"],"200.00")
        self.po_approved(order.data["id"])
        after=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(after.data[0]["po_committed"],"125.00")
        self.assertEqual(after.data[0]["committed"],"125.00")
        self.assertEqual(after.data[0]["available"],"75.00")
        self.assertEqual(after.data[0]["expense_committed"],"0.00")
        self.use(self.buyer)
        request=self.api.post("/api/v1/branch-expenses/",{
            "budget":budget.data["id"],"amount":"80.00",
            "vendor":"Field supplier","purpose":"Patrol field operations costs"
        },format="json")
        self.assertEqual(request.status_code,201,request.data)
        self.use(self.hq2)
        denied=self.api.post(f"/api/v1/branch-expenses/{request.data['id']}/decision/",{
            "decision":"approve"
        },format="json")
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertEqual(models.ExpenseRequest.objects.get(pk=request.data["id"]).status,"pending")

    def test_expenses_reserve_first_purchase_order_cannot_exceed_remaining(self):
        budget=self.create_budget("200.00")
        self.use(self.buyer)
        request=self.api.post("/api/v1/branch-expenses/",{
            "budget":budget.data["id"],"amount":"100.00",
            "vendor":"Supply house","purpose":"Patrol equipment"
        },format="json")
        self.assertEqual(request.status_code,201,request.data)
        self.use(self.hq)
        self.assertEqual(self.api.post(f"/api/v1/branch-expenses/{request.data['id']}/decision/",{
            "decision":"approve"
        },format="json").status_code,200)
        supplier=self.supplier()
        order=self.po(supplier,budget=budget.data["id"])
        self.assertEqual(order.status_code,201,order.data)
        self.use(self.hq)
        denied=self.api.post(f"/api/v1/purchase-orders/{order.data['id']}/decision/",{
            "decision":"approve"
        },format="json")
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertEqual(models.PurchaseOrder.objects.get(pk=order.data["id"]).status,"pending")
        result=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(result.data[0]["available"],"100.00")
        self.assertEqual(result.data[0]["po_pending"],"125.00")

    def test_new_order_must_name_budget_when_monthly_budget_exists(self):
        supplier=self.supplier()
        budget=self.create_budget()
        self.assertEqual(budget.status_code,201)
        order=self.po(supplier)
        self.assertEqual(order.status_code,400,order.data)
        self.assertIn("budget",order.data)
        self.assertFalse(models.PurchaseOrder.objects.exists())

    def test_previously_unbudgeted_pending_order_cannot_be_approved_after_budget_created(self):
        supplier=self.supplier()
        order=self.po(supplier)
        self.assertEqual(order.status_code,201,order.data)
        self.assertIsNone(order.data["budget"])
        budget=self.create_budget()
        self.assertEqual(budget.status_code,201)
        self.use(self.hq)
        rejected=self.api.post(f"/api/v1/purchase-orders/{order.data['id']}/decision/",{
            "decision":"approve"
        },format="json")
        self.assertEqual(rejected.status_code,400,rejected.data)

    def test_budget_category_must_belong_to_same_branch_and_month(self):
        supplier=self.supplier()
        tema=self.create_budget(branch=self.tema)
        self.assertEqual(tema.status_code,201)
        self.assertEqual(self.po(supplier,budget=tema.data["id"]).status_code,400)
        prior=self.month.replace(year=self.month.year-1)
        old=self.create_budget(month=prior)
        self.assertEqual(old.status_code,201,old.data)
        self.assertEqual(self.po(supplier,budget=old.data["id"]).status_code,400)
        self.assertFalse(models.PurchaseOrder.objects.exists())

    def test_frozen_monthly_budget_cannot_be_selected_or_approved(self):
        supplier=self.supplier()
        b=self.create_budget()
        order=self.po(supplier,budget=b.data["id"])
        self.assertEqual(order.status_code,201)
        self.use(self.hq)
        self.assertEqual(self.api.patch(f"/api/v1/branch-budgets/{b.data['id']}/",{
            "active":False
        },format="json").status_code,200)
        self.assertEqual(self.po(supplier,budget=b.data["id"],number="PO-FROZEN").status_code,400)
        self.use(self.hq)
        denied=self.api.post(f"/api/v1/purchase-orders/{order.data['id']}/decision/",{
            "decision":"approve"
        },format="json")
        self.assertEqual(denied.status_code,400)

    def test_budget_ceiling_cannot_be_reduced_below_reserved_purchase_orders(self):
        supplier=self.supplier()
        b=self.create_budget("200.00")
        order=self.po(supplier,budget=b.data["id"])
        self.po_approved(order.data["id"])
        self.use(self.hq)
        denied=self.api.patch(f"/api/v1/branch-budgets/{b.data['id']}/",{
            "ceiling":"100.00"
        },format="json")
        self.assertEqual(denied.status_code,400,denied.data)
        allowed=self.api.patch(f"/api/v1/branch-budgets/{b.data['id']}/",{
            "ceiling":"125.00"
        },format="json")
        self.assertEqual(allowed.status_code,200,allowed.data)
        self.assertEqual(allowed.data["available"],"0.00")

    def test_two_purchase_orders_cannot_overcommit_same_budget(self):
        supplier=self.supplier()
        budget=self.create_budget("200.00")
        a=self.po(supplier,budget=budget.data["id"],number="PO-A")
        b=self.po(supplier,budget=budget.data["id"],number="PO-B")
        self.assertEqual(a.status_code,201)
        self.assertEqual(b.status_code,201)
        self.po_approved(a.data["id"])
        self.use(self.hq)
        refused=self.api.post(f"/api/v1/purchase-orders/{b.data['id']}/decision/",{
            "decision":"approve"
        },format="json")
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertEqual(models.PurchaseOrder.objects.filter(status="approved").count(),1)
        self.assertEqual(self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]["available"],"75.00")

    def test_rejected_po_no_longer_pending_and_never_committed(self):
        supplier=self.supplier()
        b=self.create_budget()
        po=self.po(supplier,budget=b.data["id"])
        self.use(self.hq)
        result=self.api.post(f"/api/v1/purchase-orders/{po.data['id']}/decision/",{
            "decision":"reject","reason":"Not required during this shift"
        },format="json")
        self.assertEqual(result.status_code,200,result.data)
        budget=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]
        self.assertEqual(budget["po_committed"],"0.00")
        self.assertEqual(budget["po_pending"],"0.00")
        self.assertEqual(budget["available"],"250.00")

    def test_invoice_accrual_and_credit_do_not_charge_same_po_budget_twice(self):
        supplier=self.supplier()
        b=self.create_budget("200.00")
        order=self.po(supplier,budget=b.data["id"])
        self.po_approved(order.data["id"])
        receipt=self.receipt(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        inv=self.invoice(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(inv.status_code,201,inv.data)
        self.assertEqual(self.approve_invoice(inv.data["id"]).status_code,200)
        self.use(self.hq)
        budget=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]
        self.assertEqual(budget["po_committed"],"125.00")
        self.assertEqual(budget["committed"],"125.00")
        self.assertEqual(budget["available"],"75.00")

    def test_budget_isolation_between_branches(self):
        supplier=self.supplier()
        a=self.create_budget("200.00")
        b=self.create_budget("100.00",branch=self.tema)
        order=self.po(supplier,budget=a.data["id"])
        self.po_approved(order.data["id"])
        self.use(self.tema_ops)
        rows=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(rows.status_code,200,rows.data)
        self.assertEqual(len(rows.data),1)
        self.assertEqual(rows.data[0]["id"],b.data["id"])
        self.assertEqual(rows.data[0]["available"],"100.00")

    def test_explicit_unbudgeted_order_allowed_only_if_no_monthly_allocations(self):
        supplier=self.supplier()
        order=self.po(supplier)
        self.assertEqual(order.status_code,201,order.data)
        self.assertIsNone(order.data["budget"])
        self.po_approved(order.data["id"])
        self.assertEqual(models.PurchaseOrder.objects.get(pk=order.data["id"]).budget_committed,Decimal("0.00"))

    def test_budget_breaks_out_posted_payable_accrual_and_unbilled_po_commitment(self):
        supplier=self.supplier()
        allocation=self.create_budget("200.00")
        order=self.po(supplier,budget=allocation.data["id"])
        self.po_approved(order.data["id"])
        self.use(self.hq)
        before=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(before.status_code,200,before.data)
        self.assertEqual(before.data[0]["po_committed"],"125.00")
        self.assertEqual(before.data[0]["po_accrued"],"0.00")
        self.assertEqual(before.data[0]["po_unbilled"],"125.00")
        receipt=self.receipt(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        inv=self.invoice(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(inv.status_code,201,inv.data)
        self.assertEqual(self.approve_invoice(inv.data["id"]).status_code,200)
        self.use(self.hq)
        posted=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data[0]["po_committed"],"125.00")
        self.assertEqual(posted.data[0]["po_accrued"],"125.00")
        self.assertEqual(posted.data[0]["po_unbilled"],"0.00")
        self.assertEqual(posted.data[0]["available"],"75.00")

    def test_supplier_credit_reduces_accrual_not_original_po_budget_commitment(self):
        supplier=self.supplier()
        allocation=self.create_budget("200.00")
        order=self.po(supplier,budget=allocation.data["id"])
        self.po_approved(order.data["id"])
        receipt=self.receipt(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(receipt.status_code,201)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        inv=self.invoice(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(inv.status_code,201)
        self.assertEqual(self.approve_invoice(inv.data["id"]).status_code,200)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":inv.data["id"],"supplier_credit_number":"CN-BUDGET-001",
            "issued_on":self.today.isoformat(),"reason":"Quantity corrected after inspection review",
            "lines":[{"invoice_line":inv.data["lines"][0]["id"],"quantity":"4.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        decision=self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json")
        self.assertEqual(decision.status_code,200,decision.data)
        report=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(report.status_code,200,report.data)
        self.assertEqual(report.data[0]["po_committed"],"125.00")
        self.assertEqual(report.data[0]["po_accrued"],"75.00")
        self.assertEqual(report.data[0]["po_unbilled"],"50.00")
        self.assertEqual(report.data[0]["available"],"75.00")

    def test_pending_and_rejected_orders_never_consume_budget(self):
        supplier=self.supplier()
        allocation=self.create_budget("100.00")
        request=self.po(supplier,budget=allocation.data["id"])
        self.assertEqual(request.status_code,201,request.data)
        self.use(self.hq)
        pending=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]
        self.assertEqual(pending["po_pending"],"125.00")
        self.assertEqual(pending["po_committed"],"0.00")
        self.assertEqual(pending["available"],"100.00")
        decided=self.api.post(f"/api/v1/purchase-orders/{request.data['id']}/decision/",{
            "decision":"reject","reason":"Over the branch purchase allocation"
        },format="json")
        self.assertEqual(decided.status_code,200,decided.data)
        rejected=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]
        self.assertEqual(rejected["po_pending"],"0.00")
        self.assertEqual(rejected["po_committed"],"0.00")
        self.assertEqual(rejected["available"],"100.00")
