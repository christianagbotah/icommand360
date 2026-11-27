"""Three-party shift continuity record; not GPS, asset ledger or incident closure."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from .models import TimeStamped


class ShiftHandover(TimeStamped):
    class Status(models.TextChoices):
        PENDING_RECEIVER = "pending_receiver", "Awaiting incoming officer"
        PENDING_SUPERVISOR = "pending_supervisor", "Awaiting independent supervisor"
        APPROVED = "approved", "Supervisor approved"
        REJECTED = "rejected", "Rejected"

    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT)
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="shift_handovers")
    site = models.ForeignKey("operations.Site", on_delete=models.PROTECT, related_name="shift_handovers")
    outgoing = models.ForeignKey("operations.ShiftAssignment", on_delete=models.PROTECT, related_name="handovers_out")
    incoming = models.ForeignKey("operations.ShiftAssignment", on_delete=models.PROTECT, related_name="handovers_in")
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="handovers_initiated")
    receiver = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="handovers_acknowledged")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="handovers_reviewed")
    outgoing_summary = models.TextField()
    incident_notes = models.TextField(blank=True)
    incident_snapshot = models.JSONField(default=list, blank=True)
    equipment_manifest = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=22, choices=Status.choices, default=Status.PENDING_RECEIVER)
    receiver_note = models.CharField(max_length=700, blank=True)
    supervisor_note = models.CharField(max_length=700, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    # Immutable per-submission policy snapshot, not attendance verification.
    # Null values mean a pre-policy record using historic 30m/120m defaults.
    receiver_followup_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    supervisor_followup_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    receiver_followup_due_at = models.DateTimeField(null=True, blank=True)
    supervisor_followup_due_at = models.DateTimeField(null=True, blank=True)
    client_submission_id = models.UUIDField(null=True, blank=True, editable=False)
    followup_policy_source = models.CharField(max_length=20, default="legacy_default", db_default="legacy_default")

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["initiated_by", "client_submission_id"],
                condition=models.Q(client_submission_id__isnull=False),
                name="handover_client_submission_once"),
            models.CheckConstraint(condition=~models.Q(outgoing=models.F("incoming")), name="handover_distinct_assignments"),
            models.UniqueConstraint(
                fields=["outgoing"],
                condition=models.Q(status__in=["pending_receiver", "pending_supervisor"]),
                name="one_open_handover_per_outgoing",
            ),
        ]
        indexes = [models.Index(fields=["branch", "status", "-created_at"], name="handover_branch_queue_idx")]

    def clean(self):
        if self.branch_id and self.organisation_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Handover branch belongs to a different company.")
        if self.site_id and (self.site.organisation_id != self.organisation_id or self.site.branch_id != self.branch_id):
            raise ValidationError("Handover site must belong to the selected branch.")
        for field in ("outgoing", "incoming"):
            assignment = getattr(self, field, None)
            if assignment is not None and (
                assignment.shift.site_id != self.site_id
                or assignment.shift.branch_id != self.branch_id
                or assignment.shift.organisation_id != self.organisation_id
                or assignment.employee.organisation_id != self.organisation_id
                or assignment.employee.branch_id != self.branch_id
            ):
                raise ValidationError(f"{field} assignment must belong to this site and branch.")
        if self.outgoing_id and self.incoming_id and self.outgoing_id == self.incoming_id:
            raise ValidationError("Outgoing and incoming assignments must differ.")
        if self.initiated_by_id and self.outgoing_id and self.outgoing.employee.user_id != self.initiated_by_id:
            raise ValidationError("Only the outgoing assigned officer can submit the handover.")
        if self.receiver_id and self.incoming_id and self.incoming.employee.user_id != self.receiver_id:
            raise ValidationError("Only the incoming assigned officer can acknowledge.")
        if self.reviewed_by_id and self.reviewed_by_id in (self.initiated_by_id, self.receiver_id):
            raise ValidationError("An independent supervisor is required.")


class ShiftHandoverFollowupPolicy(models.Model):
    """Illustrative internal workflow reminders; not contractual client SLA."""
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT)
    branch = models.ForeignKey(
        "operations.Branch", null=True, blank=True,
        on_delete=models.PROTECT, related_name="handover_followup_policies",
    )
    receiver_minutes = models.PositiveSmallIntegerField(default=30)
    supervisor_minutes = models.PositiveSmallIntegerField(default=120)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organisation"], condition=models.Q(branch__isnull=True),
                name="handover_policy_one_company_default",
            ),
            models.UniqueConstraint(
                fields=["organisation", "branch"], condition=models.Q(branch__isnull=False),
                name="handover_policy_one_branch_override",
            ),
        ]

    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Handover policy branch must belong to company.")
        if not 1 <= self.receiver_minutes <= 2880:
            raise ValidationError("Receiver follow-up must be 1–2880 minutes.")
        if not 1 <= self.supervisor_minutes <= 2880:
            raise ValidationError("Supervisor follow-up must be 1–2880 minutes.")
