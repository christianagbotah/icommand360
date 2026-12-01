"""Synthetic control-room training only; no operational case linkage."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class SyntheticDrillAttempt(models.Model):
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT)
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT)
    participant=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    submission_id=models.UUIDField()
    version=models.PositiveSmallIntegerField(default=1)
    answers=models.JSONField()
    score=models.PositiveSmallIntegerField()
    submitted_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_state=models.CharField(max_length=24,default="pending")

    class Meta:
        indexes=[models.Index(fields=["organisation","branch","-submitted_at"],name="synthetic_drill_scope_idx")]
        constraints=[
            models.UniqueConstraint(fields=["organisation","participant","submission_id"],name="synthetic_drill_submission"),
            models.CheckConstraint(condition=models.Q(score__gte=0,score__lte=4,version=1),name="synthetic_drill_valid_score"),
            models.CheckConstraint(condition=models.Q(review_state="pending",reviewed_by__isnull=True,reviewed_at__isnull=True)|
                models.Q(review_state__in=["acknowledged","repeat_recommended"],reviewed_by__isnull=False,reviewed_at__isnull=False)&
                ~models.Q(reviewed_by=models.F("participant")),name="synthetic_drill_independent_review"),
        ]
