"""Scoped responder acceptance and idempotent reassignment escalations."""
from django.db import models
from django.conf import settings
from django.utils import timezone


class ControlRoomAssignmentEscalation(models.Model):
    class Reason(models.TextChoices):
        UNANSWERED = "unanswered", "Responder did not answer before the deadline"
        DECLINED = "declined", "Responder declined the assignment"

    case = models.ForeignKey(
        "operations.ControlRoomCase", on_delete=models.PROTECT,
        related_name="assignment_escalations"
    )
    generation = models.PositiveIntegerField()
    reason = models.CharField(max_length=15, choices=Reason.choices)
    created_at = models.DateTimeField(default=timezone.now)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="acknowledged_response_escalations",
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledgment_note = models.CharField(max_length=700, blank=True)
    hq_due_at = models.DateTimeField(null=True, blank=True)
    hq_escalated_at = models.DateTimeField(null=True, blank=True)
    hq_inbox_recipients = models.PositiveSmallIntegerField(default=0)
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=["case", "generation"],
                                    name="cr_assignment_escalation_unique")
        ]
