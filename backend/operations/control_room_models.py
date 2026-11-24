"""Control-room response workflow for already-recorded security incidents.

Digital assignment and dispatch coordination only. No external agency notification.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class ControlRoomCase(models.Model):
    class State(models.TextChoices):
        QUEUED = "queued", "Awaiting acknowledgement"
        ACKNOWLEDGED = "acknowledged", "Acknowledged by control room"
        ASSIGNED = "assigned", "Response officer assigned"
        RESPONDING = "responding", "Response underway"
        CONTAINED = "contained", "Situation contained"
        CLOSED = "closed", "Control room case closed"

    incident = models.OneToOneField(
        "operations.Incident", on_delete=models.PROTECT, related_name="control_room_case"
    )
    state = models.CharField(max_length=20, choices=State.choices, default=State.QUEUED, db_index=True)
    assigned_to = models.ForeignKey(
        "operations.Employee", on_delete=models.PROTECT, null=True, blank=True,
        related_name="control_room_cases"
    )
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="opened_command_cases"
    )
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="acknowledged_command_cases"
    )
    opened_at = models.DateTimeField(default=timezone.now)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    responding_at = models.DateTimeField(null=True, blank=True)
    contained_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    assignment_generation = models.PositiveIntegerField(default=0)
    assignment_status = models.CharField(max_length=15, choices=[
        ("unassigned", "No assigned responder"),
        ("pending", "Awaiting responder acceptance"),
        ("accepted", "Accepted by responder"),
        ("declined", "Declined by responder"),
        ("overdue", "No answer by deadline"),
    ], default="unassigned")
    assignment_sent_at = models.DateTimeField(null=True, blank=True)
    assignment_due_at = models.DateTimeField(null=True, blank=True)
    assignment_responded_at = models.DateTimeField(null=True, blank=True)
    ack_due_at = models.DateTimeField(null=True, blank=True)
    response_due_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-opened_at", "-id")
        indexes = [
            models.Index(fields=["state", "opened_at"], name="cr_case_state_open")
        ]

    def clean(self):
        if self.incident_id and (
            not self.incident.branch_id or self.incident.site.branch_id != self.incident.branch_id
        ):
            raise ValidationError("A control-room case requires a branch-linked incident and site.")
        if self.assigned_to_id and (
            self.assigned_to.organisation_id != self.incident.organisation_id
            or self.assigned_to.branch_id != self.incident.branch_id
            or self.assigned_to.status != "active"
            or self.assigned_to.role not in ("control_room", "supervisor")
        ):
            raise ValidationError("Assigned responder must be an active branch control-room operator or supervisor.")


class ControlRoomEvent(models.Model):
    case = models.ForeignKey(
        ControlRoomCase, on_delete=models.PROTECT, related_name="events"
    )
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=24)
    note = models.CharField(max_length=1000)
    recorded_at = models.DateTimeField(default=timezone.now, db_index=True)
    assigned_to = models.ForeignKey(
        "operations.Employee", on_delete=models.PROTECT, null=True, blank=True
    )

    class Meta:
        ordering = ("recorded_at", "id")
        indexes = [models.Index(fields=["case", "recorded_at"], name="cr_event_case_date")]

    def clean(self):
        if self.assigned_to_id and self.case_id and (
            self.assigned_to.organisation_id != self.case.incident.organisation_id
            or self.assigned_to.branch_id != self.case.incident.branch_id
        ):
            raise ValidationError("Control-room timeline assignment cannot cross company or branch.")
