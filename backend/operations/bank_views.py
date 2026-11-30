"""Evidence-backed manual statement reconciliation for supplier AP payments.

CSV is supplied by an authorized finance officer, but is NOT authenticated
with a bank API. Independent HQ evidence review posts source-linked journal
Debits AP / Credits Bank, and only then reduces outstanding AP.
"""
import csv
import hashlib
import io
import re
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response

from . import models
from .ledger_views import audit, day, integer, text_field, validate
from .procurement_views import FINANCE, hq, permitted, positive, scoped_rows
from .bank_return_accounting import bank_payment_totals, returned_allocations
from .bank_evidence_crypto import (
    encrypt_evidence, verify_statement, EvidenceIntegrityError,
)

ZERO = Decimal("0.00")
def require_statement_integrity(statement):
    """Authenticate AES-GCM envelope and plaintext hash; NOT bank authentication."""
    try:
        return verify_statement(statement)
    except EvidenceIntegrityError as error:
        raise ValidationError({
            "statement": "Encrypted source evidence failed its integrity check; finance investigation required."
        }) from error


def require_statement_entry(entry):
    """Confirm every saved bank transaction still agrees with the encrypted source CSV.

    This catches mutated DB transaction amounts, dates, directions, notes,
    ownership, missing rows and extra rows even if the original encrypted
    source ciphertext itself has not changed.
    """
    original_bytes = require_statement_integrity(entry.statement)
    try:
        reader = csv.DictReader(io.StringIO(original_bytes.decode("utf-8-sig")))
        if reader.fieldnames != list(COLUMNS):
            raise ValueError("CSV header changed")
        source_rows = {}
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Malformed CSV source row")
            reference = str(row["transaction_ref"]).strip().upper()
            if reference in source_rows:
                raise ValueError("Duplicate source bank reference")
            source_rows[reference] = (
                day(row["posted_on"], "posted_on"),
                str(row["direction"]).strip().lower(),
                positive(row["amount"], "amount"),
                text_field(row["description"], "description", 5, 320),
            )
    except (ValueError, UnicodeDecodeError, csv.Error, ValidationError) as error:
        raise ValidationError({
            "statement": "Original bank CSV cannot be verified against imported transaction metadata."
        }) from error
    records = list(models.BankStatementEntry.objects.filter(
        statement_id=entry.statement_id
    ).values(
        "id", "organisation_id", "branch_id", "bank_account_id",
        "transaction_ref", "posted_on", "direction", "amount", "description",
    ))
    if (
        len(source_rows) != entry.statement.row_count
        or len(records) != len(source_rows)
        or not any(row["id"] == entry.pk for row in records)
        or any(
            row["organisation_id"] != entry.statement.organisation_id
            or row["branch_id"] != entry.statement.branch_id
            or row["bank_account_id"] != entry.statement.bank_account_id
            or source_rows.get(row["transaction_ref"]) != (
                row["posted_on"], row["direction"], row["amount"], row["description"]
            )
            for row in records
        )
    ):
        raise ValidationError({
            "statement": "Imported bank transaction rows differ from their immutable encrypted CSV evidence."
        })


COLUMNS = ("transaction_ref", "posted_on", "direction", "amount", "description")
REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{5,89}$")


def statement_data(item):
    return {
        "id": item.pk, "organisation": item.organisation_id,
        "branch": item.branch_id, "bank_account": item.bank_account_id,
        "bank_account_code": item.bank_account.code,
        "bank_account_name": item.bank_account.name,
        "source_label": item.source_label, "source_filename": item.source_filename,
        "sha256": item.sha256, "row_count": item.row_count,
        "imported_by": item.imported_by.username,
        "imported_at": item.imported_at.isoformat(),
        "source": "MANUAL_UPLOADED_CSV_NOT_BANK_API_VERIFIED",
    }


def entry_data(item):
    matches = [r for r in item.supplier_reconciliations.all() if r.status != "rejected"]
    return_matches = [r for r in item.supplier_bank_reversals.all() if r.status != "rejected"]
    fee_matches = [r for r in item.supplier_bank_fees.all() if r.status != "rejected"]
    fee_refunds = [r for r in item.supplier_bank_fee_refunds.all() if r.status != "rejected"]
    return {
        "id": item.pk, "organisation": item.organisation_id,
        "branch": item.branch_id, "statement": item.statement_id,
        "bank_account": item.bank_account_id,
        "transaction_ref": item.transaction_ref, "posted_on": item.posted_on.isoformat(),
        "direction": item.direction, "amount": f"{item.amount:.2f}",
        "description": item.description,
        "matched": bool(matches or return_matches or fee_matches or fee_refunds),
        "matched_plan": matches[0].plan_id if matches else (
            return_matches[0].reconciliation.plan_id if return_matches else (
                fee_matches[0].reconciliation.plan_id if fee_matches else (
                    fee_refunds[0].fee.reconciliation.plan_id if fee_refunds else None
                )
            )
        ),
        "matched_return": bool(return_matches),
        "matched_fee": bool(fee_matches),
        "matched_fee_refund": bool(fee_refunds),
        "source": "MANUAL_IMPORTED_STATEMENT",
    }


def reconciliation_data(item):
    allocations = list(item.plan.allocations.select_related("invoice").order_by("pk")) if item.status == "confirmed" else []
    returned = returned_allocations(item) if item.status == "confirmed" else {}
    return {
        "id": item.pk, "organisation": item.organisation_id,
        "branch": item.branch_id, "plan": item.plan_id,
        "plan_reference": item.plan.reference, "supplier_name": item.plan.supplier.name,
        "bank_entry": item.entry_id,
        "statement_reference": item.entry.statement.source_label,
        "bank_transaction_ref": item.entry.transaction_ref,
        "bank_account": item.entry.bank_account_id,
        "bank_account_name": item.entry.bank_account.name,
        "evidence_imported_by": item.entry.statement.imported_by.username,
        "statement_sha256": item.entry.statement.sha256,
        "amount": f"{item.entry.amount:.2f}",
        "bank_posted_on": item.entry.posted_on.isoformat(),
        "status": item.status,
        "submitted_by": item.submitted_by.username,
        "submitted_at": item.submitted_at.isoformat(),
        "decided_by": item.decided_by.username if item.decided_by_id else None,
        "decided_at": item.decided_at.isoformat() if item.decided_at else None,
        "decision_note": item.decision_note,
        "journal": item.journal_id,
        "posting_date": item.posting_date.isoformat() if item.posting_date else None,
        "reconciliation_basis": "MANUAL_STATEMENT_ATTESTATION_NOT_BANK_API",
        "bank_return_confirmed": any(x.status == "confirmed" for x in item.bank_reversals.all()),
        "bank_return_pending": any(x.status == "pending" for x in item.bank_reversals.all()),
        "returned_total": f"{sum(returned.values(), ZERO):.2f}",
        "return_allocations": [
            {
                "allocation": a.pk, "invoice": a.invoice_id,
                "invoice_number": a.invoice.supplier_invoice_number,
                "amount": f"{a.amount:.2f}",
                "returned": f"{returned.get(a.pk, ZERO):.2f}",
                "available": f"{a.amount - returned.get(a.pk, ZERO):.2f}",
            }
            for a in allocations
        ] if item.status == "confirmed" else [],
    }


def _statement_qs():
    return models.BankStatementImport.objects.select_related(
        "bank_account", "imported_by"
    ).defer("raw_csv")


def _entry_qs():
    return models.BankStatementEntry.objects.select_related(
        "statement", "bank_account"
    ).prefetch_related(
        "supplier_reconciliations",
        "supplier_bank_reversals__reconciliation",
        "supplier_bank_fees__reconciliation",
        "supplier_bank_fee_refunds__fee__reconciliation"
    ).defer("statement__raw_csv")


def _reconcile_qs():
    return models.SupplierPaymentReconciliation.objects.select_related(
        "plan", "plan__supplier", "entry", "entry__bank_account",
        "entry__statement", "entry__statement__imported_by", "submitted_by", "decided_by"
    ).prefetch_related("bank_reversals").defer("entry__statement__raw_csv")


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def statement_imports(request):
    if request.method == "GET":
        qs = scoped_rows(request, models.BankStatementImport, request.query_params, FINANCE)
        return Response([statement_data(obj) for obj in _statement_qs().filter(pk__in=qs.values("pk"))[:200]])

    org = integer(request.data.get("organisation"), "organisation")
    branch = integer(request.data.get("branch"), "branch")
    permitted(request, org, branch, FINANCE)
    account_id = integer(request.data.get("bank_account"), "bank_account")
    account = models.LedgerAccount.objects.filter(
        pk=account_id, organisation_id=org, active=True,
        posting_allowed=True, type="asset"
    ).first()
    if not account or ("bank" not in account.name.casefold() and not account.code.startswith("1010")):
        raise ValidationError({"bank_account": "Choose a posting-enabled bank asset ledger account, never cash-on-hand."})
    branch_obj = models.Branch.objects.filter(pk=branch, organisation_id=org, status="active").first()
    if not branch_obj:
        raise ValidationError({"branch": "Bank evidence must be imported for an active company branch."})
    source_label = text_field(request.data.get("source_label"), "source_label", 8, 130)
    f = request.FILES.get("statement_file")
    if not f:
        raise ValidationError({"statement_file": "Upload an original bank-export CSV file."})
    if f.size > 262144 or f.size == 0:
        raise ValidationError({"statement_file": "Original CSV statement must contain 1–262144 bytes."})
    raw = f.read(262145)
    if len(raw) > 262144 or b"\x00" in raw:
        raise ValidationError({"statement_file": "Invalid or oversized CSV statement."})
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError({"statement_file": "Bank CSV must use UTF-8 encoding."})
    if not decoded.strip():
        raise ValidationError({"statement_file": "Blank bank statement."})
    checksum = hashlib.sha256(raw).hexdigest()
    filename = str(f.name or "bank-statement.csv").replace("\\", "/").rsplit("/", 1)[-1][:180]
    if not filename.lower().endswith(".csv"):
        raise ValidationError({"statement_file": "Only actual CSV statement exports are accepted."})
    try:
        reader = csv.DictReader(io.StringIO(decoded))
        if reader.fieldnames != list(COLUMNS):
            raise ValidationError({"statement_file": "CSV header must be transaction_ref,posted_on,direction,amount,description."})
        parsed = []
        refs = set()
        for row in reader:
            if len(parsed) >= 100:
                raise ValidationError({"statement_file": "Import at most 100 statement entries per file."})
            if None in row or any(value is None for value in row.values()):
                raise ValidationError({"statement_file": "Malformed bank CSV: inconsistent columns."})
            tx_ref = text_field(row["transaction_ref"], "transaction_ref", 6, 90).strip()
            if not REF.fullmatch(tx_ref):
                raise ValidationError({"transaction_ref": "Transaction reference must be six or more standard reference characters."})
            tx_ref = tx_ref.upper()
            if tx_ref in refs:
                raise ValidationError({"transaction_ref": "Duplicate bank reference in uploaded statement."})
            refs.add(tx_ref)
            posted = day(row["posted_on"], "posted_on")
            if posted > timezone.localdate() or posted < timezone.localdate() - timedelta(days=5 * 366):
                raise ValidationError({"posted_on": "Bank transaction date must be no later than today and within five years."})
            direction = str(row["direction"] or "").strip().lower()
            if direction not in ("debit", "credit"):
                raise ValidationError({"direction": "Each bank entry must specify debit or credit."})
            amount = positive(row["amount"], "amount")
            description = text_field(row["description"], "description", 5, 320)
            parsed.append((tx_ref, posted, direction, amount, description))
    except csv.Error:
        raise ValidationError({"statement_file": "Malformed statement CSV."})
    if not parsed:
        raise ValidationError({"statement_file": "CSV contains no bank transactions."})
    with transaction.atomic():
        # Both the exact evidence bytes and the bank reference are unique;
        # never allow a repeated statement import to post the same debit twice.
        if models.BankStatementImport.objects.filter(organisation_id=org, sha256=checksum).exists():
            raise ValidationError({"statement_file": "This exact evidence file has already been imported."})
        if models.BankStatementEntry.objects.filter(
            organisation_id=org, bank_account_id=account_id,
            transaction_ref__in=[r[0] for r in parsed]
        ).exists():
            raise ValidationError({"transaction_ref": "One or more bank transaction references have already been imported."})
        # Original CSV is encrypted before the database transaction writes it.
        # Encryption key is external to the database and never returned by API.
        secured_evidence = encrypt_evidence(
            raw, org, branch, account_id, checksum
        )
        statement = models.BankStatementImport(
            organisation_id=org, branch=branch_obj, bank_account=account,
            source_label=source_label, source_filename=filename, sha256=checksum,
            raw_csv=secured_evidence, imported_by=request.user, row_count=len(parsed)
        )
        validate(statement)
        statement.save()
        for reference, posted, direction, amount, description in parsed:
            entry = models.BankStatementEntry(
                statement=statement, organisation_id=org, branch=branch_obj,
                bank_account=account, transaction_ref=reference,
                posted_on=posted, direction=direction, amount=amount,
                description=description
            )
            validate(entry)
            entry.save()
        audit(org, request.user, "import", "BankStatementImport", statement.pk, {
            "branch_id": branch, "bank_account": account_id,
            "file_sha256": checksum, "row_count": len(parsed),
            "source_label": source_label,
            "source": "manual_uploaded_statement_not_bank_api_verified"
        })
    return Response(statement_data(_statement_qs().get(pk=statement.pk)), status=201)


@api_view(["GET"])
def statement_entries(request):
    qs = scoped_rows(request, models.BankStatementEntry, request.query_params, FINANCE)
    return Response([entry_data(obj) for obj in _entry_qs().filter(pk__in=qs.values("pk"))[:250]])


@api_view(["GET", "POST"])
def reconciliations(request):
    if request.method == "GET":
        qs = scoped_rows(request, models.SupplierPaymentReconciliation, request.query_params, FINANCE)
        return Response([reconciliation_data(obj) for obj in _reconcile_qs().filter(pk__in=qs.values("pk"))[:250]])
    plan_id = integer(request.data.get("plan"), "plan")
    entry_id = integer(request.data.get("bank_entry"), "bank_entry")
    lookup = list(models.SupplierPaymentAllocation.objects.filter(plan_id=plan_id).values("invoice__order_id"))
    if not lookup:
        raise ValidationError({"plan": "Payment plan has no source-approved invoice allocations."})
    with transaction.atomic():
        po_ids = sorted({r["invoice__order_id"] for r in lookup})
        list(models.PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by("pk"))
        plan = models.SupplierPaymentPlan.objects.select_for_update().filter(pk=plan_id).first()
        entry = models.BankStatementEntry.objects.select_for_update().select_related(
            "statement", "bank_account"
        ).filter(pk=entry_id).first()
        if not plan or not entry:
            raise ValidationError({"statement": "Choose an existing approved plan and bank statement transaction."})
        permitted(request, plan.organisation_id, plan.branch_id, FINANCE)
        if plan.status != "approved":
            raise ValidationError({"plan": "Only independently approved, unexecuted bank-transfer plans can be matched."})
        if plan.channel != "bank_transfer":
            raise ValidationError({"channel": "CSV bank evidence matching is available only for bank-transfer plans."})
        if entry.organisation_id != plan.organisation_id or entry.branch_id != plan.branch_id:
            raise ValidationError({"bank_entry": "Bank evidence must relate to the plan's company and branch."})
        if entry.direction != "debit":
            raise ValidationError({"direction": "A supplier bank payout requires an actual outgoing debit."})
        require_statement_entry(entry)
        total = sum((a.amount for a in plan.allocations.all()), ZERO)
        if entry.amount != total:
            raise ValidationError({"amount": "Bank statement debit must exactly equal the approved payment instruction amount."})
        if plan.reference.upper() not in entry.description.upper():
            raise ValidationError({"description": "Bank debit memo must contain the exact approved remittance reference."})
        if entry.posted_on < plan.submitted_at.date() - timedelta(days=1):
            raise ValidationError({"posted_on": "Bank debit predates the approved instruction submission."})
        if models.SupplierBankFee.objects.filter(
            entry=entry, status__in=("pending", "confirmed")
        ).exists():
            raise ValidationError({"bank_entry": "This statement debit has been reserved for a source-linked bank charge."})
        if models.SupplierPaymentReconciliation.objects.filter(
            plan=plan, status__in=("pending", "confirmed")
        ).exists() or models.SupplierPaymentReconciliation.objects.filter(
            entry=entry, status__in=("pending", "confirmed")
        ).exists():
            raise ValidationError({"match": "An active bank statement match already exists for this plan or debit."})
        record = models.SupplierPaymentReconciliation(
            organisation=plan.organisation, branch=plan.branch,
            plan=plan, entry=entry, submitted_by=request.user
        )
        validate(record)
        record.save()
        audit(plan.organisation_id, request.user, "request", "SupplierPaymentReconciliation", record.pk, {
            "plan_id": plan.pk, "bank_entry_id": entry.pk, "bank_reference": entry.transaction_ref,
            "statement_sha256": entry.statement.sha256, "amount": f"{total:.2f}",
            "bank_authenticity": "not_bank_API_verified"
        })
    return Response(reconciliation_data(_reconcile_qs().get(pk=record.pk)), status=201)


@api_view(["POST"])
def reconciliation_decision(request, pk):
    action = request.data.get("decision")
    if action not in ("confirm", "reject"):
        raise ValidationError({"decision": "Choose confirm or reject."})
    reason = text_field(request.data.get("reason") or "", "reason", 0, 500)
    if action == "reject" and len(reason) < 8:
        raise ValidationError({"reason": "Document why the bank evidence was rejected."})
    minimal = models.SupplierPaymentReconciliation.objects.filter(pk=pk).values(
        "organisation_id", "plan_id", "status", "entry_id"
    ).first()
    if not minimal:
        raise ValidationError({"reconciliation": "Statement reconciliation request not found."})
    hq(request, minimal["organisation_id"])
    posting_date = day(request.data.get("posting_date"), "posting_date") if action == "confirm" else None
    if posting_date and posting_date > timezone.localdate():
        raise ValidationError({"posting_date": "Future-dated bank postings are prohibited."})
    with transaction.atomic():
        # Accounting period -> PO(s) -> source invoice(s) -> bank entry -> plan
        # -> reconciliation. This matches source AP and credit-note lock order.
        period = None
        if action == "confirm":
            period = models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=minimal["organisation_id"], month=posting_date.replace(day=1)
            ).first()
            if not period or period.locked_at:
                raise ValidationError({"period": "Choose a currently open accounting period."})
        allocations = list(models.SupplierPaymentAllocation.objects.filter(
            plan_id=minimal["plan_id"]
        ).values("invoice_id", "invoice__order_id"))
        po_ids = sorted({x["invoice__order_id"] for x in allocations})
        list(models.PurchaseOrder.objects.select_for_update().filter(pk__in=po_ids).order_by("pk"))
        invoices = {
            i.pk: i for i in models.SupplierInvoice.objects.select_for_update(of=("self",)).filter(
                pk__in=[x["invoice_id"] for x in allocations]
            ).select_related("journal")
        }
        entry = models.BankStatementEntry.objects.select_for_update().select_related(
            "statement", "bank_account"
        ).get(pk=minimal["entry_id"])
        plan = models.SupplierPaymentPlan.objects.select_for_update().select_related(
            "supplier", "branch"
        ).get(pk=minimal["plan_id"])
        record = models.SupplierPaymentReconciliation.objects.select_for_update().get(pk=pk)
        if record.status == "confirmed" and action == "confirm":
            legitimately_returned = (
                plan.status in ("partially_returned", "reversed") and
                models.SupplierBankReversal.objects.filter(
                    reconciliation=record, status="confirmed", journal__isnull=False
                ).exists()
            )
            if (plan.status != "settled" and not legitimately_returned) or not record.journal_id:
                raise ValidationError({"reconciliation": "Previously confirmed bank posting is not consistent. Finance investigation required."})
            return Response(reconciliation_data(_reconcile_qs().get(pk=pk)))
        if record.status != "pending":
            raise ValidationError({"reconciliation": "Only pending statement matches can be independently decided."})
        if action == "confirm":
            if plan.status != "approved" or plan.channel != "bank_transfer":
                raise ValidationError({"plan": "Payment instruction is not an approved, eligible bank transfer."})
            if (
                request.user.pk in (
                    record.submitted_by_id, entry.statement.imported_by_id,
                    plan.submitted_by_id, plan.decided_by_id
                )
            ):
                raise PermissionDenied("Statement reconciliation requires an independent HQ reviewer who did not import evidence, propose the match or submit/approve the payment instruction.")
            if entry.direction != "debit" or entry.organisation_id != plan.organisation_id or entry.branch_id != plan.branch_id:
                raise ValidationError({"statement": "Bank debit does not match the payment instruction's company or branch."})
            require_statement_entry(entry)
            if not entry.bank_account.active or not entry.bank_account.posting_allowed or entry.bank_account.type != "asset":
                raise ValidationError({"bank_account": "Bank ledger account must remain an active posting asset."})
            if plan.reference.upper() not in entry.description.upper():
                raise ValidationError({"bank_entry": "Bank memo no longer matches instruction reference."})
            if posting_date < entry.posted_on or posting_date < plan.submitted_at.date():
                raise ValidationError({"posting_date": "Posting date cannot predate the source bank transaction or payment instruction."})
            if record.plan_id != plan.pk or record.entry_id != entry.pk or record.organisation_id != plan.organisation_id:
                raise ValidationError({"reconciliation": "Source match ownership is inconsistent."})
            source_lines = []
            planned_total = ZERO
            for a in plan.allocations.select_related("invoice").order_by("pk"):
                invoice = invoices[a.invoice_id]
                if (
                    invoice.organisation_id != plan.organisation_id
                    or invoice.branch_id != plan.branch_id
                    or invoice.supplier_id != plan.supplier_id
                    or invoice.status != "approved"
                    or not invoice.journal_id
                    or invoice.journal.status != "posted"
                ):
                    raise ValidationError({"invoice": "Source payable must remain independently approved, posted and scoped."})
                if posting_date < invoice.journal.entry_date:
                    raise ValidationError({"posting_date": "A supplier bank settlement cannot predate original accrued AP."})
                payable = list(models.JournalLine.objects.filter(
                    journal=invoice.journal, credit__gt=0,
                    account__type="liability",
                    account__organisation_id=plan.organisation_id
                ).select_related("account"))
                if len(payable) != 1 or not payable[0].account.active or not payable[0].account.posting_allowed:
                    raise ValidationError({"journal": "One active AP liability account is required for each source invoice."})
                gross = sum((x.total for x in invoice.lines.select_related("order_line").all()), ZERO)
                credits = models.SupplierCreditLine.objects.filter(
                    invoice_line__invoice=invoice, note__status="approved"
                ).aggregate(total=Sum("posted_amount"))["total"] or ZERO
                _, _, settled = bank_payment_totals(invoice)
                if settled + a.amount > gross - credits:
                    raise ValidationError({"amount": f"Invoice {invoice.supplier_invoice_number} is overallocated against its current unpaid liability."})
                source_lines.append((a, payable[0].account))
                planned_total += a.amount
            if entry.amount != planned_total:
                raise ValidationError({"amount": "Source bank debit differs from approved invoice allocation total."})
            if models.SupplierBankFee.objects.filter(
                entry=entry, status__in=("pending", "confirmed")
            ).exists():
                raise ValidationError({"bank_entry": "Bank debit is reserved or posted as a bank charge."})
            if models.SupplierPaymentReconciliation.objects.filter(
                entry=entry, status="confirmed"
            ).exclude(pk=record.pk).exists():
                raise ValidationError({"statement": "Bank transaction was already posted to another supplier settlement."})
            reference = f"SYS-BANK-SUP-{record.pk}"
            if models.JournalEntry.objects.filter(
                organisation_id=plan.organisation_id, reference=reference
            ).exists():
                raise ValidationError({"journal": "Settlement journal reference already exists. Investigate before retry."})
            journal = models.JournalEntry(
                organisation=plan.organisation, branch=plan.branch,
                period=period, reference=reference, entry_date=posting_date,
                description=f"Manual bank statement reconciliation: {entry.transaction_ref} / {plan.reference}"[:1200],
                status="posted", created_by=record.submitted_by,
                posted_by=request.user, posted_at=timezone.now()
            )
            validate(journal)
            journal.save()
            for no, (a, account) in enumerate(source_lines, 1):
                line = models.JournalLine(
                    journal=journal, account=account, line_number=no,
                    memo=f"External supplier debit / {a.invoice.supplier_invoice_number}"[:240],
                    debit=a.amount, credit=ZERO
                )
                validate(line)
                line.save()
            bank_credit = models.JournalLine(
                journal=journal, account=entry.bank_account,
                line_number=len(source_lines) + 1,
                memo=f"Statement {entry.transaction_ref}"[:240],
                debit=ZERO, credit=planned_total
            )
            validate(bank_credit)
            bank_credit.save()
            record.status = "confirmed"
            record.journal = journal
            record.posting_date = posting_date
            plan.status = "settled"
            plan.save(update_fields=["status"])
            change = {
                "plan_id": plan.pk, "statement_id": entry.statement_id,
                "statement_sha256": entry.statement.sha256,
                "bank_entry_id": entry.pk, "transaction_ref": entry.transaction_ref,
                "journal_id": journal.pk, "amount": f"{planned_total:.2f}",
                "verification_basis": "independent_manual_uploaded_csv_attestation_NOT_BANK_API"
            }
        else:
            record.status = "rejected"
            change = {
                "plan_id": plan.pk, "bank_entry_id": entry.pk, "reason": reason
            }
        record.decided_by = request.user
        record.decided_at = timezone.now()
        record.decision_note = reason
        validate(record)
        record.save(update_fields=[
            "status", "journal", "posting_date", "decided_by", "decided_at", "decision_note"
        ])
        audit(record.organisation_id, request.user, action, "SupplierPaymentReconciliation", record.pk, change)
    return Response(reconciliation_data(_reconcile_qs().get(pk=pk)))
