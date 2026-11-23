"""Persistent patrol alerts and independently reviewable supervisor decisions."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class PatrolException(models.Model):
    class Kind(models.TextChoices):
        MISSED = "missed_round", "Patrol not started"
        INCOMPLETE = "incomplete_round", "Patrol unfinished"
        CHECKPOINT = "checkpoint_flag", "Officer checkpoint observation"

    class Status(models.TextChoices):
        OPEN = "open", "Needs supervisor attention"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        RESOLVED = "resolved", "Resolved"

    source_key = models.CharField(max_length=110, unique=True)
    round = models.ForeignKey("operations.PatrolRound", on_delete=models.PROTECT, related_name="exceptions")
    visit = models.ForeignKey("operations.PatrolVisit", on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=25, choices=Kind.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN, db_index=True)
    description = models.CharField(max_length=700)
    opened_at = models.DateTimeField(default=timezone.now, db_index=True)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="patrol_exceptions_acknowledged")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="patrol_exceptions_resolved")
    resolved_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=700, blank=True)
    incident = models.OneToOneField("operations.Incident", on_delete=models.PROTECT, null=True, blank=True, related_name="patrol_exception")
    escalated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="patrol_exceptions_escalated")
    escalated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-opened_at", "-id"]
        indexes = [
            models.Index(fields=["status", "opened_at"], name="patrol_exc_status_dt"),
        ]

    def clean(self):
        if self.visit_id and (
            self.visit.round_id != self.round_id or self.kind != self.Kind.CHECKPOINT
            or not self.visit.needs_attention
        ):
            raise ValidationError("Checkpoint exception must reference a flagged visit of the same patrol.")
        if self.kind == self.Kind.CHECKPOINT and not self.visit_id:
            raise ValidationError("Checkpoint alert must reference a visit.")
        if self.incident_id and (
            self.incident.organisation_id != self.round.route.organisation_id
            or self.incident.branch_id != self.round.route.branch_id
            or self.incident.site_id != self.round.route.site_id
        ):
            raise ValidationError("Escalated incident must belong to this patrol's site, branch and company.")
