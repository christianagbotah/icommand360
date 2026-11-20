"""Supplier issued quantity-correction credit notes: immutable, independently approved AP reduction.

Credit notes in this phase correct invoiced quantity at the approved purchase order unit price.
They do not record physical return, bank refund, VAT or withholding adjustment.
"""
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class SupplierCreditNote(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending independent approval"
        APPROVED = "approved", "Matched and posted to AP"
        REJECTED = "rejected", "Rejected"

    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="supplier_credit_notes")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="supplier_credit_notes")
    supplier = models.ForeignKey("operations.Supplier", on_delete=models.PROTECT, related_name="credit_notes")
    invoice = models.ForeignKey("operations.SupplierInvoice", on_delete=models.PROTECT, related_name="credit_notes")
    supplier_credit_number = models.CharField(max_length=90)
    issued_on = models.DateField()
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_supplier_credits")
    created_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="decided_supplier_credits")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    journal = models.OneToOneField("operations.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="supplier_credit_source")

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=("organisation","supplier","supplier_credit_number"),
                condition=~Q(status="rejected"),
                name="proc_credit_active_number_unique"
            )
        ]

    def clean(self):
        if self.invoice_id and (
            self.invoice.organisation_id != self.organisation_id
            or self.invoice.branch_id != self.branch_id
            or self.invoice.supplier_id != self.supplier_id
        ):
            raise ValidationError("Supplier credit must use its original invoice's company, branch and supplier")
        if self.invoice_id and self.invoice.status != "approved":
            raise ValidationError("Only approved and accrued supplier invoices can receive credit notes")
        if self.issued_on and self.invoice_id and self.issued_on < self.invoice.invoice_date:
            raise ValidationError("Supplier credit date cannot precede its original invoice")


class SupplierCreditLine(models.Model):
    note = models.ForeignKey(SupplierCreditNote, on_delete=models.PROTECT, related_name="lines")
    invoice_line = models.ForeignKey("operations.SupplierInvoiceLine", on_delete=models.PROTECT, related_name="credit_lines")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    # Set once by a verified finance officer during posting, never client supplied.
    posted_amount = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        ordering = ("invoice_line_id",)
        constraints = [
            models.UniqueConstraint(fields=("note","invoice_line"), name="proc_credit_line_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="proc_credit_quantity_positive"),
            models.CheckConstraint(condition=Q(posted_amount__gte=0), name="proc_credit_amount_nonnegative")
        ]

    def clean(self):
        if self.note_id and self.invoice_line_id and self.note.invoice_id != self.invoice_line.invoice_id:
            raise ValidationError("Credit line must reference a line on the original invoice")
        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError("Credited quantity must be positive")
