"""Manual, source-locked bank refunds of separately recorded bank charges.

Refunds debit the original bank asset and credit the ORIGINAL bank-charge
expense account; they do not change supplier AP or original payment allocations.
Uploaded bank CSV is cryptographically checked, but not bank-authenticated.
"""
import re
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .bank_views import require_statement_entry
from .ledger_views import audit, day, integer, text_field, validate
from .procurement_views import FINANCE, hq, permitted, scoped_rows

ZERO = Decimal("0.00")
REFUND_WORD = re.compile(r"\b(REFUND|REFUNDED|REVERSAL|REIMBURSEMENT|REBATE|CORRECTION)\b", re.I)


def refund_data(record):
    fee = record.fee
    return {
        "id": record.pk, "organisation": record.organisation_id,
        "branch": record.branch_id, "fee": fee.pk,
        "fee_reference": fee.entry.transaction_ref,
        "fee_amount": f"{fee.entry.amount:.2f}",
        "original_fee_journal": fee.journal_id,
        "original_fee_approver": fee.decided_by.username if fee.decided_by_id else None,
        "original_fee_imported_by": fee.entry.statement.imported_by.username,
        "supplier_name": fee.reconciliation.plan.supplier.name,
        "bank_entry": record.entry_id,
        "refund_reference": record.entry.transaction_ref,
        "bank_posted_on": record.entry.posted_on.isoformat(),
        "bank_account": record.entry.bank_account_id,
        "bank_account_name": record.entry.bank_account.name,
        "amount": f"{record.entry.amount:.2f}",
        "expense_account": fee.expense_account_id,
        "expense_account_name": fee.expense_account.name,
        "evidence_sha256": record.entry.statement.sha256,
        "evidence_imported_by": record.entry.statement.imported_by.username,
        "reason": record.reason, "status": record.status,
        "submitted_by": record.submitted_by.username,
        "submitted_at": record.submitted_at.isoformat(),
        "decided_by": record.decided_by.username if record.decided_by_id else None,
        "decided_at": record.decided_at.isoformat() if record.decided_at else None,
        "decision_note": record.decision_note,
        "posting_date": record.posting_date.isoformat() if record.posting_date else None,
        "journal": record.journal_id,
        "supplier_ap_affected": False,
        "evidence_basis": "ENCRYPTED_MANUAL_BANK_CREDIT_NOT_BANK_API_AUTHENTICATED",
    }


def _qs():
    return models.SupplierBankFeeRefund.objects.select_related(
        "fee", "fee__entry", "fee__expense_account", "fee__reconciliation",
        "fee__reconciliation__plan", "fee__reconciliation__plan__supplier", "fee__decided_by",
        "fee__entry__statement__imported_by",
        "entry", "entry__bank_account", "entry__statement",
        "entry__statement__imported_by", "submitted_by", "decided_by"
    ).defer("entry__statement__raw_csv")


def refunded_total(fee_id):
    return models.SupplierBankFeeRefund.objects.filter(
        fee_id=fee_id, status="confirmed", journal__status="posted"
    ).aggregate(amount=Sum("entry__amount"))["amount"] or ZERO


def check_refund(fee, credit):
    """Reattest both original and incoming source records and original GL legs."""
    if fee.status != "confirmed" or not fee.journal_id or not fee.posting_date:
        raise ValidationError({"fee": "Only an independently posted bank fee can be refunded."})
    if fee.organisation_id != credit.organisation_id or fee.branch_id != credit.branch_id:
        raise ValidationError({"bank_entry": "The refund must belong to the original company and branch."})
    if credit.bank_account_id != fee.entry.bank_account_id or credit.direction != "credit":
        raise ValidationError({"bank_entry": "Use a separate incoming credit on the original fee's bank asset account."})
    if credit.pk == fee.entry_id or credit.amount <= ZERO:
        raise ValidationError({"bank_entry": "Refund requires a distinct positive incoming bank credit."})
    if credit.posted_on < fee.entry.posted_on or credit.posted_on < fee.posting_date:
        raise ValidationError({"posted_on": "Incoming refund may not predate the original bank fee posting."})
    match = re.search(
        r"(?<![A-Za-z0-9._/-])" + re.escape(fee.entry.transaction_ref)
        + r"(?![A-Za-z0-9._/-])", credit.description, re.I
    )
    if not match or not REFUND_WORD.search(credit.description):
        raise ValidationError({"description": "Incoming credit must explicitly cite the exact fee transaction reference and say refund, reversal, reimbursement, rebate or correction."})
    account = fee.expense_account
    bank = fee.entry.bank_account
    if (
        not account.active or not account.posting_allowed or account.type != "expense"
        or account.organisation_id != fee.organisation_id
        or not bank.active or not bank.posting_allowed or bank.type != "asset"
        or bank.organisation_id != fee.organisation_id
        or credit.bank_account_id != bank.pk
    ):
        raise ValidationError({"account": "Original expense and bank asset accounts must still be active and posting enabled."})
    journal = fee.journal
    if (
        not journal or journal.status != "posted" or
        journal.organisation_id != fee.organisation_id or journal.branch_id != fee.branch_id
        or journal.entry_date != fee.posting_date or
        journal.reference != f"SYS-BANK-FEE-{fee.pk}"
    ):
        raise ValidationError({"journal": "Original bank-charge expense posting is inconsistent."})
    lines = list(journal.lines.order_by("line_number"))
    if len(lines) != 2 or (
        lines[0].account_id, lines[0].debit, lines[0].credit,
        lines[1].account_id, lines[1].debit, lines[1].credit
    ) != (account.pk, fee.entry.amount, ZERO, bank.pk, ZERO, fee.entry.amount):
        raise ValidationError({"journal": "Original fee journal debit and credit do not match statement evidence."})
    if models.SupplierPaymentReconciliation.objects.filter(
        entry=credit, status__in=("pending", "confirmed")
    ).exists() or models.SupplierBankReversal.objects.filter(
        entry=credit, status__in=("pending", "confirmed")
    ).exists() or models.SupplierBankFee.objects.filter(
        entry=credit, status__in=("pending", "confirmed")
    ).exists():
        raise ValidationError({"bank_entry": "This bank transaction has already been claimed by another financial workflow."})
    require_statement_entry(fee.entry)
    require_statement_entry(credit)
    remaining = fee.entry.amount - refunded_total(fee.pk)
    if remaining < ZERO or credit.amount > remaining:
        raise ValidationError({"amount": f"Bank refund exceeds the unpaid original fee amount; only ₵{remaining:.2f} remains refundable."})
    return remaining


@api_view(["GET", "POST"])
def bank_fee_refunds(request):
    if request.method == "GET":
        allowed = scoped_rows(request, models.SupplierBankFeeRefund, request.query_params, FINANCE)
        return Response([refund_data(r) for r in _qs().filter(pk__in=allowed.values("pk"))[:200]])
    fee_id = integer(request.data.get("fee"), "fee")
    entry_id = integer(request.data.get("bank_entry"), "bank_entry")
    reason = text_field(request.data.get("reason"), "reason", 12, 500)
    with transaction.atomic():
        ids = models.SupplierBankFee.objects.filter(pk=fee_id).values("entry_id").first()
        if not ids:
            raise ValidationError({"fee": "Original posted bank charge not found."})
        entries = {
            r.pk: r for r in models.BankStatementEntry.objects.select_for_update().select_related(
                "statement", "bank_account"
            ).filter(pk__in=sorted({ids["entry_id"], entry_id})).order_by("pk")
        }
        fee = models.SupplierBankFee.objects.select_for_update(of=("self",)).select_related(
            "entry", "entry__bank_account", "expense_account", "journal"
        ).get(pk=fee_id)
        permitted(request, fee.organisation_id, fee.branch_id, FINANCE)
        credit = entries.get(entry_id)
        if not credit:
            raise ValidationError({"bank_entry": "Choose an imported incoming bank credit."})
        if models.SupplierBankFeeRefund.objects.filter(fee=fee, status="pending").exists():
            raise ValidationError({"fee": "An earlier refund request for this charge is awaiting review."})
        if models.SupplierBankFeeRefund.objects.filter(
            entry=credit, status__in=("pending", "confirmed")
        ).exists():
            raise ValidationError({"bank_entry": "This credit is already reserved or refunded."})
        check_refund(fee, credit)
        refund = models.SupplierBankFeeRefund(
            organisation_id=fee.organisation_id, branch_id=fee.branch_id,
            fee=fee, entry=credit, reason=reason, submitted_by=request.user
        )
        validate(refund)
        refund.save()
        audit(fee.organisation_id, request.user, "request", "SupplierBankFeeRefund", refund.pk, {
            "fee": fee.pk, "original_journal": fee.journal_id,
            "original_fee_debit": fee.entry.transaction_ref,
            "incoming_bank_credit": credit.transaction_ref,
            "sha256": credit.statement.sha256, "amount": f"{credit.amount:.2f}",
            "reason": reason, "supplier_ap_changed": False,
            "bank_api_authenticated": False,
        })
    return Response(refund_data(_qs().get(pk=refund.pk)), status=201)


@api_view(["POST"])
def bank_fee_refund_decision(request, pk):
    action = request.data.get("decision")
    if action not in ("confirm", "reject"):
        raise ValidationError({"decision": "Choose confirm or reject."})
    reason = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if action == "reject" and len(reason) < 8:
        raise ValidationError({"reason": "Explain why the bank fee refund was rejected."})
    info = models.SupplierBankFeeRefund.objects.filter(pk=pk).values(
        "organisation_id", "fee_id", "entry_id", "status", "journal_id", "posting_date"
    ).first()
    if not info:
        raise ValidationError({"refund": "Bank fee refund review not found."})
    hq(request, info["organisation_id"])
    if action == "confirm" and info["status"] == "confirmed":
        existing = models.JournalEntry.objects.filter(pk=info["journal_id"]).first()
        if not existing or existing.status != "posted" or not info["posting_date"]:
            raise ValidationError({"journal": "Previously confirmed refund journal is inconsistent."})
        return Response(refund_data(_qs().get(pk=pk)))
    posting_date = day(request.data.get("posting_date"), "posting_date") if action == "confirm" else None
    if posting_date and posting_date > timezone.localdate():
        raise ValidationError({"posting_date": "A bank charge refund cannot be posted in the future."})
    with transaction.atomic():
        period = None
        if action == "confirm":
            period = models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=info["organisation_id"], month=posting_date.replace(day=1)
            ).first()
            if not period or period.locked_at:
                raise ValidationError({"period": "Bank fee refunds require an open accounting period."})
        original = models.SupplierBankFee.objects.filter(pk=info["fee_id"]).values("entry_id").first()
        if not original:
            raise ValidationError({"fee": "Original charge not found."})
        entries = {
            r.pk: r for r in models.BankStatementEntry.objects.select_for_update().select_related(
                "statement", "bank_account"
            ).filter(pk__in=sorted({original["entry_id"], info["entry_id"]})).order_by("pk")
        }
        fee = models.SupplierBankFee.objects.select_for_update(of=("self",)).select_related(
            "entry", "entry__bank_account", "expense_account", "journal"
        ).get(pk=info["fee_id"])
        refund = models.SupplierBankFeeRefund.objects.select_for_update().get(pk=pk)
        if refund.status == "confirmed" and action == "confirm":
            posted = models.JournalEntry.objects.filter(pk=refund.journal_id).first()
            if not posted or posted.status != "posted":
                raise ValidationError({"journal": "Existing refund is missing a posted journal."})
            return Response(refund_data(_qs().get(pk=pk)))
        if refund.status != "pending":
            raise ValidationError({"refund": "Only pending bank fee refunds can be reviewed."})
        if action == "confirm":
            credit = entries.get(refund.entry_id)
            if not credit:
                raise ValidationError({"bank_entry": "Refund bank evidence no longer exists."})
            if refund.organisation_id != fee.organisation_id or refund.branch_id != fee.branch_id:
                raise ValidationError({"refund": "Refund company or branch ownership is inconsistent."})
            if request.user.pk in (
                refund.submitted_by_id, credit.statement.imported_by_id,
                fee.decided_by_id, fee.entry.statement.imported_by_id,
            ):
                raise PermissionDenied("Refund reviewer must be independent from the requester, either bank evidence importer and original charge approver.")
            if posting_date < credit.posted_on or posting_date < fee.posting_date:
                raise ValidationError({"posting_date": "Refund posting cannot predate the bank credit or original charge."})
            check_refund(fee, credit)
            if models.SupplierBankFeeRefund.objects.filter(
                entry=credit, status="confirmed"
            ).exclude(pk=refund.pk).exists():
                raise ValidationError({"bank_entry": "Incoming bank credit was already refunded."})
            reference = f"SYS-BANK-FEE-REFUND-{refund.pk}"
            if models.JournalEntry.objects.filter(
                organisation_id=fee.organisation_id, reference=reference
            ).exists():
                raise ValidationError({"journal": "Fee refund posting reference already exists."})
            journal = models.JournalEntry(
                organisation=fee.organisation, branch=fee.branch, period=period,
                entry_date=posting_date, reference=reference,
                description=f"Bank refund {credit.transaction_ref} of charge {fee.entry.transaction_ref}: {refund.reason}"[:1200],
                status="posted", created_by=refund.submitted_by,
                posted_by=request.user, posted_at=timezone.now()
            )
            validate(journal)
            journal.save()
            bank_leg = models.JournalLine(
                journal=journal, account=credit.bank_account, line_number=1,
                memo=f"Bank fee refund credit {credit.transaction_ref}"[:240],
                debit=credit.amount, credit=ZERO
            )
            validate(bank_leg)
            bank_leg.save()
            expense_leg = models.JournalLine(
                journal=journal, account=fee.expense_account, line_number=2,
                memo=f"Refund of expense for {fee.entry.transaction_ref}"[:240],
                debit=ZERO, credit=credit.amount
            )
            validate(expense_leg)
            expense_leg.save()
            refund.status = "confirmed"
            refund.journal = journal
            refund.posting_date = posting_date
            detail = {
                "source_fee": fee.pk, "source_fee_journal": fee.journal_id,
                "refund_journal": journal.pk, "bank_credit": credit.transaction_ref,
                "original_fee_debit": fee.entry.transaction_ref,
                "amount": f"{credit.amount:.2f}", "sha256": credit.statement.sha256,
                "cumulative_refunded": f"{refunded_total(fee.pk) + credit.amount:.2f}",
                "supplier_ap_changed": False, "bank_api_authenticated": False,
            }
        else:
            refund.status = "rejected"
            detail = {"source_fee": fee.pk, "bank_credit_id": refund.entry_id, "reason": reason}
        refund.decided_by = request.user
        refund.decided_at = timezone.now()
        refund.decision_note = reason
        validate(refund)
        refund.save(update_fields=[
            "status", "journal", "posting_date", "decided_by", "decided_at", "decision_note"
        ])
        audit(refund.organisation_id, request.user, action, "SupplierBankFeeRefund", refund.pk, detail)
    return Response(refund_data(_qs().get(pk=pk)))
