"""Persistent command-room SLA policy, threshold breaches, and in-app notifications.

This is an internal dashboard facility, never SMS, push or external dispatch.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class ControlRoomSlaPolicy(models.Model):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT)
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT)
    severity = models.CharField(max_length=20, choices=[
        ("critical", "Critical"), ("high", "High"),
        ("medium", "Medium"), ("low", "Low"),
    ])
    acknowledge_minutes = models.PositiveSmallIntegerField()
    response_minutes = models.PositiveSmallIntegerField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organisation", "branch", "severity"],
                                    name="cr_sla_one_severity_per_branch")
        ]

    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("SLA policy branch belongs to another organisation.")
        if not (1 <= self.acknowledge_minutes <= 1440):
            raise ValidationError("Acknowledgment target must be between 1 and 1440 minutes.")
        if not (self.acknowledge_minutes <= self.response_minutes <= 2880):
            raise ValidationError("Response target must follow acknowledgment and be within 2880 minutes.")


class ControlRoomAlert(models.Model):
    class Kind(models.TextChoices):
        ACK = "ack_overdue", "Acknowledgment overdue"
        RESPONSE = "response_overdue", "Response not started by deadline"

    case = models.ForeignKey("operations.ControlRoomCase", on_delete=models.PROTECT,
                             related_name="sla_alerts")
    kind = models.CharField(max_length=25, choices=Kind.choices)
    due_at = models.DateTimeField()
    opened_at = models.DateTimeField(default=timezone.now)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                        null=True, blank=True, related_name="command_alert_acknowledgements")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-opened_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=["case", "kind"], name="cr_sla_alert_unique_per_case")
        ]


class ControlRoomInboxMessage(models.Model):
    case = models.ForeignKey("operations.ControlRoomCase", on_delete=models.PROTECT,
                             related_name="inbox_messages")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                  related_name="control_room_inbox")
    event_key = models.CharField(max_length=64)
    body = models.CharField(max_length=400)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=["case", "recipient", "event_key"],
                                    name="cr_inbox_message_once")
        ]
