"""Read-only bank import coverage and exception intelligence for finance.

This is *internal coverage of manually uploaded transactions*, not proof that
bank statements are complete, authentic, or balanced to an external bank.
Nothing in this module approves/post journals or changes supplier liabilities.
"""
import csv
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.db.models import Prefetch
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import models
from .bank_views import require_statement_entry
from .ledger_views import day, integer
from .procurement_views import FINANCE, scoped_rows

ZERO = Decimal("0.00")
STATUSES = {"all", "posted", "pending", "unclassified", "aged_unclassified", "integrity_alert", "claim_conflict"}
WORKFLOWS = (
    ("supplier_reconciliations", "supplier_payment", "credit"),
    ("supplier_bank_reversals", "supplier_return", "debit"),
    ("supplier_bank_fees", "bank_charge", "credit"),
    ("supplier_bank_fee_refunds", "bank_fee_refund", "debit"),
)
MAX_ROWS = 10000
CSV_LIMIT = 5000


def _money(value):
    return f"{value:.2f}"


def _claims(entry):
    active = []
    rejected = 0
    for attribute, label, direction in WORKFLOWS:
        for claim in getattr(entry, attribute).all():
            if claim.status == "rejected":
                rejected += 1
            elif claim.status in ("pending", "confirmed"):
                active.append((claim, label, direction))
    return active, rejected


def _posted_gl_valid(entry, claim, direction):
    journal = claim.journal
    allowed = ("posted", "reversed") if isinstance(claim, models.SupplierPaymentReconciliation) else ("posted",)
    if (
        not journal or journal.status not in allowed or
        not claim.posting_date or journal.entry_date != claim.posting_date or
        journal.entry_date < entry.posted_on or
        journal.organisation_id != entry.organisation_id or
        journal.branch_id != entry.branch_id
    ):
        return False
    lines = list(journal.lines.all())
    debit = sum((line.debit for line in lines), ZERO)
    credit = sum((line.credit for line in lines), ZERO)
    if debit != credit or debit != entry.amount or len(lines) < 2:
        return False
    matching = [
        line for line in lines if line.account_id == entry.bank_account_id and
        (line.debit == entry.amount and line.credit == ZERO if direction == "debit"
         else line.credit == entry.amount and line.debit == ZERO)
    ]
    return len(matching) == 1


def _classify(entry, evidence_ok, today):
    active, rejected = _claims(entry)
    row = {
        "id": entry.pk, "statement": entry.statement_id,
        "source_label": entry.statement.source_label,
        "source_sha256": entry.statement.sha256,
        "branch": entry.branch_id, "branch_name": entry.branch.name,
        "bank_account": entry.bank_account_id,
        "bank_account_code": entry.bank_account.code,
        "bank_account_name": entry.bank_account.name,
        "reference": entry.transaction_ref,
        "posted_on": entry.posted_on.isoformat(),
        "direction": entry.direction, "amount": _money(entry.amount),
        "description": entry.description,
        "days_since_bank_posting": max(0, (today - entry.posted_on).days),
        "rejected_review_attempts": rejected,
        "source_integrity": "verified" if evidence_ok else "failed",
        "status": "unclassified", "workflow": None,
        "review_id": None, "journal": None, "posting_date": None,
    }
    if not evidence_ok:
        row["status"] = "integrity_alert"
    elif len(active) > 1:
        row["status"] = "claim_conflict"
    elif active:
        claim, label, gl_direction = active[0]
        row["workflow"] = label
        row["review_id"] = claim.pk
        row["journal"] = claim.journal_id
        row["posting_date"] = claim.posting_date.isoformat() if claim.posting_date else None
        if (
            claim.organisation_id != entry.organisation_id or
            claim.branch_id != entry.branch_id or
            (claim.status == "pending" and (claim.journal_id or claim.posting_date))
        ):
            row["status"] = "integrity_alert"
        elif claim.status == "pending":
            row["status"] = "pending"
        elif _posted_gl_valid(entry, claim, gl_direction):
            row["status"] = "posted"
        else:
            row["status"] = "integrity_alert"
    row["aged_unclassified"] = row["status"] == "unclassified" and row["days_since_bank_posting"] >= 7
    return row


def _csv_value(value):
    """Defend downloaded finance CSV against spreadsheet formula injection."""
    output = str(value if value is not None else "")
    if output.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + output
    return output


@api_view(["GET"])
def bank_reconciliation_exceptions(request):
    params = request.query_params
    today = timezone.localdate()
    until = day(params.get("to") or today.isoformat(), "to")
    since = day(params.get("from") or (today - timedelta(days=89)).isoformat(), "from")
    if (
        since > until or until > today or
        (until - since).days > 366 or
        since < today - timedelta(days=5 * 366)
    ):
        raise ValidationError({"date_range": "Choose a past date range of at most 367 days, within the last five years."})
    status = params.get("status", "all")
    if status not in STATUSES:
        raise ValidationError({"status": "Choose all, posted, pending, unclassified, aged_unclassified, integrity_alert or claim_conflict."})
    account_id = integer(params["bank_account"], "bank_account") if params.get("bank_account") else None
    page = integer(params.get("page", "1"), "page")
    page_size = integer(params.get("page_size", "100"), "page_size")
    if not 1 <= page <= 10000 or not 1 <= page_size <= 200:
        raise ValidationError({"page": "Page must be positive and page size between 1 and 200."})
    exporting = params.get("export") == "csv"
    if params.get("export") not in (None, "", "csv"):
        raise ValidationError({"export": "Only CSV output is supported."})

    queryset = scoped_rows(request, models.BankStatementEntry, params, FINANCE)
    queryset = queryset.filter(posted_on__gte=since, posted_on__lte=until)
    if account_id is not None:
        if account_id < 1:
            raise ValidationError({"bank_account": "Choose a valid company bank asset account."})
        queryset = queryset.filter(bank_account_id=account_id)
    count = queryset.count()
    if count > MAX_ROWS:
        raise ValidationError({"date_range": "Too many imported rows to verify safely. Choose a narrower date range (maximum 10,000 entries)."})
    entries = list(queryset.select_related(
        "statement", "bank_account", "branch"
    ).prefetch_related(
        Prefetch("supplier_reconciliations", queryset=models.SupplierPaymentReconciliation.objects.select_related("journal")),
        Prefetch("supplier_bank_reversals", queryset=models.SupplierBankReversal.objects.select_related("journal")),
        Prefetch("supplier_bank_fees", queryset=models.SupplierBankFee.objects.select_related("journal")),
        Prefetch("supplier_bank_fee_refunds", queryset=models.SupplierBankFeeRefund.objects.select_related("journal")),
    ).order_by("-posted_on", "-pk"))

    statement_ok = {}
    for entry in entries:
        if entry.statement_id in statement_ok:
            continue
        try:
            # Verifies GCM envelope, original CSV hash, all source bank entries,
            # dates, amounts, directions and account ownership for this statement.
            require_statement_entry(entry)
        except ValidationError:
            statement_ok[entry.statement_id] = False
        else:
            statement_ok[entry.statement_id] = True

    summary = {
        "total_rows": count, "statement_imports": len(statement_ok),
        "verified_imports": sum(statement_ok.values()),
        "failed_imports": len(statement_ok) - sum(statement_ok.values()),
        "debit_amount": ZERO, "credit_amount": ZERO,
        "posted": 0, "pending": 0, "unclassified": 0,
        "aged_unclassified": 0, "integrity_alert": 0, "claim_conflict": 0,
        "posted_debit": ZERO, "posted_credit": ZERO,
        "unclassified_debit": ZERO, "unclassified_credit": ZERO,
    }
    accounts = {}
    rows = []
    for entry in entries:
        record = _classify(entry, statement_ok[entry.statement_id], today)
        rows.append(record)
        direction = record["direction"]
        summary[f"{direction}_amount"] += entry.amount
        classification = record["status"]
        summary[classification] += 1
        if classification == "posted":
            summary[f"posted_{direction}"] += entry.amount
        if classification == "unclassified":
            summary[f"unclassified_{direction}"] += entry.amount
            if record["aged_unclassified"]:
                summary["aged_unclassified"] += 1
        if entry.bank_account_id not in accounts:
            accounts[entry.bank_account_id] = {
                "bank_account": entry.bank_account_id,
                "bank_account_code": entry.bank_account.code,
                "bank_account_name": entry.bank_account.name,
                "total_rows": 0, "posted": 0, "pending": 0,
                "unclassified": 0, "integrity_alert": 0, "claim_conflict": 0
            }
        account = accounts[entry.bank_account_id]
        account["total_rows"] += 1
        account[classification] += 1
    selected = [row for row in rows if status == "all" or row["status"] == status
                or (status == "aged_unclassified" and row["aged_unclassified"])]
    selected_count = len(selected)

    if exporting:
        if selected_count > CSV_LIMIT:
            raise ValidationError({"export": "More than 5,000 matching rows. Narrow the date window or status before exporting."})
        output = StringIO()
        writer = csv.writer(output)
        columns = (
            "posted_on", "reference", "branch_name", "bank_account_code",
            "bank_account_name", "direction", "amount", "status", "workflow",
            "review_id", "journal", "posting_date", "days_since_bank_posting",
            "rejected_review_attempts", "source_integrity", "source_label",
            "source_sha256", "description"
        )
        writer.writerow(columns)
        for row in selected:
            writer.writerow([_csv_value(row.get(key)) for key in columns])
        result = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
        result["Content-Disposition"] = 'attachment; filename="icommand360-bank-coverage.csv"'
        result["Cache-Control"] = "private, no-store"
        result["X-Content-Type-Options"] = "nosniff"
        return result

    start = (page - 1) * page_size
    monetary = {"debit_amount", "credit_amount", "posted_debit", "posted_credit", "unclassified_debit", "unclassified_credit"}
    safe_summary = {k: _money(v) if k in monetary else v for k, v in summary.items()}
    return Response({
        "organisation": integer(params.get("organisation"), "organisation"),
        "branch": integer(params["branch"], "branch") if params.get("branch") else None,
        "date_from": since.isoformat(), "date_to": until.isoformat(),
        "snapshot_at": timezone.now().isoformat(),
        "source_basis": "MANUALLY_IMPORTED_ENCRYPTED_CSV_NOT_BANK_API_AUTHENTICATED",
        "coverage_basis": "SUPPORTED_SUPPLIER_WORKFLOWS_ONLY_NOT_EXTERNAL_BANK_BALANCE_RECONCILIATION",
        "warning": "Unclassified bank rows may belong to unrelated valid workflows. Imported statements do not prove missing periods, external balances, or bank identity.",
        "summary": safe_summary,
        "accounts": sorted(accounts.values(), key=lambda x: x["bank_account_code"]),
        "status": status, "matched_rows": selected_count,
        "page": page, "page_size": page_size,
        "has_next": start + page_size < selected_count,
        "rows": selected[start:start + page_size],
    })
