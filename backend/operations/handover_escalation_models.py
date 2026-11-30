"""Independent review of a handover's existing unresolved incident."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class HandoverEscalation(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "Pending independent review"
        APPROVED = "approved", "Approved for internal coordination"
        REJECTED = "rejected", "Rejected"

    handover = models.ForeignKey("operations.ShiftHandover", on_delete=models.PROTECT,
                                 related_name="control_room_escalations")
    incident = models.ForeignKey("operations.Incident", on_delete=models.PROTECT)
    case = models.ForeignKey("operations.ControlRoomCase", on_delete=models.PROTECT,
                             null=True, blank=True, related_name="handover_escalations")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                     related_name="handover_escalation_requests")
    reason = models.CharField(max_length=700)
    created_at = models.DateTimeField(default=timezone.now)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                    null=True, blank=True, related_name="handover_escalation_reviews")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=700, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["handover", "incident"],
                                    name="handover_escalation_once_per_incident"),
        ]
        indexes = [models.Index(fields=["state", "created_at"], name="handover_escalation_queue_idx")]
