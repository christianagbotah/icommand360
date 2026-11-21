"""Source-linked, independently approved bank charge refunds.

A bank statement credit refunds all or part of a posted bank charge expense.
It must never be treated as a supplier-payment return or change supplier AP.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class SupplierBankFeeRefund(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting independent fee-refund review"
        CONFIRMED = "confirmed", "Bank refund independently posted"
        REJECTED = "rejected", "Fee refund rejected"

    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="bank_fee_refunds")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="bank_fee_refunds")
    fee = models.ForeignKey("operations.SupplierBankFee", on_delete=models.PROTECT, related_name="refunds")
    entry = models.ForeignKey("operations.BankStatementEntry", on_delete=models.PROTECT, related_name="supplier_bank_fee_refunds")
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_bank_fee_refunds")
    submitted_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="reviewed_bank_fee_refunds")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    posting_date = models.DateField(null=True, blank=True)
    journal = models.OneToOneField("operations.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="bank_fee_refund_source")

    class Meta:
        ordering = ("-submitted_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("entry",), condition=Q(status__in=("pending", "confirmed")),
                name="bank_fee_refund_one_claim_per_credit"
            ),
            models.UniqueConstraint(
                fields=("fee",), condition=Q(status="pending"),
                name="bank_fee_one_pending_refund"
            )
        ]

    def clean(self):
        if self.fee_id and (
            self.fee.organisation_id != self.organisation_id
            or self.fee.branch_id != self.branch_id
        ):
            raise ValidationError("Fee refund must have the original bank charge's company and branch.")
        if self.entry_id and (
            self.entry.organisation_id != self.organisation_id
            or self.entry.branch_id != self.branch_id
            or self.entry.direction != "credit"
        ):
            raise ValidationError("Fee refund evidence must be an incoming bank credit for the same company and branch.")
        if self.status == self.Status.CONFIRMED and (
            not self.journal_id or not self.posting_date or not self.decided_by_id
        ):
            raise ValidationError("Confirmed bank fee refunds require an approved and posted journal.")
