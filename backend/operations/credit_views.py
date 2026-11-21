"""Source-controlled supplier credit note workflow: matching, posting, payables ageing.

No bank refunds or supplier payments are initiated here. This credit is a billed-
quantity correction at the original PO unit price; physical stock/return evidence
is not modified.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .ledger_views import validate, audit, integer, day, text_field, FINANCE_ROLES
from .procurement_views import scoped_rows, permitted, hq, _line_input, positive, THOU

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
MAX_AMOUNT = Decimal("9999999999999.99")


def _credit_queryset():
    return models.SupplierCreditNote.objects.select_related(
        "invoice", "branch", "supplier", "submitted_by", "decided_by"
    ).prefetch_related("lines__invoice_line__order_line")


def credit_data(note):
    lines = list(note.lines.all())
    items = []
    for line in lines:
        original = line.invoice_line
        price = original.order_line.unit_price
        estimated = (line.quantity * price).quantize(CENT, rounding=ROUND_HALF_UP)
        items.append({
            "id": line.pk, "invoice_line": original.pk,
            "description": original.order_line.description,
            "unit": original.order_line.unit, "quantity": f"{line.quantity:.3f}",
            "unit_price": f"{price:.2f}",
            "credited_amount": f"{line.posted_amount:.2f}" if note.status == "approved" else None,
            "estimated_amount": f"{estimated:.2f}",
        })
    total = sum((item.posted_amount for item in lines), ZERO) if note.status == "approved" else None
    return {
        "id": note.pk, "organisation": note.organisation_id,
        "branch": note.branch_id, "branch_name": note.branch.name,
        "supplier": note.supplier_id, "supplier_name": note.supplier.name,
        "invoice": note.invoice_id,
        "supplier_invoice_number": note.invoice.supplier_invoice_number,
        "supplier_credit_number": note.supplier_credit_number,
        "issued_on": note.issued_on.isoformat(), "reason": note.reason,
        "status": note.status, "submitted_by": note.submitted_by.username,
        "decided_by": note.decided_by.username if note.decided_by_id else None,
        "decision_note": note.decision_note,
        "journal": note.journal_id,
        "total": f"{total:.2f}" if total is not None else None,
        "estimated_total": f"{sum((Decimal(x['estimated_amount']) for x in items),ZERO):.2f}",
        "lines": items,
    }


def remaining_credits(invoice_line):
    approved = models.SupplierCreditLine.objects.filter(
        invoice_line=invoice_line, note__status="approved"
    ).aggregate(quantity=Sum("quantity"), amount=Sum("posted_amount"))
    return (
        (invoice_line.quantity - (approved["quantity"] or Decimal("0"))).quantize(THOU),
        (invoice_line.total - (approved["amount"] or ZERO)).quantize(CENT)
    )


@api_view(["GET", "POST"])
def credit_notes(request):
    if request.method == "GET":
        visible = scoped_rows(request, models.SupplierCreditNote, request.query_params, FINANCE_ROLES)
        return Response([
            credit_data(item)
            for item in _credit_queryset().filter(pk__in=visible.values("pk"))[:200]
        ])
    invoice_id = integer(request.data.get("invoice"), "invoice")
    raw = _line_input(request.data.get("lines"), "lines")
    issued = day(request.data.get("issued_on"), "issued_on")
    if issued > timezone.localdate():
        raise ValidationError({"issued_on": "Supplier credit note cannot be future dated."})
    with transaction.atomic():
        invoice_meta = models.SupplierInvoice.objects.filter(pk=invoice_id).values("order_id").first()
        if not invoice_meta:
            raise ValidationError({"invoice": "Original supplier invoice not found."})
        # Lock the PO before the invoice, matching ordinary AP approval.
        po = models.PurchaseOrder.objects.select_for_update().get(pk=invoice_meta["order_id"])
        invoice = models.SupplierInvoice.objects.select_for_update().get(pk=invoice_id)
        permitted(request, invoice.organisation_id, invoice.branch_id, FINANCE_ROLES)
        if invoice.status != "approved" or not invoice.journal_id:
            raise ValidationError({"invoice": "Only independently approved, accrued invoices can be credited."})
        if issued < invoice.invoice_date:
            raise ValidationError({"issued_on": "Supplier credit note cannot predate the invoice."})
        invoice_lines = {
            line.pk: line
            for line in invoice.lines.select_related("order_line").all()
        }
        note = models.SupplierCreditNote(
            organisation=invoice.organisation, branch=invoice.branch, supplier=invoice.supplier,
            invoice=invoice,
            supplier_credit_number=text_field(request.data.get("supplier_credit_number"), "supplier_credit_number", 3, 90),
            issued_on=issued, reason=text_field(request.data.get("reason"), "reason", 8, 500),
            submitted_by=request.user,
        )
        validate(note)
        note.save()
        seen = set()
        for row in raw:
            line_id = integer(row.get("invoice_line"), "invoice_line")
            if line_id not in invoice_lines or line_id in seen:
                raise ValidationError({"lines": "Each credit line must identify a different line on the original supplier invoice."})
            seen.add(line_id)
            quantity = positive(row.get("quantity"), "quantity", THOU, Decimal("999999999.999"))
            original = invoice_lines[line_id]
            available, amount_available = remaining_credits(original)
            if quantity > available:
                raise ValidationError({"quantity": f"Cannot credit more than the remaining invoiced quantity on line {original.pk}."})
            # Even at full credit, there must be a real cent of value to reverse.
            estimate = amount_available if quantity == available else (
                quantity * original.order_line.unit_price
            ).quantize(CENT, rounding=ROUND_HALF_UP)
            if estimate <= ZERO or estimate > amount_available:
                raise ValidationError({"quantity": "Credited quantity must represent a positive, remaining monetary value."})
            line = models.SupplierCreditLine(note=note, invoice_line=original, quantity=quantity)
            validate(line)
            line.save()
        audit(invoice.organisation_id, request.user, "request", "SupplierCreditNote", note.pk, {
            "supplier_credit_number": note.supplier_credit_number,
            "original_invoice_id": invoice.pk, "branch_id": invoice.branch_id,
            "lines": len(seen), "reason": note.reason
        })
    return Response(credit_data(_credit_queryset().get(pk=note.pk)), status=201)


@api_view(["POST"])
def credit_decision(request, pk):
    decision = request.data.get("decision")
    if decision not in ("approve", "reject"):
        raise ValidationError({"decision": "Choose approve or reject."})
    reason = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if decision == "reject" and len(reason) < 8:
        raise ValidationError({"reason": "Explain the reason for rejecting this supplier credit."})
    info = models.SupplierCreditNote.objects.filter(pk=pk).values(
        "organisation_id", "invoice_id", "invoice__order_id", "status", "journal_id"
    ).first()
    if not info:
        raise ValidationError({"credit": "Supplier credit note not found."})
    hq(request, info["organisation_id"])
    # Approved retry is idempotent even after accounting month end, provided
    # it never silently changes the linked journal.
    if decision == "approve" and info["status"] == "approved":
        if not info["journal_id"]:
            raise ValidationError({"credit": "Previously approved note is missing a journal link."})
        return Response(credit_data(_credit_queryset().get(pk=pk)))
    posting_date = day(request.data.get("posting_date"), "posting_date") if decision == "approve" else None
    if posting_date and posting_date > timezone.localdate():
        raise ValidationError({"posting_date": "Credit cannot be posted in the future."})
    with transaction.atomic():
        # Accounting month -> PO -> credit, identical outer ordering to AP
        # approvals. This prevents races with month close and reinvoicing.
        period = None
        if decision == "approve":
            period = models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=info["organisation_id"], month=posting_date.replace(day=1)
            ).first()
            if not period or period.locked_at:
                raise ValidationError({"period": "Choose an open accounting month for the credit correction."})
        po = models.PurchaseOrder.objects.select_for_update().get(pk=info["invoice__order_id"])
        credit = models.SupplierCreditNote.objects.select_for_update().get(pk=pk)
        if credit.status == "approved" and decision == "approve":
            if not credit.journal_id:
                raise ValidationError({"credit": "Approved note has no ledger journal."})
            return Response(credit_data(_credit_queryset().get(pk=pk)))
        if credit.status != "pending":
            raise ValidationError({"credit": "Only pending supplier credit notes may be decided."})
        if decision == "approve" and credit.submitted_by_id == request.user.pk:
            raise PermissionDenied("The credit-note creator cannot approve their own correction.")
        if decision == "approve":
            invoice = credit.invoice
            if invoice.status != "approved" or not invoice.journal_id:
                raise ValidationError({"invoice": "Original invoice is not a posted accrued payable."})
            if posting_date < credit.issued_on or posting_date < invoice.journal.entry_date:
                raise ValidationError({"posting_date": "Correction posting cannot predate its supplier credit or original payable posting."})
            # Source AP journal must have exactly one credit liability line.
            ap_legs = list(models.JournalLine.objects.filter(
                journal=invoice.journal, credit__gt=0,
                account__organisation_id=credit.organisation_id,
                account__type="liability",
            ).select_related("account"))
            if len(ap_legs) != 1:
                raise ValidationError({"journal": "Original invoice needs one identifiable AP liability leg; manual review required."})
            payable = ap_legs[0].account
            if not payable.active or not payable.posting_allowed:
                raise ValidationError({"journal": "Original payable ledger account is disabled; finance review required."})
            line_items = list(credit.lines.select_related("invoice_line__order_line__debit_account").all())
            if not line_items:
                raise ValidationError({"lines": "Supplier credit note has no credit lines."})
            amounts = []
            total = ZERO
            for line in line_items:
                original = line.invoice_line
                available_qty, available_amount = remaining_credits(original)
                if available_qty < line.quantity:
                    raise ValidationError({"quantity": f"Credit exceeds uncredited quantity for invoice line {original.pk}."})
                value = available_amount if line.quantity == available_qty else (
                    line.quantity * original.order_line.unit_price
                ).quantize(CENT, rounding=ROUND_HALF_UP)
                if value <= ZERO or value > available_amount:
                    raise ValidationError({"amount": f"Credit line {original.pk} would over-credit the original accrued amount."})
                debit_account = original.order_line.debit_account
                if (
                    debit_account.organisation_id != credit.organisation_id
                    or not debit_account.active or not debit_account.posting_allowed
                    or debit_account.type not in ("asset", "expense")
                ):
                    raise ValidationError({"account": "Original debit ledger account is no longer eligible for a posting."})
                amounts.append((line, debit_account, value))
                total += value
            if total <= ZERO or total > MAX_AMOUNT:
                raise ValidationError({"amount": "Credit value is not eligible for ledger posting."})
            already_settled = models.SupplierPaymentAllocation.objects.filter(
                invoice=invoice, plan__status="settled",
                plan__reconciliations__status="confirmed"
            ).aggregate(total=Sum("amount"))["total"] or ZERO
            gross_original = sum((
                item.total for item in invoice.lines.select_related("order_line").all()
            ), ZERO)
            previously_credited = models.SupplierCreditLine.objects.filter(
                invoice_line__invoice=invoice, note__status="approved"
            ).aggregate(total=Sum("posted_amount"))["total"] or ZERO
            if already_settled > gross_original - previously_credited - total:
                raise ValidationError({"credit": "Credit would reduce AP below a recorded supplier bank settlement. A separate audited supplier refund or overpayment recovery workflow is required."})
            ref = f"SYS-AP-CN-{credit.pk}"
            if models.JournalEntry.objects.filter(
                organisation_id=credit.organisation_id, reference=ref
            ).exists():
                raise ValidationError({"journal": "Credit journal reference already exists; correction cannot safely post."})
            journal = models.JournalEntry(
                organisation=credit.organisation, branch=credit.branch, period=period,
                reference=ref, entry_date=posting_date,
                description=f"Supplier credit {credit.supplier_credit_number} against invoice {invoice.supplier_invoice_number}"[:1200],
                status="posted", created_by=credit.submitted_by, posted_by=request.user,
                posted_at=timezone.now()
            )
            validate(journal)
            journal.save()
            # Debit AP to reduce amount payable; credit the original asset/expense.
            debit = models.JournalLine(
                journal=journal, account=payable, line_number=1,
                memo=f"AP credit {credit.supplier_credit_number}"[:240],
                debit=total, credit=ZERO
            )
            validate(debit)
            debit.save()
            for index, (line, account, value) in enumerate(amounts, 2):
                gl = models.JournalLine(
                    journal=journal, account=account, line_number=index,
                    memo=f"Credit {credit.supplier_credit_number} / {invoice.supplier_invoice_number}"[:240],
                    debit=ZERO, credit=value
                )
                validate(gl)
                gl.save()
                line.posted_amount = value
                line.save(update_fields=["posted_amount"])
            credit.journal = journal
            credit.status = "approved"
            changes = {
                "original_invoice_id": invoice.pk, "journal_id": journal.pk,
                "branch_id": credit.branch_id, "supplier_id": credit.supplier_id,
                "credited_amount": f"{total:.2f}", "line_count": len(amounts)
            }
        else:
            credit.status = "rejected"
            changes = {"original_invoice_id": credit.invoice_id, "reason": reason}
        credit.decided_by = request.user
        credit.decided_at = timezone.now()
        credit.decision_note = reason
        credit.save(update_fields=["status", "journal", "decided_by", "decided_at", "decision_note"])
        audit(credit.organisation_id, request.user, decision, "SupplierCreditNote", credit.pk, changes)
        if decision == "approve":
            # Approved supplier-payment *instructions* are not cash settlements.
            # If a source credit reduces the liability below its scheduled
            # amount, withdraw conflicting instruction approvals atomically and
            # require finance to prepare an entirely new, accurate plan.
            gross = sum((
                line.total for line in credit.invoice.lines.select_related("order_line").all()
            ), ZERO)
            credited = models.SupplierCreditLine.objects.filter(
                invoice_line__invoice=credit.invoice, note__status="approved"
            ).aggregate(total=Sum("posted_amount"))["total"] or ZERO
            planned = models.SupplierPaymentAllocation.objects.filter(
                invoice=credit.invoice, plan__status="approved"
            ).aggregate(total=Sum("amount"))["total"] or ZERO
            remaining = gross - credited
            if remaining < ZERO:
                raise ValidationError({"ledger": "Credit correction exceeded original supplier payable."})
            settled = models.SupplierPaymentAllocation.objects.filter(
                invoice=credit.invoice, plan__status="settled",
                plan__reconciliations__status="confirmed"
            ).aggregate(total=Sum("amount"))["total"] or ZERO
            if settled > remaining:
                raise ValidationError({"credit": "A supplier credit cannot erase an independently reconciled bank payment. Record a supplier refund or overpayment correction separately."})
            if planned + settled > remaining:
                affected = list(models.SupplierPaymentPlan.objects.filter(
                    status="approved", allocations__invoice=credit.invoice
                ).distinct().values_list("pk", flat=True))
                models.SupplierPaymentPlan.objects.filter(
                    pk__in=affected
                ).update(status="requires_review")
                for plan_id in affected:
                    audit(credit.organisation_id, request.user, "invalidate", "SupplierPaymentPlan", plan_id, {
                        "supplier_credit_id": credit.pk,
                        "invoice_id": credit.invoice_id,
                        "remaining_payable": f"{remaining:.2f}",
                        "approved_plan_total_before_invalidation": f"{planned:.2f}",
                        "reason": "Source supplier credit changed AP liability; no external payment occurred"
                    })
    return Response(credit_data(_credit_queryset().get(pk=pk)))


@api_view(["GET"])
def payable_aging(request):
    """Unpaid supplier AP invoice balances, net of posted credit notes.

    Unpaid AP = original posted invoice less posted credits and independently
    manually reconciled, journal-posted payments. Approved payment instructions
    alone do not reduce accounts payable.
    """
    visible = scoped_rows(request, models.SupplierInvoice, request.query_params, FINANCE_ROLES)
    cutoff = day(request.query_params.get("as_of", timezone.localdate().isoformat()), "as_of")
    if cutoff > timezone.localdate():
        raise ValidationError({"as_of": "Choose an as-of date no later than today."})
    invoices = models.SupplierInvoice.objects.filter(
        pk__in=visible.values("pk"), status="approved",
        journal__entry_date__lte=cutoff
    ).select_related("supplier", "branch").prefetch_related(
        "lines__order_line", "credit_notes__lines", "credit_notes__journal"
    ).order_by("due_date", "id")
    rows = []
    summary = {"current": ZERO, "days_1_30": ZERO, "days_31_60": ZERO, "days_61_90": ZERO, "days_91_plus": ZERO}
    supplier_totals = {}
    for invoice in invoices:
        gross = sum((x.total for x in invoice.lines.all()), ZERO)
        credits = sum((
            line.posted_amount
            for note in invoice.credit_notes.all()
            if note.status == "approved" and note.journal and note.journal.entry_date <= cutoff
            for line in note.lines.all()
        ), ZERO)
        original_payments = models.SupplierPaymentAllocation.objects.filter(
            invoice=invoice, plan__status__in=("settled", "reversed"),
            plan__reconciliations__status="confirmed",
            plan__reconciliations__posting_date__lte=cutoff
        ).aggregate(total=Sum("amount"))["total"] or ZERO
        returned = models.SupplierPaymentAllocation.objects.filter(
            invoice=invoice,
            plan__reconciliations__status="confirmed",
            plan__reconciliations__bank_reversals__status="confirmed",
            plan__reconciliations__bank_reversals__posting_date__lte=cutoff
        ).aggregate(total=Sum("amount"))["total"] or ZERO
        paid = original_payments - returned
        if paid < ZERO:
            raise ValidationError({"ledger": "Detected bank credit reversal greater than original posted settlement."})
        net = gross - credits - paid
        if net < ZERO:
            raise ValidationError({"ledger": "Detected over-crediting or overpayment; AP reconciliation is required."})
        age = max((cutoff - invoice.due_date).days, 0)
        bucket = (
            "current" if age == 0 else "days_1_30" if age <= 30
            else "days_31_60" if age <= 60 else "days_61_90" if age <= 90
            else "days_91_plus"
        )
        summary[bucket] += net
        supplier_totals[invoice.supplier_id] = supplier_totals.get(invoice.supplier_id, ZERO) + net
        rows.append({
            "invoice": invoice.pk, "supplier": invoice.supplier_id,
            "supplier_name": invoice.supplier.name,
            "branch": invoice.branch_id, "branch_name": invoice.branch.name,
            "invoice_number": invoice.supplier_invoice_number,
            "invoice_date": invoice.invoice_date.isoformat(),
            "due_date": invoice.due_date.isoformat(), "days_overdue": age,
            "gross_amount": f"{gross:.2f}", "posted_credits": f"{credits:.2f}",
            "reconciled_payments": f"{paid:.2f}",
            "historical_bank_payments": f"{original_payments:.2f}",
            "bank_returns": f"{returned:.2f}",
            "unpaid_balance": f"{net:.2f}", "age_bucket": bucket,
        })
    return Response({
        "organisation": integer(request.query_params.get("organisation"), "organisation"),
        "as_of": cutoff.isoformat(),   "basis": "posted_AP_less_credits_and_manual_bank_payments_plus_confirmed_bank_returns",
        "currency": "GHS",  # code for integrations; UI uses ₵
        "invoices": rows,
        "totals": {**{key: f"{value:.2f}" for key, value in summary.items()},
                   "outstanding": f"{sum(summary.values(), ZERO):.2f}"},
        "supplier_count": sum(1 for value in supplier_totals.values() if value > ZERO),
    })
