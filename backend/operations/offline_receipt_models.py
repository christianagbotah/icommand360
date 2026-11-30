"""Delayed self-reports, separate from authoritative online duty and patrol records."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class OfflineDutyReceipt(models.Model):
    event_id = models.UUIDField(unique=True, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT)
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, null=True, blank=True)
    site = models.ForeignKey("operations.Site", on_delete=models.PROTECT)
    officer = models.ForeignKey("operations.Employee", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12)
    target_id = models.PositiveBigIntegerField()
    action = models.CharField(max_length=24)
    claimed_at = models.DateTimeField()
    received_at = models.DateTimeField(default=timezone.now)
    initial_snapshot = models.JSONField(default=dict)
    received_snapshot = models.JSONField(default=dict)
    conflict = models.BooleanField(default=False)
    state = models.CharField(max_length=16, default="pending", choices=[
        ("pending","Pending review"),("acknowledged","Report acknowledged"),("rejected","Report rejected"),
    ])
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=700, blank=True)

    class Meta:
        ordering = ["-received_at","-pk"]
        indexes = [models.Index(fields=["organisation","branch","state"], name="offline_duty_review_idx")]
