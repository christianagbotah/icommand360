from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        abstract = True


class Organisation(TimeStamped):
    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    registration_number = models.CharField(max_length=100, blank=True)
    def __str__(self): return self.name


class Region(TimeStamped):
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="regions")
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "code"], name="region_org_code_unique")]
    def __str__(self): return self.name


class AccessGrant(TimeStamped):
    class Role(models.TextChoices):
        EXECUTIVE = "executive", "Executive"
        ADMIN = "admin", "Administrator"
        HR = "hr", "HR manager"
        FINANCE = "finance", "Finance"
        OPERATIONS = "operations", "Operations"
        SUPERVISOR = "supervisor", "Supervisor"
        GUARD = "guard", "Security officer"
        CLIENT = "client", "Client"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cedar_grants")
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="access_grants")
    role = models.CharField(max_length=30, choices=Role.choices)
    # Regional and client-level grants are intentionally NOT given broad management access.
    region = models.ForeignKey(Region, on_delete=models.CASCADE, null=True, blank=True)
    client = models.ForeignKey("Client", on_delete=models.CASCADE, null=True, blank=True)
    site = models.ForeignKey("Site", on_delete=models.CASCADE, null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "organisation", "role", "region", "client", "site"], name="grant_scope_unique")]
    def clean(self):
        if self.region_id and self.region.organisation_id != self.organisation_id:
            raise ValidationError("Grant region must belong to the organisation")
        if self.client_id and self.client.organisation_id != self.organisation_id:
            raise ValidationError("Grant client must belong to the organisation")
        if self.site_id and self.site.organisation_id != self.organisation_id:
            raise ValidationError("Grant site must belong to the organisation")


class Client(TimeStamped):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        PROSPECT = "prospect", "Prospect"
        INACTIVE = "inactive", "Inactive"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="clients")
    name = models.CharField(max_length=200)
    industry = models.CharField(max_length=100, blank=True)
    contact_person = models.CharField(max_length=160, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=50, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROSPECT)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "name"], name="unique_client_org_name")]
    def __str__(self): return self.name


class Site(TimeStamped):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="sites")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="sites")
    region = models.ForeignKey(Region, on_delete=models.PROTECT, related_name="sites")
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    required_headcount = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "code"], name="unique_site_org_code")]
    def clean(self):
        if self.client_id and self.client.organisation_id != self.organisation_id:
            raise ValidationError("Site client belongs to a different organisation")
        if self.region_id and self.region.organisation_id != self.organisation_id:
            raise ValidationError("Site region belongs to a different organisation")
    def __str__(self): return f"{self.name} — {self.client.name}"


class Contract(TimeStamped):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"
        TERMINATED = "terminated", "Terminated"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="contracts")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="contracts")
    contract_number = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    signed_on = models.DateField(null=True, blank=True)
    starts_on = models.DateField()
    ends_on = models.DateField()
    notice_days = models.PositiveIntegerField(default=60)
    status = models.CharField(max_length=25, choices=Status.choices, default=Status.DRAFT)
    currency = models.CharField(max_length=3, default="GHS")
    monthly_value = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "contract_number"], name="unique_contract_number")]
    def clean(self):
        if self.client_id and self.client.organisation_id != self.organisation_id:
            raise ValidationError("Contract client belongs to a different organisation")
        if self.ends_on and self.starts_on and self.ends_on < self.starts_on:
            raise ValidationError("Contract end must not precede start")
    @property
    def renewal_alert_date(self):
        return self.ends_on - timezone.timedelta(days=self.notice_days)


class Employee(TimeStamped):
    class Role(models.TextChoices):
        GUARD = "guard", "Security officer"
        SUPERVISOR = "supervisor", "Field supervisor"
        CONTROL = "control_room", "Control room"
        ADMIN = "administration", "Administration"
        MANAGEMENT = "management", "Management"
        TECHNICIAN = "technician", "Technician"
        OTHER = "other", "Other"
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        LEAVE = "leave", "On leave"
        SUSPENDED = "suspended", "Suspended"
        EXITED = "exited", "Exited"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT, related_name="employees")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="cedar_employee")
    employee_number = models.CharField(max_length=40)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    role = models.CharField(max_length=30, choices=Role.choices, default=Role.GUARD)
    region = models.ForeignKey(Region, on_delete=models.PROTECT, null=True, blank=True)
    supervisor = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="direct_reports")
    employed_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "employee_number"], name="unique_employee_number")]
    def clean(self):
        if self.region_id and self.region.organisation_id != self.organisation_id:
            raise ValidationError("Employee region belongs to a different organisation")
        if self.supervisor_id and self.supervisor.organisation_id != self.organisation_id:
            raise ValidationError("Supervisor belongs to a different organisation")
    @property
    def full_name(self): return f"{self.first_name} {self.last_name}".strip()
    def __str__(self): return f"{self.employee_number} {self.full_name}"


class Deployment(TimeStamped):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ENDED = "ended", "Ended"
        SCHEDULED = "scheduled", "Scheduled"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="deployments")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="deployments")
    contract = models.ForeignKey(Contract, on_delete=models.PROTECT, null=True, blank=True)
    supervisor = models.ForeignKey(Employee, on_delete=models.PROTECT, null=True, blank=True, related_name="supervised_deployments")
    starts_on = models.DateField()
    ends_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)
    monthly_bill_rate = models.DecimalField(max_digits=13, decimal_places=2, null=True, blank=True)
    class Meta:
        indexes = [models.Index(fields=["organisation", "status"]), models.Index(fields=["site", "status"])]
    def clean(self):
        if self.site_id and self.site.organisation_id != self.organisation_id:
            raise ValidationError("Deployment site belongs to a different organisation")
        if self.employee_id and self.employee.organisation_id != self.organisation_id:
            raise ValidationError("Deployment employee belongs to a different organisation")
        if self.supervisor_id and self.supervisor.organisation_id != self.organisation_id:
            raise ValidationError("Deployment supervisor belongs to a different organisation")
        if self.contract_id and (self.contract.organisation_id != self.organisation_id or self.contract.client_id != self.site.client_id):
            raise ValidationError("Deployment contract must match the site client")
        if self.ends_on and self.starts_on and self.ends_on < self.starts_on:
            raise ValidationError("Deployment end must not precede start")


class Shift(TimeStamped):
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="shifts")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    supervisor = models.ForeignKey(Employee, on_delete=models.PROTECT, null=True, blank=True)
    notes = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["site", "starts_at"], name="unique_shift_start_site")]
    def clean(self):
        if self.site_id and self.site.organisation_id != self.organisation_id:
            raise ValidationError("Shift site belongs to a different organisation")
        if self.supervisor_id and self.supervisor.organisation_id != self.organisation_id:
            raise ValidationError("Shift supervisor belongs to a different organisation")
        if self.ends_at and self.starts_at and self.ends_at <= self.starts_at:
            raise ValidationError("Shift end must follow start")


class ShiftAssignment(TimeStamped):
    class Attendance(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"
        LATE = "late", "Late"
    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="assignments")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="shift_assignments")
    attendance = models.CharField(max_length=20, choices=Attendance.choices, default=Attendance.SCHEDULED)
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["shift", "employee"], name="unique_assignment")]
    def clean(self):
        if self.shift_id and self.employee_id and self.shift.organisation_id != self.employee.organisation_id:
            raise ValidationError("Assignment employee belongs to a different organisation")
        if self.check_in and self.check_out and self.check_out <= self.check_in:
            raise ValidationError("Check-out must follow check-in")


class Incident(TimeStamped):
    class Severity(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        INVESTIGATING = "investigating", "Investigating"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="incidents")
    reference = models.CharField(max_length=60)
    title = models.CharField(max_length=220)
    description = models.TextField()
    occurred_at = models.DateTimeField()
    severity = models.CharField(max_length=20, choices=Severity.choices, default=Severity.MEDIUM)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    reported_by = models.ForeignKey(Employee, null=True, blank=True, on_delete=models.SET_NULL)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "reference"], name="unique_incident_reference")]
    def clean(self):
        if self.site_id and self.site.organisation_id != self.organisation_id:
            raise ValidationError("Incident site belongs to a different organisation")
        if self.reported_by_id and self.reported_by.organisation_id != self.organisation_id:
            raise ValidationError("Reporter belongs to a different organisation")


class Invoice(TimeStamped):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        PART_PAID = "part_paid", "Part-paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="invoices")
    contract = models.ForeignKey(Contract, on_delete=models.PROTECT, null=True, blank=True)
    number = models.CharField(max_length=60)
    issued_on = models.DateField()
    due_on = models.DateField()
    currency = models.CharField(max_length=3, default="GHS")
    subtotal = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    tax = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    total = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "number"], name="unique_invoice_number")]
    def clean(self):
        if self.client_id and self.client.organisation_id != self.organisation_id:
            raise ValidationError("Invoice client belongs to a different organisation")
        if self.contract_id and (self.contract.organisation_id != self.organisation_id or self.contract.client_id != self.client_id):
            raise ValidationError("Invoice contract belongs to a different client")
        if self.subtotal is not None and self.tax is not None and self.total is not None and self.total != self.subtotal + self.tax:
            raise ValidationError("Invoice total must equal subtotal plus tax")


class Payment(TimeStamped):
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    reference = models.CharField(max_length=120)
    received_on = models.DateField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "reference"], name="unique_payment_ref")]
    def clean(self):
        if self.invoice_id and self.invoice.organisation_id != self.organisation_id:
            raise ValidationError("Payment invoice belongs to a different organisation")
        if self.amount is not None and self.amount <= Decimal("0"):
            raise ValidationError("Payment must be positive")


class PayrollRun(TimeStamped):
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    period_month = models.DateField()
    status = models.CharField(max_length=20, choices=[("draft", "Draft"), ("reviewed", "Reviewed"), ("approved", "Approved"), ("paid", "Paid")], default="draft")
    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation", "period_month"], name="unique_payroll_period")]


class Payslip(TimeStamped):
    payroll_run = models.ForeignKey(PayrollRun, on_delete=models.PROTECT, related_name="payslips")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payslips")
    basic = models.DecimalField(max_digits=13, decimal_places=2, default=Decimal("0"))
    allowances = models.DecimalField(max_digits=13, decimal_places=2, default=Decimal("0"))
    deductions = models.DecimalField(max_digits=13, decimal_places=2, default=Decimal("0"))
    net_pay = models.DecimalField(max_digits=13, decimal_places=2, default=Decimal("0"))
    class Meta:
        constraints = [models.UniqueConstraint(fields=["payroll_run", "employee"], name="unique_payslip_period_employee")]
    def clean(self):
        if self.payroll_run_id and self.employee_id and self.payroll_run.organisation_id != self.employee.organisation_id:
            raise ValidationError("Payslip employee belongs to a different organisation")
        if self.net_pay != self.basic + self.allowances - self.deductions:
            raise ValidationError("Payslip arithmetic does not balance")


class AuditEvent(models.Model):
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    action = models.CharField(max_length=50)
    resource = models.CharField(max_length=100)
    resource_id = models.CharField(max_length=80)
    changes = models.JSONField(default=dict)
    class Meta:
        ordering = ["-occurred_at"]

# Organisation-branded multi-company identity, imported for Django model registry.
from .branding import OrganisationBranding  # noqa: E402
