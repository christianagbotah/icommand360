"""Audited purchasing, physical receiving, and matched supplier invoices.

Procurement invoices post accrued payables only after three-way verification.
Money never leaves the application through this workflow.
"""
from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

PENNY = Decimal("0.01")


class Supplier(models.Model):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="suppliers")
    code = models.CharField(max_length=35)
    name = models.CharField(max_length=180)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=45, blank=True)
    address = models.TextField(max_length=350, blank=True)
    tax_reference = models.CharField(max_length=70, blank=True)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_procurement_suppliers")
    created_at = models.DateTimeField(default=timezone.now)
    class Meta:
        ordering = ("name",)
        constraints = [models.UniqueConstraint(fields=("organisation", "code"), name="proc_supplier_code_org_unique")]
    def __str__(self):
        return self.name


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting HQ approval"
        APPROVED = "approved", "Approved for fulfilment"
        CLOSED = "closed", "Fulfilment closed, unused budget released"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="purchase_orders")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="purchase_orders")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    # Nullable for pre-budget legacy purchase orders and companies without
    # configured spending ceilings. All new POs for budget-enabled branches
    # must nominate the current-month budget.
    budget = models.ForeignKey("operations.BranchBudget", null=True, blank=True,
        on_delete=models.PROTECT, related_name="purchase_orders")
    budget_committed = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    budget_released = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="closed_purchase_orders"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    number = models.CharField(max_length=65)
    purpose = models.TextField(max_length=800)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_purchase_orders")
    created_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="decided_purchase_orders")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("organisation","number"), name="proc_po_number_org_unique"),
            models.CheckConstraint(condition=Q(budget_released__gte=0), name="proc_po_release_nonnegative"),
            models.CheckConstraint(condition=Q(budget_released__lte=models.F("budget_committed")),
                name="proc_po_release_within_original"),
        ]
    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Purchase order branch belongs to a different company")
        if self.supplier_id and self.supplier.organisation_id != self.organisation_id:
            raise ValidationError("Supplier belongs to a different company")
        if self.budget_id and (
            self.budget.organisation_id != self.organisation_id or
            self.budget.branch_id != self.branch_id
        ):
            raise ValidationError("Purchase budget must belong to the same company and operating branch")
        if self.budget_committed is not None and self.budget_committed < 0:
            raise ValidationError("Budget commitment cannot be negative")
        if self.budget_released is not None and (
            self.budget_released < 0 or self.budget_released > self.budget_committed
        ):
            raise ValidationError("Released budget must remain between zero and original commitment")


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="lines")
    line_number = models.PositiveSmallIntegerField()
    description = models.CharField(max_length=220)
    unit = models.CharField(max_length=24, default="unit")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=15, decimal_places=2)
    debit_account = models.ForeignKey("operations.LedgerAccount", on_delete=models.PROTECT, related_name="procurement_order_lines")
    class Meta:
        ordering = ("line_number",)
        constraints = [
            models.UniqueConstraint(fields=("order","line_number"), name="proc_po_line_number_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0),name="proc_po_quantity_positive"),
            models.CheckConstraint(condition=Q(unit_price__gt=0),name="proc_po_unit_price_positive"),
        ]
    def clean(self):
        if self.debit_account_id and (
            self.debit_account.organisation_id != self.order.organisation_id or
            self.debit_account.type not in ("expense","asset") or
            not self.debit_account.active or not self.debit_account.posting_allowed
        ):
            raise ValidationError("PO line needs an active same-company asset or expense account")
    @property
    def total(self):
        return (self.quantity * self.unit_price).quantize(PENNY,rounding=ROUND_HALF_UP)


class GoodsReceipt(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting independent verification"
        VERIFIED = "verified", "Verified receipt"
        REJECTED = "rejected", "Rejected receipt"
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="goods_receipts")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="goods_receipts")
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="receipts")
    number = models.CharField(max_length=65)
    received_on = models.DateField()
    notes = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_goods_receipts")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="verified_goods_receipts")
    verified_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    class Meta:
        ordering = ("-created_at","-pk")
        constraints = [models.UniqueConstraint(fields=("organisation","number"),name="proc_receipt_number_org_unique")]
    def clean(self):
        if self.order_id and (
            self.order.organisation_id != self.organisation_id or self.order.branch_id != self.branch_id
        ):
            raise ValidationError("Receipt must belong to the same company and branch as its order")


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="lines")
    order_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("receipt","order_line"),name="proc_receipt_order_line_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0),name="proc_receipt_quantity_positive"),
        ]
    def clean(self):
        if self.receipt_id and self.order_line_id and self.receipt.order_id != self.order_line.order_id:
            raise ValidationError("Receipt line must come from its purchase order")


class SupplierInvoice(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting three-way match"
        APPROVED = "approved", "Matched and posted to AP"
        REJECTED = "rejected", "Rejected"
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="supplier_invoices")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="supplier_invoices")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="invoices")
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="supplier_invoices")
    supplier_invoice_number = models.CharField(max_length=90)
    invoice_date = models.DateField()
    due_date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_supplier_invoices")
    created_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="decided_supplier_invoices")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    journal = models.OneToOneField("operations.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="supplier_invoice_source")
    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("organisation","supplier","supplier_invoice_number"),
                condition=~Q(status="rejected"),name="proc_supplier_invoice_active_unique"
            )
        ]
    def clean(self):
        if self.order_id and (self.order.organisation_id!=self.organisation_id or
                              self.order.branch_id!=self.branch_id or self.order.supplier_id!=self.supplier_id):
            raise ValidationError("Invoice must belong to the purchase order's supplier and branch")
        if self.invoice_date and self.due_date and self.due_date < self.invoice_date:
            raise ValidationError("Invoice due date cannot precede its date")


class SupplierInvoiceLine(models.Model):
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="lines")
    order_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="invoice_lines")
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("invoice","order_line"),name="proc_invoice_order_line_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0),name="proc_invoice_quantity_positive"),
        ]
    def clean(self):
        if self.invoice_id and self.order_line_id and self.invoice.order_id != self.order_line.order_id:
            raise ValidationError("Invoice line must belong to its purchase order")
    @property
    def total(self):
        return (self.quantity*self.order_line.unit_price).quantize(PENNY,rounding=ROUND_HALF_UP)
