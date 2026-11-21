"""Source-locked bank charge evidence for recorded supplier bank transfers.

A fee consumes bank cash and an expense ledger, never supplier AP.
The original remittance may be wholly or partially returned; all allocations
and source settlements remain untouched. Bank statements remain manually
attested until authenticated banking connectivity is available.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class SupplierBankFee(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting independent bank charge review"
        CONFIRMED = "confirmed", "Charge independently reviewed and posted"
        REJECTED = "rejected", "Charge rejected"

    organisation = models.ForeignKey(
        "operations.Organisation", on_delete=models.PROTECT, related_name="supplier_bank_fees"
    )
    branch = models.ForeignKey(
        "operations.Branch", on_delete=models.PROTECT, related_name="supplier_bank_fees"
    )
    reconciliation = models.ForeignKey(
        "operations.SupplierPaymentReconciliation", on_delete=models.PROTECT, related_name="bank_fees"
    )
    entry = models.ForeignKey(
        "operations.BankStatementEntry", on_delete=models.PROTECT, related_name="supplier_bank_fees"
    )
    expense_account = models.ForeignKey(
        "operations.LedgerAccount", on_delete=models.PROTECT, related_name="supplier_bank_charge_records"
    )
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_supplier_bank_fees"
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="reviewed_supplier_bank_fees"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    posting_date = models.DateField(null=True, blank=True)
    journal = models.OneToOneField(
        "operations.JournalEntry", on_delete=models.PROTECT, null=True, blank=True,
        related_name="supplier_bank_fee_source"
    )

    class Meta:
        ordering = ("-submitted_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("entry",), condition=Q(status__in=("pending", "confirmed")),
                name="bank_one_active_fee_per_source_debit"
            )
        ]

    def clean(self):
        if self.reconciliation_id and (
            self.reconciliation.organisation_id != self.organisation_id or
            self.reconciliation.branch_id != self.branch_id
        ):
            raise ValidationError("Bank fee must reference the same company's settled payment branch.")
        if self.entry_id and (
            self.entry.organisation_id != self.organisation_id or
            self.entry.branch_id != self.branch_id
        ):
            raise ValidationError("Bank fee evidence must belong to the source company and branch.")
        if self.expense_account_id and (
            self.expense_account.organisation_id != self.organisation_id or
            self.expense_account.type != "expense"
        ):
            raise ValidationError("Bank fee requires a company-owned expense ledger account.")
        if self.status == self.Status.CONFIRMED and (
            not self.journal_id or not self.posting_date or not self.decided_by_id
        ):
            raise ValidationError("Confirmed bank fees require independent approval and a posted journal.")
