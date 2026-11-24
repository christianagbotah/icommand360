"""Scoped responder acceptance and idempotent reassignment escalations."""
from django.db import models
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
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=["case", "generation"],
                                    name="cr_assignment_escalation_unique")
        ]
