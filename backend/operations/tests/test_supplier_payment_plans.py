"""A supplier remittance approval is never a bank transfer or AP settlement."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.db.models import Sum

from operations import models
from . import test_procurement as fixture


class SupplierPaymentPlanTests(TestCase):
    setUpTestData = fixture.ProcurementTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fixture.ProcurementTests.setUp(self)

    use = fixture.ProcurementTests.use
    new_supplier = fixture.ProcurementTests.new_supplier
    supplier = fixture.ProcurementTests.supplier
    po = fixture.ProcurementTests.po
    create_budget = fixture.ProcurementTests.create_budget
    po_approved = fixture.ProcurementTests.po_approved
    receipt = fixture.ProcurementTests.receipt
    verify = fixture.ProcurementTests.verify
    invoice = fixture.ProcurementTests.invoice
    approve_invoice = fixture.ProcurementTests.approve_invoice

    def setup_invoice(self, supplier=None, ponum="PO-PLAN-001", invnum="INV-PLAN-001",
                      quantity="10.000", claimed_total="125.00", branch=None):
        supplier = supplier or self.supplier()
        order = self.po(supplier, number=ponum, branch=branch, quantity=quantity)
        self.assertEqual(order.status_code,201,order.data)
        po = order.data["id"]
        line = order.data["lines"][0]["id"]
        self.po_approved(po)
        receipt = self.receipt(po, line, quantity=quantity, number="GR-"+ponum)
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.verify(receipt.data["id"]).status_code,200)
        invoice = self.invoice(po,line,quantity=quantity,number=invnum,claimed_total=claimed_total)
        self.assertEqual(invoice.status_code,201,invoice.data)
        self.assertEqual(self.approve_invoice(invoice.data["id"]).status_code,200)
        return supplier,po,invoice.data["id"],invoice.data["lines"][0]["id"]

    def plan(self,supplier,invoice,amount="50.00",reference="PAYPLAN-001",user=None,
             allocations=None,branch=None,**extra):
        self.use(user or self.clerk)
        payload={
            "organisation":self.org.pk,"branch":(branch or self.accra).pk,
            "supplier":supplier, "reference":reference,
            "purpose":"Scheduled partial supplier invoice allocation, subject to bank confirmation",
            "planned_date":self.today.isoformat(),"channel":"bank_transfer",
            "allocations":allocations or [{"invoice":invoice,"amount":amount}],
        }
        payload.update(extra)
        return self.api.post("/api/v1/supplier-payment-plans/",payload,format="json")

    def decision(self,plan,action="approve",user=None,**extra):
        self.use(user or self.hq)
        payload={"decision":action,
                 "reason":"Financial review confirms supporting documentation is accurate"}
        payload.update(extra)
        return self.api.post(f"/api/v1/supplier-payment-plans/{plan}/decision/",
                             payload,format="json")

    def aging(self):
        self.use(self.hq)
        result=self.api.get(f"/api/v1/supplier-payables-aging/?organisation={self.org.pk}")
        self.assertEqual(result.status_code,200,result.data)
        return result.data

    def test_plan_submission_and_approval_do_not_move_money_or_reduce_unpaid_ap(self):
        supplier,po,invoice,line=self.setup_invoice()
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")
        record=self.plan(supplier,invoice)
        self.assertEqual(record.status_code,201,record.data)
        self.assertEqual(record.data["status"],"pending")
        self.assertEqual(record.data["total"],"50.00")
        self.assertEqual(record.data["executed"],False)
        self.assertEqual(record.data["bank_reconciled"],False)
        posted=self.decision(record.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertEqual(posted.data["status"],"approved")
        self.assertEqual(posted.data["ledger_posted"],False)
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")
        self.assertEqual(models.JournalEntry.objects.count(),1)
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertEqual(models.SupplierPaymentAllocation.objects.count(),1)

    def test_independent_approval_and_idempotent_retry(self):
        supplier,po,invoice,line=self.setup_invoice()
        result=self.plan(supplier,invoice)
        self.assertEqual(result.status_code,201)
        self.assertEqual(self.decision(result.data["id"],user=self.clerk).status_code,403)
        self.assertEqual(self.decision(result.data["id"],user=self.buyer).status_code,403)
        posted=self.decision(result.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        again=self.decision(result.data["id"])
        self.assertEqual(again.status_code,200,again.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.filter(status="approved").count(),1)
        self.assertEqual(models.AuditEvent.objects.filter(
            resource="SupplierPaymentPlan",action="approve"
        ).count(),1)

    def test_two_pending_plans_cannot_be_approved_past_invoice_net(self):
        supplier,po,invoice,line=self.setup_invoice()
        first=self.plan(supplier,invoice,"80.00",reference="PAYPLAN-001")
        second=self.plan(supplier,invoice,"80.00",reference="PAYPLAN-002")
        self.assertEqual(first.status_code,201,first.data)
        self.assertEqual(second.status_code,201,second.data)
        self.assertEqual(self.decision(first.data["id"]).status_code,200)
        refused=self.decision(second.data["id"])
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=second.data["id"]).status,"pending")
        self.assertEqual(models.SupplierPaymentAllocation.objects.filter(
            invoice_id=invoice,plan__status="approved"
        ).aggregate(total=Sum("amount"))["total"],Decimal("80.00"))

    def test_partial_remaining_capacity_and_new_plan_after_prior_approved(self):
        supplier,po,invoice,line=self.setup_invoice()
        first=self.plan(supplier,invoice,"80.00")
        self.assertEqual(first.status_code,201,first.data)
        self.assertEqual(self.decision(first.data["id"]).status_code,200)
        self.assertEqual(self.plan(supplier,invoice,"50.00",reference="PAYPLAN-002").status_code,400)
        rest=self.plan(supplier,invoice,"45.00",reference="PAYPLAN-003")
        self.assertEqual(rest.status_code,201,rest.data)
        self.assertEqual(self.decision(rest.data["id"]).status_code,200)
        self.assertEqual(self.plan(supplier,invoice,"0.01",reference="PAYPLAN-004").status_code,400)
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")

    def test_credit_note_before_plan_approval_reduces_eligible_capacity(self):
        supplier,po,invoice,line=self.setup_invoice()
        plan=self.plan(supplier,invoice,"100.00")
        self.assertEqual(plan.status_code,201,plan.data)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice,"supplier_credit_number":"CN-PLAN-001",
            "issued_on":self.today.isoformat(),
            "reason":"Approved corrected billed quantity from original vendor invoice",
            "lines":[{"invoice_line":line,"quantity":"4.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        approved=self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json")
        self.assertEqual(approved.status_code,200,approved.data)
        refused=self.decision(plan.data["id"])
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan.data["id"]).status,"pending")
        self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")

    def test_approved_plan_invalidates_after_later_credit_exceeds_new_payable(self):
        supplier,po,invoice,line=self.setup_invoice()
        plan=self.plan(supplier,invoice,"100.00")
        self.assertEqual(plan.status_code,201)
        self.assertEqual(self.decision(plan.data["id"]).status_code,200)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice,"supplier_credit_number":"CN-PLAN-002",
            "issued_on":self.today.isoformat(),
            "reason":"Supplier has issued a correction to reduce billed quantity",
            "lines":[{"invoice_line":line,"quantity":"4.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        approved=self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json")
        self.assertEqual(approved.status_code,200,approved.data)
        invalidated=models.SupplierPaymentPlan.objects.get(pk=plan.data["id"])
        self.assertEqual(invalidated.status,"requires_review")
        self.assertEqual(models.AuditEvent.objects.filter(
            resource="SupplierPaymentPlan",action="invalidate"
        ).count(),1)
        replacement=self.plan(supplier,invoice,"75.00",reference="PAYPLAN-CORRECTED")
        self.assertEqual(replacement.status_code,201,replacement.data)
        self.assertEqual(self.decision(replacement.data["id"]).status_code,200)
        self.assertEqual(self.aging()["totals"]["outstanding"],"75.00")

    def test_smaller_credit_does_not_invalidate_valid_approved_plan(self):
        supplier,po,invoice,line=self.setup_invoice()
        plan=self.plan(supplier,invoice,"30.00")
        self.assertEqual(plan.status_code,201)
        self.assertEqual(self.decision(plan.data["id"]).status_code,200)
        self.use(self.clerk)
        credit=self.api.post("/api/v1/supplier-credits/",{
            "invoice":invoice,"supplier_credit_number":"CN-PLAN-003",
            "issued_on":self.today.isoformat(),
            "reason":"Supplier credited a one unit billing discrepancy",
            "lines":[{"invoice_line":line,"quantity":"1.000"}]
        },format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        self.use(self.hq)
        self.assertEqual(self.api.post(f"/api/v1/supplier-credits/{credit.data['id']}/decision/",{
            "decision":"approve","posting_date":self.today.isoformat()
        },format="json").status_code,200)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan.data["id"]).status,"approved")
        self.assertEqual(self.aging()["totals"]["outstanding"],"112.50")

    def test_approved_plan_cancel_requires_attestation_and_releases_scheduling_capacity(self):
        supplier,po,invoice,line=self.setup_invoice()
        plan=self.plan(supplier,invoice,"125.00")
        self.assertEqual(plan.status_code,201)
        self.assertEqual(self.decision(plan.data["id"]).status_code,200)
        self.assertEqual(self.decision(plan.data["id"],action="cancel").status_code,400)
        completed=self.decision(plan.data["id"],action="cancel",not_executed=True)
        self.assertEqual(completed.status_code,200,completed.data)
        self.assertEqual(completed.data["status"],"cancelled")
        new=self.plan(supplier,invoice,"125.00",reference="PAYPLAN-REPLACEMENT")
        self.assertEqual(new.status_code,201,new.data)
        self.assertEqual(self.decision(new.data["id"]).status_code,200)
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")

    def test_pending_plan_can_be_withdrawn_and_rejected_without_money_effects(self):
        supplier,po,invoice,line=self.setup_invoice()
        plan=self.plan(supplier,invoice)
        self.assertEqual(plan.status_code,201)
        self.assertEqual(self.decision(plan.data["id"],action="reject").status_code,200)
        self.assertEqual(self.decision(plan.data["id"]).status_code,400)
        another=self.plan(supplier,invoice,reference="PAYPLAN-NEW")
        self.assertEqual(another.status_code,201)
        self.assertEqual(self.decision(another.data["id"],action="cancel",user=self.clerk).status_code,200)
        self.assertEqual(self.aging()["totals"]["outstanding"],"125.00")
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_invoice_selection_rejects_foreign_supplier_and_company(self):
        supplier,po,invoice,line=self.setup_invoice()
        foreign=models.Supplier.objects.create(organisation=self.foreign_org,
            name="Foreign supply",code="FOREIGN",created_by=self.foreign)
        self.assertEqual(self.plan(foreign.pk,invoice).status_code,400)
        self.assertEqual(self.plan(supplier,invoice,branch=self.tema).status_code,403)
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/supplier-payment-plans/?organisation={self.org.pk}").status_code,403)

    def test_branch_finance_access_and_other_tenant_scoping(self):
        supplier,po,invoice,line=self.setup_invoice()
        record=self.plan(supplier,invoice)
        self.assertEqual(record.status_code,201)
        self.use(self.clerk)
        scoped=self.api.get(f"/api/v1/supplier-payment-plans/?organisation={self.org.pk}")
        self.assertEqual(scoped.status_code,200,scoped.data)
        self.assertEqual(len(scoped.data),1)
        self.use(self.tema_ops)
        self.assertEqual(self.api.get(f"/api/v1/supplier-payment-plans/?organisation={self.org.pk}").status_code,403)
        self.use(self.foreign)
        self.assertEqual(self.api.get(f"/api/v1/supplier-payment-plans/?organisation={self.org.pk}").status_code,403)

    def test_multi_invoice_same_supplier_aggregated_instruction(self):
        supplier,po,invoice,line=self.setup_invoice()
        _,po2,invoice2,line2=self.setup_invoice(supplier=supplier,ponum="PO-PLAN-002",invnum="INV-PLAN-002")
        record=self.plan(supplier,invoice,allocations=[
            {"invoice":invoice,"amount":"40.00"},
            {"invoice":invoice2,"amount":"35.00"},
        ])
        self.assertEqual(record.status_code,201,record.data)
        self.assertEqual(record.data["total"],"75.00")
        self.assertEqual(len(record.data["allocations"]),2)
        self.assertEqual(self.decision(record.data["id"]).status_code,200)

    def test_duplicate_invoice_within_plan_is_rejected(self):
        supplier,po,invoice,line=self.setup_invoice()
        record=self.plan(supplier,invoice,allocations=[
            {"invoice":invoice,"amount":"30.00"},
            {"invoice":invoice,"amount":"30.00"},
        ])
        self.assertEqual(record.status_code,400,record.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.count(),0)

    def test_invalid_amounts_future_dates_and_duplicate_reference_are_rejected(self):
        supplier,po,invoice,line=self.setup_invoice()
        for amount in ("0","-1","NaN","Infinity","1.001"):
            result=self.plan(supplier,invoice,amount,reference="PAY-"+amount)
            self.assertEqual(result.status_code,400,(amount,result.data))
        self.assertEqual(self.plan(supplier,invoice,planned_date=(
            self.today + timedelta(days=366)).isoformat()).status_code,400)
        accepted=self.plan(supplier,invoice)
        self.assertEqual(accepted.status_code,201,accepted.data)
        self.assertEqual(self.plan(supplier,invoice,reference="PAYPLAN-001").status_code,400)
        self.assertEqual(models.SupplierPaymentPlan.objects.count(),1)

    def test_unapproved_or_unposted_payable_cannot_be_scheduled(self):
        supplier=self.supplier()
        order=self.po(supplier)
        self.assertEqual(order.status_code,201)
        self.po_approved(order.data["id"])
        bill=self.invoice(order.data["id"],order.data["lines"][0]["id"])
        self.assertEqual(bill.status_code,201,bill.data)
        refused=self.plan(supplier,bill.data["id"])
        self.assertEqual(refused.status_code,400,refused.data)
        self.assertFalse(models.SupplierPaymentPlan.objects.exists())

    def test_does_not_accept_external_payment_proof_as_cleared_funds(self):
        supplier,po,invoice,line=self.setup_invoice()
        record=self.plan(supplier,invoice,external_payment_reference="FAKE-123",
                         bank_reconciled=True,executed=True)
        self.assertEqual(record.status_code,201,record.data)
        self.assertFalse(record.data["executed"])
        self.assertFalse(record.data["bank_reconciled"])
        self.assertFalse(record.data["ledger_posted"])
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_payment_plan_supplier_invoice_must_match_posted_supplier_invoice(self):
        supplier,po,invoice,line=self.setup_invoice()
        self.assertEqual(self.plan(supplier,invoice,"125.01").status_code,400)
        self.assertEqual(self.plan(supplier,invoice,"125.00").status_code,201)

    def test_instructions_with_elapsed_scheduled_date_cannot_be_approved(self):
        supplier,po,invoice,line=self.setup_invoice()
        record=self.plan(supplier,invoice)
        self.assertEqual(record.status_code,201,record.data)
        models.SupplierPaymentPlan.objects.filter(pk=record.data["id"]).update(
            planned_date=self.today-timedelta(days=1)
        )
        denied=self.decision(record.data["id"])
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=record.data["id"]).status,"pending")

    def test_branch_deactivation_prevents_new_plans_and_authorisation(self):
        supplier,po,invoice,line=self.setup_invoice()
        record=self.plan(supplier,invoice)
        self.assertEqual(record.status_code,201)
        models.Branch.objects.filter(pk=self.accra.pk).update(status="inactive")
        self.assertEqual(self.decision(record.data["id"]).status_code,400)
        self.assertEqual(self.plan(supplier,invoice,reference="PAYPLAN-NEW").status_code,403)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=record.data["id"]).status,"pending")
