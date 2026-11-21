"""Two-person supplier remittance plans, NOT money movement or proof of payment."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class SupplierPaymentPlan(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting independent head-office approval"
        APPROVED = "approved", "Approved instruction (not executed)"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled before execution"
        REQUIRES_REVIEW = "requires_review", "Requires review after supplier credit"
        SETTLED = "settled", "Statement-reconciled and posted to GL"
        PARTIALLY_RETURNED = "partially_returned", "Bank returned part; partially restored supplier liability"
        REVERSED = "reversed", "Bank returned in full; liability restored"

    class Channel(models.TextChoices):
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        MOBILE_MONEY = "mobile_money", "Mobile money"
        OTHER = "other", "Other external payment"

    organisation = models.ForeignKey(
        "operations.Organisation", on_delete=models.PROTECT, related_name="supplier_payment_plans"
    )
    branch = models.ForeignKey(
        "operations.Branch", on_delete=models.PROTECT, related_name="supplier_payment_plans"
    )
    supplier = models.ForeignKey(
        "operations.Supplier", on_delete=models.PROTECT, related_name="payment_plans"
    )
    reference = models.CharField(max_length=90)
    purpose = models.CharField(max_length=500)
    channel = models.CharField(max_length=24, choices=Channel.choices)
    planned_date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_supplier_payment_plans"
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="decided_supplier_payment_plans"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ("-submitted_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("organisation", "reference"),
                name="unique_supplier_payment_plan_ref"
            )
        ]

    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Payment plan branch must belong to the selected company")
        if self.supplier_id and self.supplier.organisation_id != self.organisation_id:
            raise ValidationError("Payment plan supplier must belong to the same company")

    def __str__(self):
        return self.reference


class SupplierPaymentAllocation(models.Model):
    plan = models.ForeignKey(
        SupplierPaymentPlan, on_delete=models.PROTECT, related_name="allocations"
    )
    invoice = models.ForeignKey(
        "operations.SupplierInvoice", on_delete=models.PROTECT,
        related_name="payment_plan_allocations"
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("plan", "invoice"), name="unique_payment_plan_invoice"
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="payment_plan_allocation_positive"
            )
        ]

    def clean(self):
        if self.invoice_id and self.plan_id and (
            self.invoice.organisation_id != self.plan.organisation_id or
            self.invoice.branch_id != self.plan.branch_id or
            self.invoice.supplier_id != self.plan.supplier_id
        ):
            raise ValidationError("Payment plan invoice must belong to the same company, branch and supplier")
        if self.amount is not None and self.amount <= Decimal("0"):
            raise ValidationError("Payment plan amount must be positive")
