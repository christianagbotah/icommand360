"""Future-effective internal response targets tied to an explicit security contract."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class ContractResponseTarget(models.Model):
    contract=models.ForeignKey("operations.Contract",on_delete=models.PROTECT,related_name="response_targets")
    severity=models.CharField(max_length=20)
    effective_from=models.DateField()
    effective_until=models.DateField()
    acknowledge_minutes=models.PositiveSmallIntegerField()
    response_minutes=models.PositiveSmallIntegerField()
    reason=models.CharField(max_length=700)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at=models.DateTimeField(default=timezone.now)

    class Meta:
        indexes=[models.Index(fields=["contract","severity","effective_from"],name="contract_resp_target_idx")]
