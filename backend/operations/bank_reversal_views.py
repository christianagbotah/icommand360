"""Audit-preserving manual bank returns against previously settled supplier AP.

Requires a *new* bank statement credit with exact company, branch, account,
amount and original debit reference. Does not authenticate CSV with the bank.
No refund or transfer initiated here. Full, not partial, returns in this phase.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .ledger_views import audit, day, integer, text_field, validate
from .bank_views import require_statement_integrity
from .procurement_views import FINANCE, hq, permitted, scoped_rows

ZERO = Decimal("0.00")


def reversal_data(item):
    original = item.reconciliation
    return {
        "id": item.pk,
        "organisation": item.organisation_id,
        "branch": item.branch_id,
        "reconciliation": original.pk,
        "plan": original.plan_id,
        "plan_reference": original.plan.reference,
        "supplier_name": original.plan.supplier.name,
        "original_journal": original.journal_id,
        "original_bank_debit": original.entry.transaction_ref,
        "bank_return_credit": item.entry.transaction_ref,
        "bank_account": item.entry.bank_account_id,
        "bank_account_name": item.entry.bank_account.name,
        "bank_posted_on": item.entry.posted_on.isoformat(),
        "amount": f"{item.entry.amount:.2f}",
        "statement_label": item.entry.statement.source_label,
        "evidence_sha256": item.entry.statement.sha256,
        "evidence_imported_by": item.entry.statement.imported_by.username,
        "reason": item.reason,
        "status": item.status,
        "submitted_by": item.submitted_by.username,
        "submitted_at": item.submitted_at.isoformat(),
        "decided_by": item.decided_by.username if item.decided_by_id else None,
        "decided_at": item.decided_at.isoformat() if item.decided_at else None,
        "decision_note": item.decision_note,
        "journal": item.journal_id,
        "posting_date": item.posting_date.isoformat() if item.posting_date else None,
        "evidence_basis": "MANUAL_BANK_CREDIT_ATTESTATION_NOT_BANK_API",
    }


def _reversal_qs():
    return models.SupplierBankReversal.objects.select_related(
        "reconciliation", "reconciliation__plan", "reconciliation__plan__supplier",
        "reconciliation__entry", "entry", "entry__bank_account",
        "entry__statement", "entry__statement__imported_by", "submitted_by", "decided_by"
    ).defer("entry__statement__raw_csv")


def assert_return_evidence(reconciliation, entry):
    plan = reconciliation.plan
    original = reconciliation.entry
    amount = sum((allocation.amount for allocation in plan.allocations.all()), ZERO)
    require_statement_integrity(original.statement)
    require_statement_integrity(entry.statement)
    if reconciliation.status != "confirmed" or not reconciliation.journal_id or not reconciliation.posting_date:
        raise ValidationError({"reconciliation": "Only a source-linked posted supplier settlement can be returned."})
    if plan.status != "settled" or plan.channel != "bank_transfer":
        raise ValidationError({"plan": "Only an active settled bank-transfer plan may receive a bank return."})
    if original.organisation_id != plan.organisation_id or original.branch_id != plan.branch_id:
        raise ValidationError({"source": "Original outgoing bank transaction has inconsistent ownership."})
    if (
        entry.organisation_id != plan.organisation_id or
        entry.branch_id != plan.branch_id or
        entry.bank_account_id != original.bank_account_id
    ):
        raise ValidationError({"bank_entry": "Bank return must appear in the original company's same branch and bank ledger account."})
    if entry.direction != "credit" or original.direction != "debit":
        raise ValidationError({"direction": "Supplier payment reversal requires a new incoming bank credit matched to the original debit."})
    if entry.amount != original.amount or entry.amount != amount:
        raise ValidationError({"amount": "Only a full reversal matching the original posted supplier payment is supported."})
    if original.transaction_ref.upper() not in entry.description.upper():
        raise ValidationError({"description": "Incoming bank credit memo must cite the exact original outgoing transaction reference."})
    if entry.posted_on < original.posted_on or entry.posted_on < reconciliation.posting_date:
        raise ValidationError({"posted_on": "A bank return cannot predate the original bank settlement."})
    if (
        not entry.bank_account.active or not entry.bank_account.posting_allowed
        or entry.bank_account.type != "asset"
    ):
        raise ValidationError({"bank_account": "Original bank asset account must still permit posting."})
    return amount


@api_view(["GET", "POST"])
def bank_reversals(request):
    if request.method == "GET":
        visible = scoped_rows(request, models.SupplierBankReversal, request.query_params, FINANCE)
        return Response([
            reversal_data(record) for record in _reversal_qs().filter(pk__in=visible.values("pk"))[:200]
        ])
    reconciliation_id = integer(request.data.get("reconciliation"), "reconciliation")
    bank_entry_id = integer(request.data.get("bank_entry"), "bank_entry")
    reason = text_field(request.data.get("reason"), "reason", 12, 500)
    source = models.SupplierPaymentReconciliation.objects.filter(
        pk=reconciliation_id
    ).values("plan_id").first()
    if not source:
        raise ValidationError({"reconciliation": "Original supplier payment reconciliation not found."})
    source_orders = list(models.SupplierPaymentAllocation.objects.filter(
        plan_id=source["plan_id"]
    ).values("invoice__order_id"))
    if not source_orders:
        raise ValidationError({"allocations": "Original settled payment has no source invoice allocations."})
    with transaction.atomic():
        po_ids = sorted({r["invoice__order_id"] for r in source_orders})
        list(models.PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by("pk"))
        source_entry_ids = list(models.SupplierPaymentReconciliation.objects.filter(
            pk=reconciliation_id
        ).values_list("entry_id", flat=True))
        entries = {
            obj.pk: obj for obj in models.BankStatementEntry.objects.select_for_update().select_related(
                "statement", "bank_account"
            ).filter(pk__in=sorted(set(source_entry_ids + [bank_entry_id]))).order_by("pk")
        }
        reconciliation = models.SupplierPaymentReconciliation.objects.select_for_update().select_related(
            "plan", "journal"
        ).get(pk=reconciliation_id)
        plan = models.SupplierPaymentPlan.objects.select_for_update().get(pk=reconciliation.plan_id)
        permitted(request, plan.organisation_id, plan.branch_id, FINANCE)
        new_entry = entries.get(bank_entry_id)
        if not new_entry:
            raise ValidationError({"bank_entry": "Choose an existing imported bank credit transaction."})
        if (
            models.SupplierBankReversal.objects.filter(
                reconciliation=reconciliation, status__in=("pending", "confirmed")
            ).exists() or
            models.SupplierBankReversal.objects.filter(
                entry=new_entry, status__in=("pending", "confirmed")
            ).exists() or
            models.SupplierPaymentReconciliation.objects.filter(
                entry=new_entry, status__in=("pending", "confirmed")
            ).exists()
        ):
            raise ValidationError({"bank_entry": "This settlement or bank transaction already has an active/posted reconciliation."})
        amount = assert_return_evidence(reconciliation, new_entry)
        record = models.SupplierBankReversal(
            organisation=plan.organisation, branch=plan.branch,
            reconciliation=reconciliation, entry=new_entry,
            reason=reason, submitted_by=request.user
        )
        validate(record)
        record.save()
        audit(plan.organisation_id, request.user, "request", "SupplierBankReversal", record.pk, {
            "reconciliation_id": reconciliation.pk, "original_journal": reconciliation.journal_id,
            "bank_original_debit": reconciliation.entry.transaction_ref,
            "incoming_bank_credit": new_entry.transaction_ref,
            "evidence_sha256": new_entry.statement.sha256,
            "amount": f"{amount:.2f}",
            "reason": reason,
            "bank_authenticity": "not_bank_api_verified",
            "ledger_cash_posted": False,
        })
    return Response(reversal_data(_reversal_qs().get(pk=record.pk)), status=201)


@api_view(["POST"])
def bank_reversal_decision(request, pk):
    decision = str(request.data.get("decision") or "")
    if decision not in ("confirm", "reject"):
        raise ValidationError({"decision": "Choose confirm or reject."})
    reason = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if decision == "reject" and len(reason) < 8:
        raise ValidationError({"reason": "State why the bank-return evidence was rejected."})
    prior = models.SupplierBankReversal.objects.filter(pk=pk).values(
        "organisation_id", "reconciliation_id", "entry_id", "status"
    ).first()
    if not prior:
        raise ValidationError({"reversal": "Bank return review request not found."})
    hq(request, prior["organisation_id"])
    posting_date = day(request.data.get("posting_date"), "posting_date") if decision == "confirm" else None
    if posting_date and posting_date > timezone.localdate():
        raise ValidationError({"posting_date": "A returned bank credit cannot post in the future."})
    with transaction.atomic():
        # As with original settlement posting: period -> source PO(s) -> invoices
        # -> bank entry -> plan -> reconciliation -> reversal.
        period = None
        if decision == "confirm":
            period = models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=prior["organisation_id"], month=posting_date.replace(day=1)
            ).first()
            if not period or period.locked_at:
                raise ValidationError({"period": "Bank returns require an open accounting period."})
        source = models.SupplierPaymentReconciliation.objects.filter(
            pk=prior["reconciliation_id"]
        ).values("plan_id", "entry_id").first()
        if not source:
            raise ValidationError({"reconciliation": "Original settlement no longer exists."})
        allocations = list(models.SupplierPaymentAllocation.objects.filter(
            plan_id=source["plan_id"]
        ).values("invoice_id", "invoice__order_id"))
        po_ids = sorted({r["invoice__order_id"] for r in allocations})
        list(models.PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by("pk"))
        list(models.SupplierInvoice.objects.select_for_update().filter(
            pk__in=sorted({r["invoice_id"] for r in allocations})
        ).order_by("pk"))
        entry_ids = sorted({source["entry_id"], prior["entry_id"]})
        entries = {
            obj.pk: obj for obj in models.BankStatementEntry.objects.select_for_update().select_related(
                "statement", "bank_account"
            ).filter(pk__in=entry_ids).order_by("pk")
        }
        plan = models.SupplierPaymentPlan.objects.select_for_update().get(pk=source["plan_id"])
        reconciliation = models.SupplierPaymentReconciliation.objects.select_for_update().select_related(
            "plan", "journal", "entry", "entry__bank_account"
        ).get(pk=prior["reconciliation_id"])
        record = models.SupplierBankReversal.objects.select_for_update().get(pk=pk)
        if record.status == "confirmed" and decision == "confirm":
            if plan.status != "reversed" or not record.journal_id:
                raise ValidationError({"reversal": "Existing reversal ledger status needs investigation."})
            return Response(reversal_data(_reversal_qs().get(pk=pk)))
        if record.status != "pending":
            raise ValidationError({"reversal": "Only pending bank return requests may be reviewed."})
        if decision == "confirm":
            new_entry = entries[record.entry_id]
            amount = assert_return_evidence(reconciliation, new_entry)
            if record.organisation_id != plan.organisation_id or record.branch_id != plan.branch_id:
                raise ValidationError({"reversal": "Reversal ownership has changed."})
            if request.user.pk in (
                record.submitted_by_id, new_entry.statement.imported_by_id,
                reconciliation.decided_by_id,
            ):
                raise PermissionDenied("Bank return approver must not have imported credit evidence, submitted the reversal, or posted the original supplier settlement.")
            if posting_date < new_entry.posted_on or posting_date < reconciliation.posting_date:
                raise ValidationError({"posting_date": "Correction cannot predate the original posting or the incoming bank credit."})
            original = models.JournalEntry.objects.select_for_update().filter(
                pk=reconciliation.journal_id
            ).first()
            if (
                not original or original.status != "posted"
                or original.organisation_id != plan.organisation_id
                or original.branch_id != plan.branch_id
                or original.entry_date != reconciliation.posting_date
            ):
                raise ValidationError({"journal": "Original source-linked payment journal is inconsistent."})
            lines = list(original.lines.select_related("account").order_by("line_number"))
            debits = sum((x.debit for x in lines), ZERO)
            credits = sum((x.credit for x in lines), ZERO)
            if (
                len(lines) < 2 or debits != credits or debits != amount
                or sum(1 for x in lines if x.account_id == new_entry.bank_account_id and x.credit == amount) != 1
            ):
                raise ValidationError({"journal": "Original bank debit/AP journal cannot be reconciled against return evidence."})
            if any(
                not line.account.active or not line.account.posting_allowed
                or line.account.organisation_id != plan.organisation_id for line in lines
            ):
                raise ValidationError({"account": "An original bank or supplier payable account is no longer available for corrections."})
            if models.SupplierBankReversal.objects.filter(
                reconciliation=reconciliation, status="confirmed"
            ).exclude(pk=record.pk).exists():
                raise ValidationError({"reversal": "Original supplier payment was already reversed."})
            reference = f"SYS-BANK-RET-{record.pk}"
            if models.JournalEntry.objects.filter(
                organisation_id=plan.organisation_id, reference=reference
            ).exists():
                raise ValidationError({"journal": "Bank return journal reference already exists; investigate."})
            correcting = models.JournalEntry(
                organisation=plan.organisation, branch=plan.branch,
                period=period, entry_date=posting_date, reference=reference,
                description=f"Source-linked incoming bank return {new_entry.transaction_ref} reverses original {reconciliation.entry.transaction_ref}: {record.reason}"[:1200],
                status="posted", reversal_of=original,
                created_by=record.submitted_by, posted_by=request.user, posted_at=timezone.now()
            )
            validate(correcting)
            correcting.save()
            for number, line in enumerate(lines, 1):
                opposite = models.JournalLine(
                    journal=correcting, account=line.account, line_number=number,
                    memo=f"Bank return {new_entry.transaction_ref} / {line.memo}"[:240],
                    debit=line.credit, credit=line.debit,
                )
                validate(opposite)
                opposite.save()
            original.status = "reversed"
            original.save(update_fields=["status"])
            plan.status = "reversed"
            plan.save(update_fields=["status"])
            record.journal = correcting
            record.posting_date = posting_date
            record.status = "confirmed"
            event = {
                "source_reconciliation": reconciliation.pk,
                "original_journal": original.pk,
                "correcting_journal": correcting.pk,
                "original_debit_ref": reconciliation.entry.transaction_ref,
                "returned_credit_ref": new_entry.transaction_ref,
                "statement_sha256": new_entry.statement.sha256,
                "amount": f"{amount:.2f}", "reason": record.reason,
                "bank_authenticity": "manual_csv_attestation_not_bank_api",
            }
        else:
            record.status = "rejected"
            event = {
                "source_reconciliation": reconciliation.pk,
                "bank_return_entry": record.entry_id, "reason": reason
            }
        record.decided_at = timezone.now()
        record.decided_by = request.user
        record.decision_note = reason
        validate(record)
        record.save(update_fields=[
            "status", "journal", "posting_date", "decided_by", "decided_at", "decision_note"
        ])
        audit(record.organisation_id, request.user, decision, "SupplierBankReversal", record.pk, event)
    return Response(reversal_data(_reversal_qs().get(pk=pk)))
