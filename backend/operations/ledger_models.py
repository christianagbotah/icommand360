"""Tenant-isolated double-entry accounting foundation, with immutable posted lines."""
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


ACCOUNT_TYPES = [
    ("asset", "Asset"), ("liability", "Liability"), ("equity", "Equity"),
    ("revenue", "Revenue"), ("expense", "Expense"),
]


class LedgerAccount(models.Model):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="ledger_accounts")
    code = models.CharField(max_length=24)
    name = models.CharField(max_length=160)
    type = models.CharField(max_length=12, choices=ACCOUNT_TYPES)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="subaccounts")
    posting_allowed = models.BooleanField(default=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organisation", "code"], name="ledger_account_org_code_unique"),
        ]
    def clean(self):
        if self.parent_id:
            if self.parent_id == self.pk:
                raise ValidationError("An account cannot be its own parent")
            if self.parent.organisation_id != self.organisation_id:
                raise ValidationError("Account parent must belong to the same company")
            if self.parent.type != self.type:
                raise ValidationError("Subaccounts must share their parent's account type")
            visited = {self.pk} if self.pk else set()
            ancestor = self.parent
            while ancestor:
                if ancestor.pk in visited:
                    raise ValidationError("Account tree cannot contain a cycle")
                visited.add(ancestor.pk)
                ancestor = ancestor.parent
    def __str__(self):
        return f"{self.code} · {self.name}"


class AccountingPeriod(models.Model):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="accounting_periods")
    month = models.DateField()
    locked_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="locked_ledger_periods")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_ledger_periods")
    class Meta:
        ordering = ["-month"]
        constraints = [models.UniqueConstraint(fields=["organisation", "month"], name="ledger_period_org_month_unique")]
    def clean(self):
        if self.month and self.month.day != 1:
            raise ValidationError("Period month must be the first day of the month")
        if bool(self.locked_at) != bool(self.locked_by_id):
            raise ValidationError("Period lock must record an actor and timestamp together")
    @property
    def status(self):
        return "locked" if self.locked_at else "open"


class JournalEntry(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        REVERSED = "reversed", "Reversed by correcting entry"
        VOID = "void", "Unposted draft cancelled"
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="journals")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="journals")
    period = models.ForeignKey(AccountingPeriod, on_delete=models.PROTECT, related_name="journals")
    reference = models.CharField(max_length=65)
    entry_date = models.DateField()
    description = models.TextField(max_length=1200)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_journal_entries")
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="posted_journal_entries")
    # Every reversing entry links to exactly one original; the original stays immutable.
    reversal_of = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversal_entry")
    class Meta:
        ordering = ["-entry_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["organisation", "reference"], name="journal_org_reference_unique"),
        ]
        indexes = [models.Index(fields=["organisation", "entry_date", "status"])]
    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Journal branch belongs to another company")
        if self.period_id and self.period.organisation_id != self.organisation_id:
            raise ValidationError("Journal period belongs to another company")
        if self.entry_date and self.period_id and self.entry_date.replace(day=1) != self.period.month:
            raise ValidationError("Journal date must fall within its selected accounting period")
        if self.reversal_of_id and (
            self.reversal_of.organisation_id != self.organisation_id or
            self.reversal_of.branch_id != self.branch_id or
            self.reversal_of_id == self.pk
        ):
            raise ValidationError("Reversal must relate to an earlier journal of the same company and branch")
        if self.status in (self.Status.POSTED, self.Status.REVERSED) and (not self.posted_at or not self.posted_by_id):
            raise ValidationError("Posted accounting entries need a posting actor and timestamp")
    def __str__(self):
        return self.reference


class JournalLine(models.Model):
    journal = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="journal_lines")
    line_number = models.PositiveSmallIntegerField()
    memo = models.CharField(max_length=240, blank=True)
    debit = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    credit = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    class Meta:
        ordering = ["line_number", "id"]
        constraints = [
            models.UniqueConstraint(fields=["journal", "line_number"], name="journal_line_number_unique"),
            models.CheckConstraint(condition=(
                (Q(debit__gt=0) & Q(credit=0)) | (Q(credit__gt=0) & Q(debit=0))
            ), name="journal_line_one_sided"),
        ]
    def clean(self):
        if self.journal_id and self.account_id and self.journal.organisation_id != self.account.organisation_id:
            raise ValidationError("Ledger account must belong to the journal's company")
        if self.debit is not None and self.credit is not None and (
            (self.debit > 0 and self.credit != 0) or
            (self.credit > 0 and self.debit != 0) or
            (self.debit <= 0 and self.credit <= 0)
        ):
            raise ValidationError("Each journal line must have one positive debit OR credit")
