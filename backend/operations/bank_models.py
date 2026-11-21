"""Private bank statement evidence and independently approved supplier AP settlements.

The source is a user-uploaded bank CSV, NOT a bank API or bank-authenticated feed.
Authenticated AES-256-GCM ciphertext of original source bytes is retained
in the private database for audit, never public media. The encryption key is
kept separately in the runtime secret environment.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class BankStatementImport(models.Model):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="bank_statement_imports")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="bank_statement_imports")
    bank_account = models.ForeignKey("operations.LedgerAccount", on_delete=models.PROTECT, related_name="bank_statements")
    source_label = models.CharField(max_length=130)
    source_filename = models.CharField(max_length=180)
    sha256 = models.CharField(max_length=64)
    # Historical column name retained for compatibility; contents MUST be AES-GCM
    # ciphertext, not plaintext. Never expose through DRF serializers or Django admin.
    raw_csv = models.BinaryField()
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="imported_bank_statements")
    imported_at = models.DateTimeField(default=timezone.now)
    row_count = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ("-imported_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("organisation", "sha256"), name="bank_evidence_org_sha_unique")
        ]

    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Statement source branch belongs to another company")
        if self.bank_account_id and (
            self.bank_account.organisation_id != self.organisation_id
            or self.bank_account.type != "asset"
        ):
            raise ValidationError("Statement bank account must be a company asset account")


class BankStatementEntry(models.Model):
    statement = models.ForeignKey(BankStatementImport, on_delete=models.PROTECT, related_name="entries")
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="bank_entries")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="bank_entries")
    bank_account = models.ForeignKey("operations.LedgerAccount", on_delete=models.PROTECT, related_name="statement_entries")
    transaction_ref = models.CharField(max_length=90)
    posted_on = models.DateField()
    direction = models.CharField(max_length=6, choices=(("debit", "Debit/outflow"), ("credit", "Credit/inflow")))
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    description = models.CharField(max_length=320)
    class Meta:
        ordering = ("-posted_on", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("organisation", "bank_account", "transaction_ref"),
                name="bank_txn_reference_account_unique"
            ),
            models.CheckConstraint(condition=Q(amount__gt=Decimal("0.00")), name="bank_entry_positive")
        ]
    def clean(self):
        if self.statement_id and (
            self.statement.organisation_id != self.organisation_id
            or self.statement.branch_id != self.branch_id
            or self.statement.bank_account_id != self.bank_account_id
        ):
            raise ValidationError("Statement transaction must belong to the original company, branch and bank account")


class SupplierPaymentReconciliation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending independent bank evidence review"
        CONFIRMED = "confirmed", "Manually statement-reconciled and GL posted"
        REJECTED = "rejected", "Statement match rejected"
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="supplier_reconciliations")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="supplier_reconciliations")
    plan = models.ForeignKey("operations.SupplierPaymentPlan", on_delete=models.PROTECT, related_name="reconciliations")
    entry = models.ForeignKey(BankStatementEntry, on_delete=models.PROTECT, related_name="supplier_reconciliations")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_supplier_reconciliations")
    submitted_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="reviewed_supplier_reconciliations")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    posting_date = models.DateField(null=True, blank=True)
    journal = models.OneToOneField("operations.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="supplier_reconciliation_source")
    class Meta:
        ordering = ("-submitted_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("plan",), condition=Q(status__in=("pending", "confirmed")),
                name="bank_one_active_reconciliation_per_plan"
            ),
            models.UniqueConstraint(
                fields=("entry",), condition=Q(status__in=("pending", "confirmed")),
                name="bank_one_active_reconciliation_per_entry"
            )
        ]

    def clean(self):
        if self.plan_id and (
            self.plan.organisation_id != self.organisation_id
            or self.plan.branch_id != self.branch_id
        ):
            raise ValidationError("Supplier settlement must use the plan's company and operating branch")
        if self.entry_id and (
            self.entry.organisation_id != self.organisation_id
            or self.entry.branch_id != self.branch_id
        ):
            raise ValidationError("Statement evidence must belong to the same company and branch")
        if self.status == self.Status.CONFIRMED and (not self.journal_id or not self.posting_date):
            raise ValidationError("Confirmed supplier settlements require a linked GL cash journal")
