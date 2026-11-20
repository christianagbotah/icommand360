"""Audited PO closure and safe budget release under verified receipt and AP controls."""
from decimal import Decimal
from django.utils import timezone
from django.test import TestCase
from django.core.cache import cache

from operations import models
from . import test_procurement as _procurement_fixture


class PurchaseOrderClosureTests(TestCase):
    """Reuses procurement test helpers, not its test_* methods or test counters."""

    setUpTestData = _procurement_fixture.ProcurementTests.__dict__["setUpTestData"]
    def setUp(self):
        cache.clear()
        _procurement_fixture.ProcurementTests.setUp(self)
    use = _procurement_fixture.ProcurementTests.use
    new_supplier = _procurement_fixture.ProcurementTests.new_supplier
    supplier = _procurement_fixture.ProcurementTests.supplier
    po = _procurement_fixture.ProcurementTests.po
    create_budget = _procurement_fixture.ProcurementTests.create_budget
    po_approved = _procurement_fixture.ProcurementTests.po_approved
    receipt = _procurement_fixture.ProcurementTests.receipt
    verify = _procurement_fixture.ProcurementTests.verify
    invoice = _procurement_fixture.ProcurementTests.invoice
    approve_invoice = _procurement_fixture.ProcurementTests.approve_invoice

    def setup_budget_order(self, ceiling="200.00", number="PO-CLOSE"):
        supplier = self.supplier()
        b = self.create_budget(ceiling)
        self.assertEqual(b.status_code, 201, b.data)
        order = self.po(supplier, number=number, budget=b.data["id"])
        self.assertEqual(order.status_code, 201, order.data)
        self.po_approved(order.data["id"])
        return b.data["id"], order.data["id"], order.data["lines"][0]["id"]

    def create_closure(self, po, user=None, reason="Supplier fulfilled only part of the approved order",
                       evidence="SIGNED-GRN-2026-001"):
        self.use(user or self.buyer)
        return self.api.post("/api/v1/purchase-order-closures/",{
            "order":po,"reason":reason,"evidence_reference":evidence
        },format="json")

    def decide_closure(self, closure, user=None, decision="approve",
                       reason="Validated with physical receiving and supplier records"):
        self.use(user or self.hq2)
        return self.api.post(f"/api/v1/purchase-order-closures/{closure}/decision/",{
            "decision":decision,"reason":reason
        },format="json")

    def budget_data(self):
        self.use(self.hq)
        response=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(response.status_code,200,response.data)
        return response.data[0]

    def test_unreceived_po_closes_with_full_budget_release(self):
        b,po,line=self.setup_budget_order()
        self.assertEqual(self.budget_data()["available"],"75.00")
        requested=self.create_closure(po)
        self.assertEqual(requested.status_code,201,requested.data)
        self.assertEqual(requested.data["preview"]["proposed_release"],"125.00")
        self.assertEqual(self.budget_data()["available"],"75.00")
        completed=self.decide_closure(requested.data["id"])
        self.assertEqual(completed.status_code,200,completed.data)
        self.assertEqual(completed.data["status"],"approved")
        self.assertEqual(completed.data["released_commitment"],"125.00")
        self.assertEqual(completed.data["retained_commitment"],"0.00")
        self.assertEqual(models.PurchaseOrder.objects.get(pk=po).status,"closed")
        self.assertEqual(models.PurchaseOrder.objects.get(pk=po).budget_committed,Decimal("125.00"))
        self.assertEqual(models.PurchaseOrder.objects.get(pk=po).budget_released,Decimal("125.00"))
        summary=self.budget_data()
        self.assertEqual(summary["po_committed"],"0.00")
        self.assertEqual(summary["po_released"],"125.00")
        self.assertEqual(summary["po_original_authorised"],"125.00")
        self.assertEqual(summary["available"],"200.00")
        self.assertEqual(models.JournalEntry.objects.count(),0)
        self.assertEqual(models.GoodsReceipt.objects.count(),0)

    def test_partially_verified_receipt_retains_exact_value(self):
        b,po,line=self.setup_budget_order()
        receipt=self.receipt(po,line,quantity="4.000")
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(req.data["preview"]["retained_value"],"50.00")
        self.assertEqual(req.data["preview"]["proposed_release"],"75.00")
        completed=self.decide_closure(req.data["id"])
        self.assertEqual(completed.status_code,200,completed.data)
        self.assertEqual(completed.data["retained_commitment"],"50.00")
        self.assertEqual(completed.data["released_commitment"],"75.00")
        summary=self.budget_data()
        self.assertEqual(summary["committed"],"50.00")
        self.assertEqual(summary["po_committed"],"50.00")
        self.assertEqual(summary["po_unbilled"],"50.00")
        self.assertEqual(summary["available"],"150.00")

    def test_fully_verified_receipt_closure_retains_full_authorisation(self):
        b,po,line=self.setup_budget_order()
        delivery=self.receipt(po,line)
        self.assertEqual(delivery.status_code,201)
        self.assertEqual(self.verify(delivery.data["id"]).status_code,200)
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(req.data["preview"]["proposed_release"],"0.00")
        posted=self.decide_closure(req.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["retained_commitment"],"125.00")
        self.assertEqual(posted.data["released_commitment"],"0.00")
        self.assertEqual(self.budget_data()["available"],"75.00")

    def test_completed_receipt_and_invoice_ledger_untouched_on_close(self):
        b,po,line=self.setup_budget_order()
        receipt=self.receipt(po,line)
        self.assertEqual(receipt.status_code,201)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        bill=self.invoice(po,line)
        self.assertEqual(bill.status_code,201)
        posted=self.approve_invoice(bill.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        journal_id=posted.data["journal"]
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201)
        closed=self.decide_closure(req.data["id"])
        self.assertEqual(closed.status_code,200,closed.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.JournalEntry.objects.get(pk=journal_id).status,"posted")
        self.assertEqual(models.SupplierInvoice.objects.get(pk=bill.data["id"]).status,"approved")
        self.assertEqual(self.budget_data()["po_accrued"],"125.00")

    def test_pending_delivery_prevents_request_and_does_not_release(self):
        b,po,line=self.setup_budget_order()
        receipt=self.receipt(po,line,quantity="4.000")
        self.assertEqual(receipt.status_code,201)
        denied=self.create_closure(po)
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertFalse(models.PurchaseOrderClosure.objects.exists())
        self.assertEqual(self.budget_data()["available"],"75.00")

    def test_new_pending_delivery_blocks_closure_after_request(self):
        b,po,line=self.setup_budget_order()
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)
        receipt=self.receipt(po,line,quantity="4.000")
        self.assertEqual(receipt.status_code,201)
        denied=self.decide_closure(req.data["id"])
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertEqual(models.PurchaseOrderClosure.objects.get(pk=req.data["id"]).status,"pending")
        self.assertEqual(self.budget_data()["available"],"75.00")
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        posted=self.decide_closure(req.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["released_commitment"],"75.00")

    def test_pending_supplier_invoice_must_be_resolved_before_closure(self):
        b,po,line=self.setup_budget_order()
        receipt=self.receipt(po,line)
        self.assertEqual(receipt.status_code,201)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        bill=self.invoice(po,line)
        self.assertEqual(bill.status_code,201,bill.data)
        denied=self.create_closure(po)
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertEqual(self.approve_invoice(bill.data["id"]).status_code,200)
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)

    def test_closer_cannot_be_requester_po_author_or_original_po_approver(self):
        b,po,line=self.setup_budget_order()
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(self.decide_closure(req.data["id"],user=self.buyer).status_code,403)
        self.assertEqual(self.decide_closure(req.data["id"],user=self.hq).status_code,403)
        self.assertEqual(self.decide_closure(req.data["id"],user=self.clerk).status_code,403)
        self.assertEqual(self.decide_closure(req.data["id"],user=self.hq2).status_code,200)

    def test_closing_is_idempotent_and_rejects_receipts_and_invoices_after_close(self):
        b,po,line=self.setup_budget_order()
        req=self.create_closure(po)
        posted=self.decide_closure(req.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        retried=self.decide_closure(req.data["id"])
        self.assertEqual(retried.status_code,200,retried.data)
        self.assertEqual(retried.data["released_commitment"],"125.00")
        self.assertEqual(models.PurchaseOrderClosure.objects.count(),1)
        self.assertEqual(self.receipt(po,line).status_code,400)
        self.assertEqual(self.invoice(po,line).status_code,400)
        self.assertEqual(self.budget_data()["available"],"200.00")

    def test_rejected_closure_preserves_order_and_can_be_resubmitted(self):
        b,po,line=self.setup_budget_order()
        first=self.create_closure(po)
        self.assertEqual(first.status_code,201,first.data)
        self.assertEqual(self.create_closure(po).status_code,400)
        denied=self.decide_closure(first.data["id"],decision="reject",reason="Additional supplier confirmation is required")
        self.assertEqual(denied.status_code,200,denied.data)
        self.assertEqual(denied.data["status"],"rejected")
        self.assertEqual(self.decide_closure(first.data["id"]).status_code,400)
        self.assertEqual(models.PurchaseOrder.objects.get(pk=po).status,"approved")
        second=self.create_closure(po)
        self.assertEqual(second.status_code,201,second.data)
        self.assertEqual(self.decide_closure(second.data["id"]).status_code,200)
        self.assertEqual(models.PurchaseOrderClosure.objects.count(),2)

    def test_foreign_tenant_branch_and_guard_not_authorized(self):
        b,po,line=self.setup_budget_order()
        self.assertEqual(self.create_closure(po,user=self.foreign).status_code,403)
        self.assertEqual(self.create_closure(po,user=self.tema_ops).status_code,403)
        self.use(self.tema_ops)
        scoped=self.api.get(f"/api/v1/purchase-order-closures/?organisation={self.org.pk}")
        self.assertEqual(scoped.status_code,200)
        self.assertEqual(scoped.data,[])
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/purchase-order-closures/?organisation={self.org.pk}").status_code,403)
        note=self.create_closure(po)
        self.assertEqual(note.status_code,201)
        self.assertEqual(self.decide_closure(note.data["id"],user=self.foreign).status_code,403)

    def test_evidence_and_justification_are_mandatory(self):
        b,po,line=self.setup_budget_order()
        self.assertEqual(self.create_closure(po,evidence="").status_code,400)
        self.assertEqual(self.create_closure(po,reason="short").status_code,400)
        self.assertFalse(models.PurchaseOrderClosure.objects.exists())
        self.assertEqual(self.create_closure(po).status_code,201)

    def test_closing_historical_month_budget_does_not_require_active_current_month(self):
        b,po,line=self.setup_budget_order()
        req=self.create_closure(po)
        self.use(self.hq)
        freeze=self.api.patch(f"/api/v1/branch-budgets/{b}/",{"active":False},format="json")
        self.assertEqual(freeze.status_code,200,freeze.data)
        posted=self.decide_closure(req.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(self.budget_data()["available"],"200.00")

    def test_unbudgeted_legacy_order_can_close_with_no_money_released(self):
        supplier=self.supplier()
        order=self.po(supplier,number="PO-UNBUDGETED-CLOSE")
        self.assertEqual(order.status_code,201,order.data)
        self.po_approved(order.data["id"])
        req=self.create_closure(order.data["id"])
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(req.data["preview"]["proposed_release"],"0.00")
        closed=self.decide_closure(req.data["id"])
        self.assertEqual(closed.status_code,200,closed.data)
        self.assertEqual(closed.data["released_commitment"],"0.00")
        self.assertEqual(models.PurchaseOrder.objects.get(pk=order.data["id"]).status,"closed")

    def test_partial_closure_does_not_interfere_with_other_budgeted_purchase(self):
        supplier=self.supplier()
        b=self.create_budget("300.00")
        a=self.po(supplier,number="PO-A",budget=b.data["id"])
        c=self.po(supplier,number="PO-C",budget=b.data["id"])
        self.assertEqual(a.status_code,201,a.data)
        self.assertEqual(c.status_code,201,c.data)
        self.po_approved(a.data["id"])
        self.po_approved(c.data["id"])
        self.assertEqual(self.budget_data()["available"],"50.00")
        req=self.create_closure(a.data["id"])
        self.assertEqual(self.decide_closure(req.data["id"]).status_code,200)
        self.assertEqual(self.budget_data()["po_committed"],"125.00")
        self.assertEqual(self.budget_data()["available"],"175.00")
        self.assertEqual(models.PurchaseOrder.objects.get(pk=c.data["id"]).status,"approved")

    def test_approved_credit_note_does_not_release_verified_value(self):
        b,po,line=self.setup_budget_order()
        receipt=self.receipt(po,line)
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        invoice=self.invoice(po,line)
        self.assertEqual(invoice.status_code,201,invoice.data)
        self.assertEqual(self.approve_invoice(invoice.data["id"]).status_code,200)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice.data["id"],"supplier_credit_number":"CN-CLOSE-001",
            "issued_on":self.today.isoformat(),
            "reason":"Vendor confirmed billing correction after receiving",
            "lines":[{"invoice_line":invoice.data["lines"][0]["id"],"quantity":"4.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        self.assertEqual(self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json").status_code,200)
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(req.data["preview"]["proposed_release"],"0.00")
        closed=self.decide_closure(req.data["id"])
        self.assertEqual(closed.status_code,200,closed.data)
        report=self.budget_data()
        self.assertEqual(report["po_committed"],"125.00")
        self.assertEqual(report["po_accrued"],"75.00")
        self.assertEqual(report["available"],"75.00")

    def test_closure_is_a_budget_control_not_cash_or_ledger_payment(self):
        b,po,line=self.setup_budget_order()
        req=self.create_closure(po)
        result=self.decide_closure(req.data["id"])
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(models.JournalEntry.objects.count(),0)
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertEqual(models.ExpenseRequest.objects.count(),0)
        self.assertEqual(models.AuditEvent.objects.filter(
            organisation=self.org,resource="PurchaseOrderClosure",action="approve"
        ).count(),1)

    def test_released_capacity_can_fund_a_new_purchase_order(self):
        supplier=self.supplier()
        b=self.create_budget("250.00")
        first=self.po(supplier,budget=b.data["id"],number="PO-RELEASE-FIRST")
        self.assertEqual(first.status_code,201,first.data)
        self.po_approved(first.data["id"])
        self.assertEqual(self.budget_data()["available"],"125.00")
        requested=self.create_closure(first.data["id"])
        self.assertEqual(requested.status_code,201,requested.data)
        closed=self.decide_closure(requested.data["id"])
        self.assertEqual(closed.status_code,200,closed.data)
        self.assertEqual(self.budget_data()["available"],"250.00")
        second=self.po(supplier,budget=b.data["id"],number="PO-RELEASE-SECOND")
        self.assertEqual(second.status_code,201,second.data)
        self.po_approved(second.data["id"])
        self.assertEqual(self.budget_data()["po_committed"],"125.00")
        self.assertEqual(self.budget_data()["po_released"],"125.00")
        self.assertEqual(self.budget_data()["available"],"125.00")
        self.assertEqual(models.PurchaseOrder.objects.get(pk=first.data["id"]).status,"closed")

    def test_approved_budget_ceiling_can_be_reduced_to_retained_value_only(self):
        b,po,line=self.setup_budget_order()
        received=self.receipt(po,line,quantity="4.000")
        self.assertEqual(received.status_code,201,received.data)
        self.assertEqual(self.verify(received.data["id"]).status_code,200)
        request=self.create_closure(po)
        self.assertEqual(request.status_code,201)
        self.assertEqual(self.decide_closure(request.data["id"]).status_code,200)
        self.use(self.hq)
        below=self.api.patch(f"/api/v1/branch-budgets/{b}/",{
            "ceiling":"49.99"
        },format="json")
        self.assertEqual(below.status_code,400,below.data)
        exact=self.api.patch(f"/api/v1/branch-budgets/{b}/",{
            "ceiling":"50.00"
        },format="json")
        self.assertEqual(exact.status_code,200,exact.data)
        self.assertEqual(exact.data["committed"],"50.00")
        self.assertEqual(exact.data["available"],"0.00")


    def test_fractional_verified_goods_never_release_last_cent_of_delivery(self):
        supplier=self.supplier()
        budget=self.create_budget("200.00")
        po=self.po(supplier,number="PO-TINY-ACCEPT",budget=budget.data["id"],
                   quantity="10.000",price="0.01")
        self.assertEqual(po.status_code,201,po.data)
        self.po_approved(po.data["id"])
        received=self.receipt(po.data["id"],po.data["lines"][0]["id"],quantity="0.001")
        self.assertEqual(received.status_code,201,received.data)
        self.assertEqual(self.verify(received.data["id"]).status_code,200)
        req=self.create_closure(po.data["id"])
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(req.data["preview"]["retained_value"],"0.01")
        self.assertEqual(req.data["preview"]["proposed_release"],"0.09")
        post=self.decide_closure(req.data["id"])
        self.assertEqual(post.status_code,200,post.data)
        self.assertEqual(self.budget_data()["po_committed"],"0.01")

    def test_late_invoice_on_closed_order_uses_only_previously_verified_delivery(self):
        b,po,line=self.setup_budget_order()
        receipt=self.receipt(po,line,quantity="4.000")
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        req=self.create_closure(po)
        self.assertEqual(req.status_code,201,req.data)
        close=self.decide_closure(req.data["id"])
        self.assertEqual(close.status_code,200,close.data)
        self.assertEqual(close.data["released_commitment"],"75.00")
        self.assertEqual(self.receipt(po,line,quantity="1.000",number="GR-AFTER-CLOSE").status_code,400)
        too_many=self.invoice(po,line,quantity="6.000",number="INV-TOO-MUCH",
                              claimed_total="75.00")
        self.assertEqual(too_many.status_code,400,too_many.data)
        late=self.invoice(po,line,quantity="4.000",number="INV-VERIFIED-LATE",
                          claimed_total="50.00")
        self.assertEqual(late.status_code,201,late.data)
        posted=self.approve_invoice(late.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["status"],"approved")
        self.assertEqual(models.JournalEntry.objects.count(),1)
        budget=self.budget_data()
        self.assertEqual(budget["po_committed"],"50.00")
        self.assertEqual(budget["po_accrued"],"50.00")
        self.assertEqual(budget["po_unbilled"],"0.00")
        self.assertEqual(budget["po_released"],"75.00")
        self.assertEqual(budget["available"],"150.00")
        self.assertEqual(models.PurchaseOrder.objects.get(pk=po).status,"closed")

    def test_multiple_fractional_supplier_invoices_cannot_overaccrue_single_verified_cent(self):
        supplier=self.supplier()
        po=self.po(supplier,number="PO-ROUNDING-ACCRUAL",price="5.01",quantity="0.002")
        self.assertEqual(po.status_code,201,po.data)
        self.po_approved(po.data["id"])
        receipt=self.receipt(po.data["id"],po.data["lines"][0]["id"],quantity="0.002")
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        first=self.invoice(po.data["id"],po.data["lines"][0]["id"],
                           quantity="0.001",number="INV-FRACTION-A",claimed_total="0.01")
        self.assertEqual(first.status_code,201,first.data)
        self.assertEqual(self.approve_invoice(first.data["id"]).status_code,200)
        second=self.invoice(po.data["id"],po.data["lines"][0]["id"],
                            quantity="0.001",number="INV-FRACTION-B",claimed_total="0.01")
        self.assertEqual(second.status_code,201,second.data)
        rejected=self.approve_invoice(second.data["id"])
        self.assertEqual(rejected.status_code,400,rejected.data)
        self.assertIn("match",rejected.data)
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.SupplierInvoice.objects.filter(status="approved").count(),1)
