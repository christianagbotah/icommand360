"""Audited, source-linked closure requests for already-approved purchase orders.

Closing permanently stops new receiving. Later invoices may match verified old receipts only. Budget
release cannot exceed the portion neither verified nor approved as billed.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class PurchaseOrderClosure(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting independent head-office review"
        APPROVED = "approved", "Order closed and eligible budget released"
        REJECTED = "rejected", "Closure rejected"

    organisation = models.ForeignKey(
        "operations.Organisation", on_delete=models.PROTECT, related_name="po_closures"
    )
    branch = models.ForeignKey(
        "operations.Branch", on_delete=models.PROTECT, related_name="po_closures"
    )
    order = models.ForeignKey(
        "operations.PurchaseOrder", on_delete=models.PROTECT, related_name="closure_requests"
    )
    reason = models.CharField(max_length=500)
    evidence_reference = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_po_closures"
    )
    created_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="decided_po_closures"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    # Immutable snapshots of the order's original approved commitment and
    # delivery/ledger-backed amount retained at final approval.
    original_commitment = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )
    retained_commitment = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )
    released_commitment = models.DecimalField(
        max_digits=15, decimal_places=2, default=Decimal("0.00")
    )

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("order",), condition=Q(status="pending"),
                name="proc_one_pending_po_closure"
            ),
            models.CheckConstraint(
                condition=Q(original_commitment__gte=0), name="proc_close_original_nonnegative"
            ),
            models.CheckConstraint(
                condition=Q(retained_commitment__gte=0), name="proc_close_retained_nonnegative"
            ),
            models.CheckConstraint(
                condition=Q(released_commitment__gte=0), name="proc_close_released_nonnegative"
            ),
        ]

    def clean(self):
        if self.order_id and (
            self.order.organisation_id != self.organisation_id
            or self.order.branch_id != self.branch_id
        ):
            raise ValidationError("Purchase order closure must use the original company and branch")
        if not 12 <= len((self.reason or "").strip()) <= 500:
            raise ValidationError({"reason": "Describe the closure justification in 12–500 characters"})
        if not 5 <= len((self.evidence_reference or "").strip()) <= 120:
            raise ValidationError({"evidence_reference": "A supporting document reference is required"})
        if self.released_commitment > self.original_commitment:
            raise ValidationError("Released commitment cannot exceed the original purchase order authorization")
