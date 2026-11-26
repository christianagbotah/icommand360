"""Internal handover reminder; never an attendance or custody decision."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class HandoverReminder(models.Model):
    class Stage(models.TextChoices):
        RECEIVER = "pending_receiver", "Incoming acknowledgment overdue"
        SUPERVISOR = "pending_supervisor", "Independent review overdue"

    handover = models.ForeignKey("operations.ShiftHandover", on_delete=models.PROTECT,
                                 related_name="followup_reminders")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                  related_name="handover_reminders")
    stage = models.CharField(max_length=22, choices=Stage.choices)
    due_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["handover", "recipient", "stage"],
                                    name="handover_reminder_once_per_stage"),
        ]
        indexes = [
            models.Index(fields=["recipient", "read_at", "-created_at"],
                         name="handover_reminder_inbox_idx"),
        ]
