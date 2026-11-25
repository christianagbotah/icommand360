"""Immutable request and reviewer identity for attendance adjustments.

The original self-reported check-in remains in the AuditEvent ledger even
when a reviewer approves a corrected attendance state. A pending request
records the original values to prevent stale approvals overwriting new facts.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from .models import ShiftAssignment, TimeStamped


class AttendanceCorrection(TimeStamped):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending supervisor review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    assignment = models.ForeignKey(ShiftAssignment, on_delete=models.PROTECT, related_name="corrections")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="attendance_corrections_requested",
    )
    reason = models.CharField(max_length=700)
    proposed_attendance = models.CharField(
        max_length=20, choices=ShiftAssignment.Attendance.choices,
    )
    proposed_check_in = models.DateTimeField(blank=True, null=True)
    proposed_check_out = models.DateTimeField(blank=True, null=True)
    original_attendance = models.CharField(
        max_length=20, choices=ShiftAssignment.Attendance.choices,
    )
    original_check_in = models.DateTimeField(blank=True, null=True)
    original_check_out = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="attendance_corrections_reviewed",
    )
    reviewed_at = models.DateTimeField(blank=True, null=True)
    review_note = models.CharField(max_length=700, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["assignment"],
                condition=models.Q(status="pending"),
                name="one_pending_attendance_correction",
            ),
        ]

    def clean(self):
        if self.assignment_id and self.requested_by_id:
            if self.assignment.employee.user_id != self.requested_by_id:
                raise ValidationError("Only the assigned officer may request correction")
        if self.status != self.Status.PENDING and not (
            self.reviewed_by_id and self.reviewed_at and len(self.review_note.strip()) >= 10
        ):
            raise ValidationError("A completed correction requires an independent review")
        if self.reviewed_by_id and self.reviewed_by_id in (
            self.requested_by_id,
            self.assignment.employee.user_id if self.assignment_id else None,
        ):
            raise ValidationError("An officer cannot approve their own attendance correction")
