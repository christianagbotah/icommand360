"""Individually tagged equipment and immutable handover reconciliation history."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class SiteEquipment(models.Model):
    class Condition(models.TextChoices):
        GOOD = "good", "Good"
        WORN = "worn", "Worn"
        FAULTY = "faulty", "Faulty"
        MISSING = "missing", "Missing"

    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT)
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT)
    site = models.ForeignKey("operations.Site", on_delete=models.PROTECT)
    tag = models.CharField(max_length=60)
    name = models.CharField(max_length=100)
    condition = models.CharField(max_length=10, choices=Condition.choices, default=Condition.GOOD)
    custodian = models.ForeignKey("operations.Employee", on_delete=models.PROTECT)
    registered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    registered_at = models.DateTimeField(default=timezone.now)
    revision = models.PositiveIntegerField(default=1)
    quarantined = models.BooleanField(default=False)
    retired = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["tag", "pk"]
        constraints = [models.UniqueConstraint(fields=["organisation", "tag"],
                                                name="site_equipment_unique_tag")]
        indexes = [models.Index(fields=["branch", "site", "custodian"],
                                name="equipment_scope_holder_idx")]


class EquipmentReconciliation(models.Model):
    class State(models.TextChoices):
        RECEIVER = "pending_receiver", "Awaiting incoming report"
        REVIEW = "pending_review", "Awaiting independent review"
        TRANSFERRED = "transferred", "Transfer recorded"
        EXCEPTION = "exception", "Discrepancy recorded"
        REJECTED = "rejected", "Rejected"

    handover = models.ForeignKey("operations.ShiftHandover", on_delete=models.PROTECT)
    equipment = models.ForeignKey(SiteEquipment, on_delete=models.PROTECT)
    from_holder = models.ForeignKey("operations.Employee", on_delete=models.PROTECT, related_name="+")
    to_holder = models.ForeignKey("operations.Employee", on_delete=models.PROTECT, related_name="+")
    expected_revision = models.PositiveIntegerField()
    expected_condition = models.CharField(max_length=10, choices=SiteEquipment.Condition.choices)
    declared_condition = models.CharField(max_length=10, choices=SiteEquipment.Condition.choices)
    observed_condition = models.CharField(max_length=10, choices=SiteEquipment.Condition.choices, blank=True)
    state = models.CharField(max_length=20, choices=State.choices, default=State.RECEIVER)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(default=timezone.now)
    request_note = models.CharField(max_length=700)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    received_at = models.DateTimeField(null=True, blank=True)
    receiver_note = models.CharField(max_length=700, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=700, blank=True)

    class Meta:
        ordering = ["-requested_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["handover", "equipment"], name="equipment_once_per_handover"),
            models.UniqueConstraint(fields=["equipment"], condition=models.Q(state__in=["pending_receiver", "pending_review"]),
                                    name="equipment_one_pending_transfer"),
        ]


class EquipmentRecovery(models.Model):
    class Kind(models.TextChoices):
        REPAIRED = "repaired", "Repaired"
        FOUND = "found", "Recovered"
        REPLACED = "replaced", "Replaced"

    class State(models.TextChoices):
        PENDING = "pending", "Pending independent review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    equipment = models.ForeignKey(SiteEquipment, on_delete=models.PROTECT, related_name="recovery_requests")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    expected_revision = models.PositiveIntegerField()
    expected_condition = models.CharField(max_length=10, choices=SiteEquipment.Condition.choices)
    expected_holder = models.ForeignKey("operations.Employee", on_delete=models.PROTECT, related_name="+")
    resulting_condition = models.CharField(max_length=10, choices=SiteEquipment.Condition.choices)
    replacement_tag = models.CharField(max_length=60, blank=True)
    replacement_name = models.CharField(max_length=100, blank=True)
    replacement = models.OneToOneField(SiteEquipment, on_delete=models.PROTECT, null=True, blank=True, related_name="replacement_source")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=700)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=700, blank=True)

    class Meta:
        ordering = ["-requested_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["equipment"], condition=models.Q(state="pending"),
                                                name="equipment_one_pending_recovery")]
