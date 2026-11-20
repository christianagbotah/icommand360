"""Auditable human approvals and secure branch-user onboarding."""
import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class StaffTransfer(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending HQ decision"
        APPROVED = "approved", "Approved and completed"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="staff_transfers")
    employee = models.ForeignKey("operations.Employee", on_delete=models.PROTECT, related_name="transfer_requests")
    from_branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="outgoing_transfers")
    to_branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="incoming_transfers")
    reason = models.TextField(max_length=1200)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="initiated_staff_transfers")
    requested_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="decided_staff_transfers")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(max_length=1200, blank=True)

    class Meta:
        ordering = ["-requested_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["employee"], condition=Q(status="pending"), name="one_pending_transfer_per_employee"),
        ]
        indexes = [models.Index(fields=["organisation", "status"]), models.Index(fields=["from_branch", "status"])]
    def clean(self):
        if self.employee_id and self.organisation_id != self.employee.organisation_id:
            raise ValidationError("Staff member belongs to a different company")
        for field in ("from_branch", "to_branch"):
            b_id = getattr(self, field + "_id")
            if b_id and getattr(self, field).organisation_id != self.organisation_id:
                raise ValidationError(f"{field} belongs to a different company")
        if self.from_branch_id and self.to_branch_id and self.from_branch_id == self.to_branch_id:
            raise ValidationError("Source and destination branches must differ")
        if self.status == self.Status.PENDING and self.decided_at:
            raise ValidationError("Pending transfers cannot have a decision timestamp")


class BranchInvitation(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="branch_invitations")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="invitations")
    email = models.EmailField(max_length=254)
    role = models.CharField(max_length=15, choices=[
        ("admin", "Branch administrator"), ("operations", "Operations manager"),
        ("hr", "HR manager"), ("finance", "Finance manager")
    ])
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sent_branch_invitations")
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    accepted_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="accepted_branch_invitations")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organisation", "branch", "expires_at"])]
    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Invitation branch does not belong to company")
        if self.expires_at and self.expires_at <= self.created_at:
            raise ValidationError("Invitation expiry must follow creation")
        if self.accepted_at and self.revoked_at:
            raise ValidationError("Accepted invitations cannot be revoked")
    @property
    def status(self):
        if self.accepted_at: return "accepted"
        if self.revoked_at: return "revoked"
        if self.expires_at <= timezone.now(): return "expired"
        return "pending"
