"""Supplier remittance plans: independently approved allocations, never cash settlement.

This module reserves intent to pay on approved source AP invoices. It does not
create a bank payment, mark AP invoices paid, or post GL cash journals.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .ledger_views import audit, day, integer, text_field, validate, FINANCE_ROLES
from .procurement_views import hq, permitted, positive, scoped_rows
from .bank_return_accounting import bank_payment_totals

ZERO = Decimal("0.00")


def _plans_qs():
    return models.SupplierPaymentPlan.objects.select_related(
        "supplier", "branch", "submitted_by", "decided_by"
    ).prefetch_related("allocations__invoice")


def plan_data(plan):
    allocations = list(plan.allocations.all())
    return {
        "id": plan.pk, "organisation": plan.organisation_id,
        "branch": plan.branch_id, "branch_name": plan.branch.name,
        "supplier": plan.supplier_id, "supplier_name": plan.supplier.name,
        "reference": plan.reference, "purpose": plan.purpose,
        "channel": plan.channel, "planned_date": plan.planned_date.isoformat(),
        "status": plan.status, "submitted_by": plan.submitted_by.username,
        "submitted_at": plan.submitted_at.isoformat(),
        "decided_by": plan.decided_by.username if plan.decided_by_id else None,
        "decided_at": plan.decided_at.isoformat() if plan.decided_at else None,
        "decision_note": plan.decision_note,
        "total": f"{sum((row.amount for row in allocations), ZERO):.2f}",
        "allocations": [{
            "id": row.pk, "invoice": row.invoice_id,
            "invoice_number": row.invoice.supplier_invoice_number,
            "amount": f"{row.amount:.2f}",
        } for row in allocations],
        "executed": plan.status in ("settled", "partially_returned", "reversed"),
        "bank_reconciled": plan.status in ("settled", "partially_returned", "reversed"),
        "ledger_posted": plan.status in ("settled", "partially_returned", "reversed"),
        "bank_reversed": plan.status == "reversed",
        "bank_partially_returned": plan.status == "partially_returned",
        "bank_api_verified": False,
        "settlement_basis": "manual_statement_attestation" if plan.status in ("settled", "partially_returned", "reversed") else None
    }


def invoice_plan_capacity(invoice):
    """Net AP liability less approved plans and source-linked posted settlements."""
    if invoice.status != "approved" or not invoice.journal_id or invoice.journal.status != "posted":
        raise ValidationError({"invoice": "Payment plans require a posted supplier payable."})
    gross = sum((line.total for line in invoice.lines.select_related("order_line").all()), ZERO)
    credited = models.SupplierCreditLine.objects.filter(
        invoice_line__invoice=invoice, note__status="approved"
    ).aggregate(total=Sum("posted_amount"))["total"] or ZERO
    approved = models.SupplierPaymentAllocation.objects.filter(
        invoice=invoice, plan__status="approved"
    ).aggregate(total=Sum("amount"))["total"] or ZERO
    _, _, net_bank_paid = bank_payment_totals(invoice)
    allocated = approved + net_bank_paid
    net = gross - credited
    if net < ZERO:
        raise ValidationError({"ledger": "Supplier credit corrections exceed the source payable."})
    if allocated > net:
        raise ValidationError({"plan": "Previously approved instructions exceed the revised payable. Finance must re-review affected plans."})
    return net, allocated, net - allocated


@api_view(["GET", "POST"])
def payment_plans(request):
    if request.method == "GET":
        qs = scoped_rows(request, models.SupplierPaymentPlan, request.query_params, FINANCE_ROLES)
        records = list(_plans_qs().filter(pk__in=qs.values("pk"))[:200])
        return Response([plan_data(item) for item in records])

    org_id = integer(request.data.get("organisation"), "organisation")
    branch_id = integer(request.data.get("branch"), "branch")
    supplier_id = integer(request.data.get("supplier"), "supplier")
    permitted(request, org_id, branch_id, FINANCE_ROLES)
    supplier = models.Supplier.objects.filter(
        pk=supplier_id, organisation_id=org_id, active=True
    ).first()
    if not supplier:
        raise ValidationError({"supplier": "Choose an active supplier belonging to this company."})
    branch = models.Branch.objects.filter(
        pk=branch_id, organisation_id=org_id
    ).first()
    if not branch or branch.status != "active":
        raise ValidationError({"branch": "Choose an active branch for this supplier's invoices."})
    reference = text_field(request.data.get("reference"), "reference", 3, 90)
    purpose = text_field(request.data.get("purpose"), "purpose", 12, 500)
    channel = str(request.data.get("channel") or "")
    if channel not in models.SupplierPaymentPlan.Channel.values:
        raise ValidationError({"channel": "Choose bank transfer, mobile money or another external payment channel."})
    planned_date = day(request.data.get("planned_date"), "planned_date")
    if not timezone.localdate() <= planned_date <= timezone.localdate() + timedelta(days=365):
        raise ValidationError({"planned_date": "Scheduled external payment must be within the next 365 days."})
    raw = request.data.get("allocations")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 30 or any(not isinstance(x, dict) for x in raw):
        raise ValidationError({"allocations": "Provide 1–30 valid invoice allocations."})
    allocations = {}
    for line in raw:
        invoice_id = integer(line.get("invoice"), "invoice")
        if invoice_id in allocations:
            raise ValidationError({"allocations": "A supplier invoice may appear only once in a payment plan."})
        allocations[invoice_id] = positive(line.get("amount"), "amount")
    ids = sorted(allocations)
    lookup = list(models.SupplierInvoice.objects.filter(pk__in=ids).values("pk", "order_id"))
    if len(lookup) != len(ids):
        raise ValidationError({"invoice": "One or more supplier invoices were not found."})
    with transaction.atomic():
        # Invoice approval and supplier credits use PO row locks. Serialize
        # against BOTH before checking intended payment amount and source AP.
        po_ids = sorted({row["order_id"] for row in lookup})
        list(models.PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by("pk"))
        invoices = {
            invoice.pk: invoice
            for invoice in models.SupplierInvoice.objects.select_for_update(of=("self",)).filter(
                pk__in=ids
            ).select_related("journal")
        }
        for invoice_id in ids:
            invoice = invoices[invoice_id]
            if (
                invoice.organisation_id != org_id or
                invoice.branch_id != branch_id or
                invoice.supplier_id != supplier_id
            ):
                raise ValidationError({"invoice": "All invoices must belong to the same company, branch and supplier."})
            net, reserved, available = invoice_plan_capacity(invoice)
            if allocations[invoice_id] > available:
                raise ValidationError({"amount": f"Invoice {invoice.supplier_invoice_number} has only ₵{available:.2f} unplanned payable value."})
        plan = models.SupplierPaymentPlan(
            organisation_id=org_id, branch_id=branch_id, supplier=supplier,
            reference=reference, purpose=purpose, channel=channel,
            planned_date=planned_date, submitted_by=request.user
        )
        validate(plan)
        plan.save()
        for invoice_id in ids:
            allocation = models.SupplierPaymentAllocation(
                plan=plan, invoice=invoices[invoice_id], amount=allocations[invoice_id]
            )
            validate(allocation)
            allocation.save()
        audit(org_id, request.user, "request", "SupplierPaymentPlan", plan.pk, {
            "branch_id": branch_id, "supplier_id": supplier_id,
            "reference": reference, "invoices": ids,
            "total": f"{sum(allocations.values(), ZERO):.2f}",
            "note": "Approval request only: no transfer, banking confirmation or ledger cash posting"
        })
    return Response(plan_data(_plans_qs().get(pk=plan.pk)), status=201)


@api_view(["POST"])
def payment_plan_decision(request, pk):
    action = str(request.data.get("decision") or "")
    if action not in ("approve", "reject", "cancel"):
        raise ValidationError({"decision": "Choose approve, reject or cancel."})
    reason = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if action in ("reject", "cancel") and len(reason) < 8:
        raise ValidationError({"reason": "Explain rejection or cancellation in at least eight characters."})
    lookup = models.SupplierPaymentPlan.objects.filter(pk=pk).values(
        "organisation_id", "status", "submitted_by_id"
    ).first()
    if not lookup:
        raise ValidationError({"plan": "Supplier payment instruction not found."})
    if action == "cancel" and lookup["status"] == "pending" and lookup["submitted_by_id"] == request.user.pk:
        # Branch finance may retract their own instruction only while their
        # original company/branch authorization is still active.
        source = models.SupplierPaymentPlan.objects.only("branch_id").get(pk=pk)
        permitted(request, lookup["organisation_id"], source.branch_id, FINANCE_ROLES)
    else:
        hq(request, lookup["organisation_id"])
    if action == "cancel" and lookup["status"] == "approved" and request.data.get("not_executed") is not True:
        raise ValidationError({"not_executed": "Explicitly confirm no external transfer has been executed before cancelling an approved instruction."})
    with transaction.atomic():
        # Lock the source POs, then invoice rows, then instruction. The same PO
        # lock serializes approvals with supplier credit corrections.
        rows = list(models.SupplierPaymentAllocation.objects.filter(plan_id=pk).values(
            "invoice_id", "invoice__order_id"
        ))
        if not rows:
            raise ValidationError({"allocations": "Payment plan is missing invoice allocations."})
        po_ids = sorted({row["invoice__order_id"] for row in rows})
        list(models.PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by("pk"))
        invoice_ids = sorted({row["invoice_id"] for row in rows})
        invoices = {
            obj.pk: obj for obj in models.SupplierInvoice.objects.select_for_update(of=("self",)).filter(
                pk__in=invoice_ids
            ).select_related("journal")
        }
        plan = models.SupplierPaymentPlan.objects.select_for_update().get(pk=pk)
        if action == "approve" and plan.status == "approved":
            return Response(plan_data(_plans_qs().get(pk=pk)))
        if action in ("approve", "reject") and plan.status != "pending":
            raise ValidationError({"plan": "Only pending payment plans can be approved or rejected."})
        if action == "cancel" and plan.status not in ("pending", "approved", "requires_review"):
            raise ValidationError({"plan": "This payment plan cannot be cancelled again."})
        if action == "approve":
            if plan.branch.status != "active":
                raise ValidationError({"branch": "A frozen or inactive branch cannot authorize new supplier payment instructions."})
            if plan.planned_date < timezone.localdate():
                raise ValidationError({"planned_date": "The scheduled instruction date has passed. Create a new current-dated plan."})
            if plan.submitted_by_id == request.user.pk:
                raise PermissionDenied("A payment-plan submitter cannot independently approve their own instructions.")
            for row in plan.allocations.all():
                invoice = invoices[row.invoice_id]
                if (
                    invoice.organisation_id != plan.organisation_id or
                    invoice.branch_id != plan.branch_id or
                    invoice.supplier_id != plan.supplier_id
                ):
                    raise ValidationError({"invoice": "Source invoice ownership changed; review required."})
                _, _, available = invoice_plan_capacity(invoice)
                if row.amount > available:
                    raise ValidationError({"amount": f"Invoice {invoice.supplier_invoice_number} has only ₵{available:.2f} available for a new payment instruction."})
            plan.status = "approved"
        elif action == "reject":
            plan.status = "rejected"
        else:
            if plan.status == "approved":
                hq(request, plan.organisation_id)
                if request.data.get("not_executed") is not True:
                    raise ValidationError({"not_executed": "Cancellation requires attestation of no external execution."})
            elif plan.submitted_by_id != request.user.pk:
                hq(request, plan.organisation_id)
            plan.status = "cancelled"
        plan.decided_by = request.user
        plan.decided_at = timezone.now()
        plan.decision_note = reason
        plan.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
        audit(plan.organisation_id, request.user, action, "SupplierPaymentPlan", plan.pk, {
            "branch_id": plan.branch_id, "supplier_id": plan.supplier_id,
            "reference": plan.reference,
            "total": f"{sum((item.amount for item in plan.allocations.all()), ZERO):.2f}",
            "not_executed": action == "cancel" and request.data.get("not_executed") is True,
            "money_moved": False, "ledger_cash_posted": False, "reason": reason
        })
    return Response(plan_data(_plans_qs().get(pk=pk)))
