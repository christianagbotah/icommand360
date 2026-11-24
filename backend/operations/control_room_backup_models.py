"""Approved backup responders, scoped to a branch or an individual site.

Roster entry is a suggestion only, never a confirmed availability or dispatch.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class ControlRoomBackupResponder(models.Model):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT)
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT)
    site = models.ForeignKey("operations.Site", on_delete=models.PROTECT, null=True, blank=True)
    employee = models.ForeignKey("operations.Employee", on_delete=models.PROTECT)
    priority = models.PositiveSmallIntegerField()
    active = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("site_id", "priority", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("branch", "employee"),
                condition=models.Q(active=True, site__isnull=True),
                name="cr_backup_branch_employee_unique",
            ),
            models.UniqueConstraint(
                fields=("site", "employee"),
                condition=models.Q(active=True, site__isnull=False),
                name="cr_backup_site_employee_unique",
            ),
            models.UniqueConstraint(
                fields=("branch", "priority"),
                condition=models.Q(active=True, site__isnull=True),
                name="cr_backup_branch_priority_unique",
            ),
            models.UniqueConstraint(
                fields=("site", "priority"),
                condition=models.Q(active=True, site__isnull=False),
                name="cr_backup_site_priority_unique",
            ),
        ]

    def clean(self):
        if self.branch_id and self.branch.organisation_id != self.organisation_id:
            raise ValidationError("Backup roster branch belongs to a different company.")
        if self.site_id and (
            self.site.organisation_id != self.organisation_id
            or self.site.branch_id != self.branch_id
        ):
            raise ValidationError("Backup roster site must belong to the same branch.")
        if self.employee_id and (
            self.employee.organisation_id != self.organisation_id
            or self.employee.branch_id != self.branch_id
        ):
            raise ValidationError("Backup responder must belong to the same branch.")
        if not 1 <= self.priority <= 10:
            raise ValidationError("Backup priority must be between 1 and 10.")
