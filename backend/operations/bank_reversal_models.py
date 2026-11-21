"""Immutable source-linked manual evidence for a returned supplier bank settlement."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class SupplierBankReversal(models.Model):
    """Bank credit evidence returns the *entire* independently reconciled payout.

    Original bank debit, approved remittance, AP invoice and original cash
    journal remain untouched. A separate period-posted correcting journal
    restores supplier AP and bank balances after independent review.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting independent return-evidence review"
        CONFIRMED = "confirmed", "Bank credit reviewed; GL correction posted"
        REJECTED = "rejected", "Return evidence rejected"

    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="supplier_bank_reversals")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="supplier_bank_reversals")
    reconciliation = models.ForeignKey("operations.SupplierPaymentReconciliation", on_delete=models.PROTECT, related_name="bank_reversals")
    entry = models.ForeignKey("operations.BankStatementEntry", on_delete=models.PROTECT, related_name="supplier_bank_reversals")
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_supplier_bank_reversals")
    submitted_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="reviewed_supplier_bank_reversals")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    posting_date = models.DateField(null=True, blank=True)
    journal = models.OneToOneField("operations.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="supplier_bank_reversal_source")

    class Meta:
        ordering = ("-submitted_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("reconciliation",), condition=Q(status__in=("pending", "confirmed")),
                name="bank_single_active_return_per_settlement"
            ),
            models.UniqueConstraint(
                fields=("entry",), condition=Q(status__in=("pending", "confirmed")),
                name="bank_single_active_return_per_credit"
            ),
        ]

    def clean(self):
        if self.reconciliation_id and (
            self.reconciliation.organisation_id != self.organisation_id
            or self.reconciliation.branch_id != self.branch_id
        ):
            raise ValidationError("Bank reversal must belong to the settled company's operating branch")
        if self.entry_id and (
            self.entry.organisation_id != self.organisation_id
            or self.entry.branch_id != self.branch_id
        ):
            raise ValidationError("Bank return evidence must belong to the company's operating branch")
        if self.status == self.Status.CONFIRMED and (not self.journal_id or not self.posting_date):
            raise ValidationError("Confirmed bank reversals require an independently posted correcting journal")
