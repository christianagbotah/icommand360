"""Two-person authorized purchase-order closure with safeguarded unused-budget release."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .ledger_views import audit, integer, text_field, validate
from .procurement_views import BUYERS, hq, permitted, scoped_rows

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def closure_valuation(order):
    """Value to KEEP reserved, supported by verified receipt OR posted AP.

    A receipt may have been verified without a supplier invoice yet; it remains
    a real obligation. Posted invoices are checked separately and the larger
    amount per PO line is protected. Supplier credits reduce billed net value
    but never erase the original verified delivery evidence.
    """
    if order.status != "approved":
        raise ValidationError({"order": "Only approved, open purchase orders may be closed."})
    if models.GoodsReceipt.objects.filter(order=order, status="pending").exists():
        raise ValidationError({"receipts": "Resolve outstanding delivery verification before closing this order."})
    if models.SupplierInvoice.objects.filter(order=order, status="pending").exists():
        raise ValidationError({"invoices": "Approve or reject all pending supplier invoices before closing this order."})
    line_items = list(models.PurchaseOrderLine.objects.filter(order=order).order_by("line_number"))
    retained = ZERO
    original = ZERO
    lines = []
    for item in line_items:
        accepted = models.GoodsReceiptLine.objects.filter(
            order_line=item, receipt__status="verified"
        ).aggregate(total=Sum("quantity"))["total"] or ZERO
        billed = models.SupplierInvoiceLine.objects.filter(
            order_line=item, invoice__status="approved"
        ).aggregate(total=Sum("quantity"))["total"] or ZERO
        credited = models.SupplierCreditLine.objects.filter(
            invoice_line__order_line=item, note__status="approved"
        ).aggregate(total=Sum("quantity"))["total"] or ZERO
        billed_total = models.SupplierInvoiceLine.objects.filter(
            order_line=item, invoice__status="approved"
        )
        billed_amount = sum((bill.total for bill in billed_total), ZERO)
        credits_amount = models.SupplierCreditLine.objects.filter(
            invoice_line__order_line=item, note__status="approved"
        ).aggregate(total=Sum("posted_amount"))["total"] or ZERO
        billed_net = (billed_amount - credits_amount).quantize(CENT)
        accepted_value = (accepted * item.unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
        # Quantities have 3 decimals; even a physically verified sub-cent
        # fraction must retain at least one cent rather than releasing 100%.
        if accepted > ZERO and accepted_value < CENT:
            accepted_value = CENT
        ordered_value = item.total
        if (
            accepted < ZERO or accepted > item.quantity or
            billed < credited or billed - credited > accepted or
            billed_net < ZERO or billed_net > ordered_value or
            accepted_value > ordered_value
        ):
            raise ValidationError({"match": "Purchase order quantity or accounting reconciliation failed. Finance must investigate before releasing funds."})
        keep = max(accepted_value, billed_net)
        retained += keep
        original += ordered_value
        lines.append({
            "order_line": item.pk, "description": item.description,
            "ordered_quantity": f"{item.quantity:.3f}",
            "verified_quantity": f"{accepted:.3f}",
            "net_billed_quantity": f"{billed-credited:.3f}",
            "ordered_value": f"{ordered_value:.2f}",
            "retained_value": f"{keep:.2f}",
            "unused_value": f"{ordered_value-keep:.2f}",
        })
    if not line_items or original <= ZERO:
        raise ValidationError({"order": "Purchase order has no eligible lines for closure."})
    if order.budget_id:
        if original != order.budget_committed:
            raise ValidationError({"budget": "Order value no longer agrees with the original authorized budget; manual investigation is required."})
        if retained > order.budget_committed:
            raise ValidationError({"budget": "Received or invoiced order value exceeds the original spending authorization."})
        release = (order.budget_committed - retained).quantize(CENT)
    else:
        release = ZERO
    return {
        "original_value": original, "retained_value": retained,
        "unused_value": original - retained,
        "release": release, "lines": lines
    }


def _closure_queryset():
    return models.PurchaseOrderClosure.objects.select_related(
        "order", "order__budget", "order__supplier", "order__created_by",
        "order__decided_by", "branch", "submitted_by", "decided_by"
    )


def closure_data(item, include_preview=True):
    result = {
        "id": item.pk, "organisation": item.organisation_id,
        "branch": item.branch_id, "branch_name": item.branch.name,
        "order": item.order_id, "order_number": item.order.number,
        "order_status": item.order.status,
        "supplier_name": item.order.supplier.name,
        "order_created_by": item.order.created_by.username,
        "original_approved_by": item.order.decided_by.username if item.order.decided_by_id else None,
        "budget": item.order.budget_id,
        "reason": item.reason, "evidence_reference": item.evidence_reference,
        "status": item.status, "submitted_by": item.submitted_by.username,
        "decided_by": item.decided_by.username if item.decided_by_id else None,
        "decided_at": item.decided_at.isoformat() if item.decided_at else None,
        "decision_note": item.decision_note,
        "created_at": item.created_at.isoformat(),
        "original_commitment": f"{item.original_commitment:.2f}",
        "retained_commitment": f"{item.retained_commitment:.2f}",
        "released_commitment": f"{item.released_commitment:.2f}",
        "preview": None,
    }
    if include_preview and item.status == "pending" and item.order.status == "approved":
        try:
            valuation = closure_valuation(item.order)
            result["preview"] = {
                "original_value": f"{valuation['original_value']:.2f}",
                "retained_value": f"{valuation['retained_value']:.2f}",
                "unused_value": f"{valuation['unused_value']:.2f}",
                "proposed_release": f"{valuation['release']:.2f}",
                "lines": valuation["lines"]
            }
        except ValidationError:
            # A newer pending receipt or invoice may need an authorized
            # decision before closure can be approved; never fake a preview.
            result["preview"] = None
    return result


@api_view(["GET", "POST"])
def purchase_order_closures(request):
    if request.method == "GET":
        qs = scoped_rows(request, models.PurchaseOrderClosure, request.query_params, BUYERS)
        records = list(_closure_queryset().filter(pk__in=qs.values("pk"))[:200])
        return Response([closure_data(item) for item in records])

    po_id = integer(request.data.get("order"), "order")
    reason = text_field(request.data.get("reason"), "reason", 12, 500)
    evidence = text_field(request.data.get("evidence_reference"), "evidence_reference", 5, 120)
    with transaction.atomic():
        po = models.PurchaseOrder.objects.select_for_update().filter(pk=po_id).first()
        if not po:
            raise ValidationError({"order": "Purchase order not found."})
        permitted(request, po.organisation_id, po.branch_id, BUYERS)
        valuation = closure_valuation(po)
        if models.PurchaseOrderClosure.objects.filter(order=po, status="pending").exists():
            raise ValidationError({"closure": "A closure request is already awaiting head-office review."})
        close = models.PurchaseOrderClosure(
            order=po, organisation=po.organisation, branch=po.branch,
            reason=reason, evidence_reference=evidence, submitted_by=request.user
        )
        validate(close)
        close.save()
        audit(po.organisation_id, request.user, "request", "PurchaseOrderClosure", close.pk, {
            "order_id": po.pk, "branch_id": po.branch_id,
            "budget_id": po.budget_id, "reason": reason,
            "evidence_reference": evidence,
            "proposed_release": f"{valuation['release']:.2f}",
            "verified_retained": f"{valuation['retained_value']:.2f}"
        })
    return Response(closure_data(_closure_queryset().get(pk=close.pk)), status=201)


@api_view(["POST"])
def purchase_order_closure_decision(request, pk):
    action = request.data.get("decision")
    if action not in ("approve", "reject"):
        raise ValidationError({"decision": "Choose approve or reject."})
    reason = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if action == "reject" and len(reason) < 8:
        raise ValidationError({"reason": "Provide a reason of at least eight characters for rejection."})
    info = models.PurchaseOrderClosure.objects.filter(pk=pk).values(
        "organisation_id", "order_id", "status"
    ).first()
    if not info:
        raise ValidationError({"closure": "Purchase order closure request not found."})
    hq(request, info["organisation_id"])

    with transaction.atomic():
        # PO -> budget row, consistent with approval's locking sequence. All
        # receipt/invoice decisions lock PO, serializing closure with acceptance.
        po = models.PurchaseOrder.objects.select_for_update().get(pk=info["order_id"])
        item = models.PurchaseOrderClosure.objects.select_for_update().get(pk=pk)
        if item.status == "approved" and action == "approve":
            if po.status != "closed" or po.budget_released != item.released_commitment:
                raise ValidationError({"closure": "Posted closure is inconsistent with its original order. Finance reconciliation required."})
            return Response(closure_data(_closure_queryset().get(pk=pk), include_preview=False))
        if item.status != "pending":
            raise ValidationError({"closure": "Only pending closure requests can be decided."})

        if action == "approve":
            if (
                item.submitted_by_id == request.user.pk
                or po.created_by_id == request.user.pk
                or po.decided_by_id == request.user.pk
            ):
                raise PermissionDenied(
                    "Closure must be approved by an independent HQ officer, not its requester, PO author or original PO approver."
                )
            valuation = closure_valuation(po)
            if po.budget_id:
                budget = models.BranchBudget.objects.select_for_update().get(pk=po.budget_id)
                if budget.organisation_id != po.organisation_id or budget.branch_id != po.branch_id:
                    raise ValidationError({"budget": "Purchase order budget source is inconsistent."})
                # Historical month budgets can be closed without moving
                # released funds across periods. No requirement that the budget
                # remain active or the same month as today.
            po.status = "closed"
            po.budget_released = valuation["release"]
            po.closed_by = request.user
            po.closed_at = timezone.now()
            validate(po)
            po.save(update_fields=["status", "budget_released", "closed_by", "closed_at"])
            item.original_commitment = po.budget_committed
            item.retained_commitment = (
                valuation["retained_value"] if po.budget_id else ZERO
            )
            item.released_commitment = valuation["release"]
            item.status = "approved"
            changes = {
                "order_id": po.pk, "branch_id": po.branch_id,
                "budget_id": po.budget_id,
                "original_authorization": f"{po.budget_committed:.2f}",
                "retained_authorization": f"{item.retained_commitment:.2f}",
                "released_authorization": f"{item.released_commitment:.2f}",
                "evidence_reference": item.evidence_reference
            }
        else:
            item.status = "rejected"
            changes = {
                "order_id": po.pk, "branch_id": po.branch_id,
                "budget_id": po.budget_id,
                "reason": reason, "evidence_reference": item.evidence_reference
            }
        item.decided_by = request.user
        item.decided_at = timezone.now()
        item.decision_note = reason
        validate(item)
        item.save(update_fields=[
            "status", "original_commitment", "retained_commitment",
            "released_commitment", "decided_by", "decided_at", "decision_note"
        ])
        audit(po.organisation_id, request.user, action, "PurchaseOrderClosure", item.pk, changes)
    return Response(closure_data(_closure_queryset().get(pk=pk), include_preview=False))
