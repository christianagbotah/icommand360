"""Controlled branch operating budgets and auditable approval commitments.

These are operational expenditure approvals, NOT bookkeeping ledger postings or bank payouts.
"""
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


CATEGORIES=[
    ("field_operations","Field operations"),("transport","Transport & fuel"),
    ("uniforms","Uniforms & protective gear"),("equipment","Equipment"),
    ("training","Training & certifications"),("office","Office expenses"),
    ("maintenance","Maintenance"),("other","Other approved expenses"),
]


class BranchBudget(models.Model):
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT,related_name="operating_budgets")
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT,related_name="operating_budgets")
    category=models.CharField(max_length=30,choices=CATEGORIES)
    period_month=models.DateField()
    ceiling=models.DecimalField(max_digits=15,decimal_places=2)
    active=models.BooleanField(default=True)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="created_operating_budgets")
    updated_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="updated_operating_budgets")
    created_at=models.DateTimeField(default=timezone.now)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        ordering=["-period_month","branch__name","category"]
        constraints=[
            models.UniqueConstraint(fields=["organisation","branch","category","period_month"],name="branch_budget_category_month_unique"),
            models.CheckConstraint(condition=Q(ceiling__gte=Decimal("0.01")),name="branch_budget_ceiling_positive"),
        ]
        indexes=[models.Index(fields=["organisation","period_month"])]
    def clean(self):
        if self.branch_id and self.branch.organisation_id!=self.organisation_id:
            raise ValidationError("Budget branch does not belong to the selected company")
        if self.period_month and self.period_month.day!=1:
            raise ValidationError("Budget period must be the first day of a calendar month")
        if self.ceiling is not None and self.ceiling<=Decimal("0"):
            raise ValidationError("Budget ceiling must be positive")
    def __str__(self):
        return f"{self.branch} / {self.category} / {self.period_month}"


class ExpenseRequest(models.Model):
    class Status(models.TextChoices):
        PENDING="pending","Pending head-office decision"
        APPROVED="approved","Approved allocation"
        REJECTED="rejected","Rejected"
        CANCELLED="cancelled","Cancelled"
        SETTLED="settled","Externally settled"
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT,related_name="expense_requests")
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT,related_name="expense_requests")
    budget=models.ForeignKey(BranchBudget,on_delete=models.PROTECT,related_name="expense_requests")
    amount=models.DecimalField(max_digits=15,decimal_places=2)
    vendor=models.CharField(max_length=180)
    purpose=models.TextField(max_length=1200)
    document_reference=models.CharField(max_length=120,blank=True)
    status=models.CharField(max_length=20,choices=Status.choices,default=Status.PENDING)
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="requested_branch_expenses")
    requested_at=models.DateTimeField(default=timezone.now)
    decided_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="decided_branch_expenses")
    decided_at=models.DateTimeField(null=True,blank=True)
    decision_note=models.TextField(max_length=1200,blank=True)
    # This reference records a disbursement made outside iCommand360, not an in-app payout.
    settled_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="settled_branch_expenses")
    settled_at=models.DateTimeField(null=True,blank=True)
    external_payment_reference=models.CharField(max_length=120,blank=True)
    class Meta:
        ordering=["-requested_at","-id"]
        indexes=[models.Index(fields=["organisation","status","branch"])]
        constraints=[
            models.CheckConstraint(condition=Q(amount__gt=0),name="branch_expense_amount_positive"),
            models.UniqueConstraint(fields=["organisation","external_payment_reference"],
                condition=~Q(external_payment_reference=""),name="unique_external_expense_payment_ref"),
        ]
    def clean(self):
        if self.branch_id and self.branch.organisation_id!=self.organisation_id:
            raise ValidationError("Expense branch belongs to a different company")
        if self.budget_id and (self.budget.organisation_id!=self.organisation_id or self.budget.branch_id!=self.branch_id):
            raise ValidationError("Expense must reference a budget for the same company and branch")
        if self.amount is not None and self.amount<=Decimal("0"):
            raise ValidationError("Expense amount must be positive")
        if self.status==self.Status.SETTLED and (not self.external_payment_reference or not self.settled_at):
            raise ValidationError("Settled expense requires external payment proof")
