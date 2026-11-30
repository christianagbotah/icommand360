"""Independently attested bank charges linked to settled supplier payments.

A new original-bank-statement *debit* for a charge is recorded in a separate
expense account. Unlike a returned supplier payment, it NEVER modifies AP
or original paid allocation amounts. No API or bank connection authenticates
this manually uploaded financial evidence or initiates bank transfers.
"""
import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .bank_views import require_statement_entry
from .ledger_views import audit, day, integer, text_field, validate
from .procurement_views import FINANCE, hq, permitted, scoped_rows

ZERO = Decimal("0.00")
CHARGE_WORD = re.compile(r"\b(FEE|FEES|CHARGE|CHARGES|COMMISSION|LEVY)\b", re.IGNORECASE)


def bank_fee_data(record):
    original = record.reconciliation
    return {
        "id": record.pk,
        "organisation": record.organisation_id,
        "branch": record.branch_id,
        "reconciliation": original.pk,
        "plan": original.plan_id,
        "plan_reference": original.plan.reference,
        "supplier_name": original.plan.supplier.name,
        "original_journal": original.journal_id,
        "original_bank_debit": original.entry.transaction_ref,
        "bank_fee_entry": record.entry_id,
        "bank_fee_reference": record.entry.transaction_ref,
        "bank_account": record.entry.bank_account_id,
        "bank_account_name": record.entry.bank_account.name,
        "evidence_sha256": record.entry.statement.sha256,
        "evidence_imported_by": record.entry.statement.imported_by.username,
        "bank_posted_on": record.entry.posted_on.isoformat(),
        "amount": f"{record.entry.amount:.2f}",
        "expense_account": record.expense_account_id,
        "expense_account_name": record.expense_account.name,
        "reason": record.reason,
        "status": record.status,
        "submitted_by": record.submitted_by.username,
        "submitted_at": record.submitted_at.isoformat(),
        "decided_by": record.decided_by.username if record.decided_by_id else None,
        "decided_at": record.decided_at.isoformat() if record.decided_at else None,
        "decision_note": record.decision_note,
        "posting_date": record.posting_date.isoformat() if record.posting_date else None,
        "journal": record.journal_id,
        "evidence_basis": "ENCRYPTED_MANUAL_BANK_DEBIT_NOT_BANK_API_AUTHENTICATED",
        "supplier_ap_affected": False,
    }


def _fee_queryset():
    return models.SupplierBankFee.objects.select_related(
        "reconciliation", "reconciliation__plan", "reconciliation__plan__supplier",
        "reconciliation__entry", "entry", "entry__bank_account",
        "entry__statement", "entry__statement__imported_by",
        "expense_account", "submitted_by", "decided_by"
    ).defer("entry__statement__raw_csv")


def _validate_bank_charge(reconciliation, entry, account):
    plan = reconciliation.plan
    original = reconciliation.entry
    if reconciliation.status != "confirmed" or not reconciliation.journal_id or not reconciliation.posting_date:
        raise ValidationError({"reconciliation": "Only an independently posted supplier bank payment may be charged."})
    if plan.status not in ("settled", "partially_returned", "reversed") or plan.channel != "bank_transfer":
        raise ValidationError({"plan": "The source supplier transfer must be reconciled and posted."})
    if not reconciliation.journal or reconciliation.journal.status not in ("posted", "reversed"):
        raise ValidationError({"journal": "The original supplier settlement journal is inconsistent."})
    if (
        reconciliation.journal.organisation_id != plan.organisation_id or
        reconciliation.journal.branch_id != plan.branch_id or
        reconciliation.journal.entry_date != reconciliation.posting_date or
        models.JournalLine.objects.filter(
            journal_id=reconciliation.journal_id,
            account_id=original.bank_account_id,
            credit=original.amount, debit=ZERO
        ).count() != 1
    ):
        raise ValidationError({"journal": "Original supplier settlement must have one reconciled outgoing bank credit GL leg."})
    if original.organisation_id != plan.organisation_id or original.branch_id != plan.branch_id:
        raise ValidationError({"source": "Original bank settlement has inconsistent company ownership."})
    if (
        entry.organisation_id != plan.organisation_id or
        entry.branch_id != plan.branch_id or
        entry.bank_account_id != original.bank_account_id
    ):
        raise ValidationError({"bank_entry": "Bank fee must be a debit from the same company, branch and bank account as the original payment."})
    if entry.direction != "debit" or original.direction != "debit" or entry.pk == original.pk:
        raise ValidationError({"direction": "Charge must be a separate actual outgoing bank debit."})
    if entry.amount <= ZERO or entry.amount > original.amount:
        raise ValidationError({"amount": "Bank charge must be positive and no greater than the original supplier payout; large disputed charges need separate handling."})
    exact_reference = re.search(
        r"(?<![A-Za-z0-9._/-])" + re.escape(original.transaction_ref) + r"(?![A-Za-z0-9._/-])",
        entry.description, re.IGNORECASE
    )
    if not exact_reference or not CHARGE_WORD.search(entry.description):
        raise ValidationError({"description": "Bank charge debit memo must explicitly identify the original bank transaction and say fee, charge, commission or levy."})
    if entry.posted_on < original.posted_on or entry.posted_on < reconciliation.posting_date:
        raise ValidationError({"posted_on": "Bank charge must occur no earlier than the source settlement."})
    if (
        not entry.bank_account.active or not entry.bank_account.posting_allowed
        or entry.bank_account.type != "asset"
        or not account or account.organisation_id != plan.organisation_id
        or account.type != "expense" or not account.active or not account.posting_allowed
    ):
        raise ValidationError({"expense_account": "Select an active, posting-enabled bank charge expense account in this company."})
    if models.SupplierPaymentReconciliation.objects.filter(
        entry=entry, status__in=("pending", "confirmed")
    ).exists() or models.SupplierBankReversal.objects.filter(
        entry=entry, status__in=("pending", "confirmed")
    ).exists():
        raise ValidationError({"bank_entry": "Bank transaction is already claimed by a supplier payout or bank return."})
    # Full AES-GCM tag authentication + plaintext SHA-256 + every bank CSV row.
    require_statement_entry(original)
    require_statement_entry(entry)
    return entry.amount


@api_view(["GET", "POST"])
def supplier_bank_fees(request):
    if request.method == "GET":
        qs = scoped_rows(request, models.SupplierBankFee, request.query_params, FINANCE)
        return Response([
            bank_fee_data(record) for record in _fee_queryset().filter(
                pk__in=qs.values("pk")
            )[:200]
        ])
    settlement_id = integer(request.data.get("reconciliation"), "reconciliation")
    entry_id = integer(request.data.get("bank_entry"), "bank_entry")
    account_id = integer(request.data.get("expense_account"), "expense_account")
    reason = text_field(request.data.get("reason"), "reason", 12, 500)
    with transaction.atomic():
        # No AP changes: lock source bank entries -> original bank settlement -> fee.
        source = models.SupplierPaymentReconciliation.objects.filter(
            pk=settlement_id
        ).values("entry_id").first()
        if not source:
            raise ValidationError({"reconciliation": "Original source-linked supplier bank payment not found."})
        bank_ids = sorted({source["entry_id"], entry_id})
        locked = {
            row.pk: row for row in models.BankStatementEntry.objects.select_for_update().select_related(
                "statement", "bank_account"
            ).filter(pk__in=bank_ids).order_by("pk")
        }
        record = models.SupplierPaymentReconciliation.objects.select_for_update(of=("self",)).select_related(
            "plan", "entry", "journal"
        ).get(pk=settlement_id)
        permitted(request, record.organisation_id, record.branch_id, FINANCE)
        bank = locked.get(entry_id)
        if not bank:
            raise ValidationError({"bank_entry": "Choose an imported, unclaimed bank fee debit."})
        expense = models.LedgerAccount.objects.filter(pk=account_id).first()
        _validate_bank_charge(record, bank, expense)
        if models.SupplierBankFee.objects.filter(
            entry=bank, status__in=("pending", "confirmed")
        ).exists():
            raise ValidationError({"bank_entry": "This bank debit is already awaiting or recorded as a charge."})
        fee = models.SupplierBankFee(
            organisation_id=record.organisation_id, branch_id=record.branch_id,
            reconciliation=record, entry=bank, expense_account=expense,
            reason=reason, submitted_by=request.user
        )
        validate(fee)
        fee.save()
        audit(record.organisation_id, request.user, "request", "SupplierBankFee", fee.pk, {
            "original_payment_id": record.pk, "original_journal_id": record.journal_id,
            "original_bank_reference": record.entry.transaction_ref,
            "bank_fee_transaction_ref": bank.transaction_ref,
            "evidence_sha256": bank.statement.sha256,
            "amount": f"{bank.amount:.2f}", "expense_account": expense.pk,
            "reason": reason, "posted": False, "bank_api_authenticated": False,
            "ap_changed": False
        })
    return Response(bank_fee_data(_fee_queryset().get(pk=fee.pk)), status=201)


@api_view(["POST"])
def supplier_bank_fee_decision(request, pk):
    action = request.data.get("decision")
    if action not in ("confirm", "reject"):
        raise ValidationError({"decision": "Choose confirm or reject."})
    note = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if action == "reject" and len(note) < 8:
        raise ValidationError({"reason": "Explain why the charge evidence is rejected."})
    info = models.SupplierBankFee.objects.filter(pk=pk).values(
        "organisation_id", "entry_id", "reconciliation_id", "expense_account_id",
        "status", "journal_id", "posting_date"
    ).first()
    if not info:
        raise ValidationError({"fee": "Bank charge request not found."})
    hq(request, info["organisation_id"])
    # A confirmed bank charge is immutable: a safe GET-like confirm retry
    # must not require reopening a formerly posted accounting month.
    if action == "confirm" and info["status"] == "confirmed":
        posted = models.JournalEntry.objects.filter(pk=info["journal_id"]).first()
        if not posted or posted.status != "posted" or not info["posting_date"]:
            raise ValidationError({"journal": "Previously posted source-linked bank fee is inconsistent."})
        return Response(bank_fee_data(_fee_queryset().get(pk=pk)))
    posting_date = day(request.data.get("posting_date"), "posting_date") if action == "confirm" else None
    if posting_date and posting_date > timezone.localdate():
        raise ValidationError({"posting_date": "Bank fee cannot post in a future accounting period."})
    with transaction.atomic():
        period = None
        if action == "confirm":
            period = models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=info["organisation_id"], month=posting_date.replace(day=1)
            ).first()
            if not period or period.locked_at:
                raise ValidationError({"period": "Bank charges require an open accounting period."})
        original = models.SupplierPaymentReconciliation.objects.filter(
            pk=info["reconciliation_id"]
        ).values("entry_id").first()
        if not original:
            raise ValidationError({"reconciliation": "Original settlement is no longer available."})
        bank_ids = sorted({original["entry_id"], info["entry_id"]})
        locked = {
            row.pk: row for row in models.BankStatementEntry.objects.select_for_update().select_related(
                "statement", "bank_account"
            ).filter(pk__in=bank_ids).order_by("pk")
        }
        settlement = models.SupplierPaymentReconciliation.objects.select_for_update(of=("self",)).select_related(
            "plan", "entry", "journal"
        ).get(pk=info["reconciliation_id"])
        fee = models.SupplierBankFee.objects.select_for_update().get(pk=pk)
        if fee.status == "confirmed" and action == "confirm":
            posted = models.JournalEntry.objects.filter(pk=fee.journal_id).first()
            if not posted or posted.status != "posted" or not fee.posting_date:
                raise ValidationError({"journal": "Already confirmed fee lacks a valid posted journal."})
            return Response(bank_fee_data(_fee_queryset().get(pk=pk)))
        if fee.status != "pending":
            raise ValidationError({"fee": "Only pending bank fee evidence may be reviewed."})
        if action == "confirm":
            bank = locked.get(fee.entry_id)
            if not bank:
                raise ValidationError({"bank_entry": "Bank charge source evidence no longer exists."})
            expense = models.LedgerAccount.objects.select_for_update().get(pk=fee.expense_account_id)
            amount = _validate_bank_charge(settlement, bank, expense)
            if fee.organisation_id != settlement.organisation_id or fee.branch_id != settlement.branch_id:
                raise ValidationError({"fee": "Bank fee company or branch ownership is inconsistent."})
            if request.user.pk in (
                fee.submitted_by_id, bank.statement.imported_by_id, settlement.decided_by_id
            ):
                raise PermissionDenied("The bank-charge reviewer must not be the fee requester, evidence importer or original payment posting officer.")
            if posting_date < bank.posted_on or posting_date < settlement.posting_date:
                raise ValidationError({"posting_date": "Fee correction must not predate the actual bank debit or original supplier settlement."})
            original_journal = models.JournalEntry.objects.select_for_update().get(pk=settlement.journal_id)
            if (
                original_journal.organisation_id != settlement.organisation_id or
                original_journal.branch_id != settlement.branch_id or
                original_journal.status not in ("posted", "reversed")
            ):
                raise ValidationError({"journal": "Original independently posted bank settlement is inconsistent."})
            if models.SupplierBankFee.objects.filter(
                entry=bank, status="confirmed"
            ).exclude(pk=fee.pk).exists():
                raise ValidationError({"bank_entry": "This bank charge has already been posted."})
            reference = f"SYS-BANK-FEE-{fee.pk}"
            if models.JournalEntry.objects.filter(
                organisation_id=fee.organisation_id, reference=reference
            ).exists():
                raise ValidationError({"journal": "Bank charge posting reference already exists."})
            correcting = models.JournalEntry(
                organisation=settlement.organisation, branch=settlement.branch,
                period=period, entry_date=posting_date, reference=reference,
                description=(
                    f"Statement bank fee {bank.transaction_ref} for original "
                    f"{settlement.entry.transaction_ref}: {fee.reason}"
                )[:1200],
                status="posted", created_by=fee.submitted_by,
                posted_by=request.user, posted_at=timezone.now()
            )
            validate(correcting)
            correcting.save()
            dr = models.JournalLine(
                journal=correcting, account=expense, line_number=1,
                memo=f"Bank charge {bank.transaction_ref}"[:240],
                debit=amount, credit=ZERO
            )
            validate(dr)
            dr.save()
            cr = models.JournalLine(
                journal=correcting, account=bank.bank_account, line_number=2,
                memo=f"Bank charge debit {bank.transaction_ref}"[:240],
                debit=ZERO, credit=amount
            )
            validate(cr)
            cr.save()
            fee.journal = correcting
            fee.posting_date = posting_date
            fee.status = "confirmed"
            change = {
                "source_reconciliation": settlement.pk,
                "source_supplier_bank_journal": settlement.journal_id,
                "bank_charge_debit": bank.transaction_ref,
                "source_bank_debit": settlement.entry.transaction_ref,
                "statement_sha256": bank.statement.sha256,
                "amount": f"{amount:.2f}",
                "expense_account": expense.pk,
                "journal": correcting.pk,
                "bank_api_authenticated": False,
                "supplier_ap_changed": False,
            }
        else:
            fee.status = "rejected"
            change = {"source_reconciliation": fee.reconciliation_id, "reason": note}
        fee.decided_by = request.user
        fee.decided_at = timezone.now()
        fee.decision_note = note
        validate(fee)
        fee.save(update_fields=[
            "status", "journal", "posting_date", "decided_by", "decided_at", "decision_note"
        ])
        audit(fee.organisation_id, request.user, action, "SupplierBankFee", fee.pk, change)
    return Response(bank_fee_data(_fee_queryset().get(pk=pk)))
