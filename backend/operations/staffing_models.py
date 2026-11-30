"""Explicit contractual staffing targets per scheduled shift, not attendance proof."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class ShiftStaffingTarget(models.Model):
    shift = models.OneToOneField("operations.Shift", on_delete=models.PROTECT, related_name="staffing_target")
    contract = models.ForeignKey("operations.Contract", on_delete=models.PROTECT)
    required_guards = models.PositiveIntegerField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(default=timezone.now)
    revision = models.PositiveIntegerField(default=1)
    reason = models.CharField(max_length=700)
