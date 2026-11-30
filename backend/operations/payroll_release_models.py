"""Internal payout/statutory readiness reviews. Never initiates a transfer or filing."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class PayrollReleaseReview(models.Model):
    payroll_run=models.ForeignKey("operations.PayrollRun",on_delete=models.PROTECT,related_name="release_reviews")
    kind=models.CharField(max_length=12,choices=[("payout","Payout readiness"),("statutory","Statutory readiness")])
    channel=models.CharField(max_length=12,choices=[("bank","Bank"),("momo","Mobile money"),("mixed","Mixed"),("none","Not applicable")])
    submission_id=models.UUIDField()
    snapshot=models.JSONField()
    approval_reference=models.CharField(max_length=80)
    policy_version=models.CharField(max_length=80)
    reason=models.CharField(max_length=700)
    state=models.CharField(max_length=10,choices=[("pending","Pending"),("reviewed","Reviewed"),("rejected","Rejected"),("revoked","Revoked")],default="pending")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)
    revoked_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    revoked_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["payroll_run","kind","submission_id"],name="payroll_release_submission_once"),
            models.UniqueConstraint(fields=["payroll_run","kind"],condition=Q(state__in=["pending","reviewed"]),name="one_current_payroll_release_kind"),
            models.CheckConstraint(condition=Q(kind="payout",channel__in=["bank","momo","mixed"])|Q(kind="statutory",channel="none"),name="payroll_release_kind_channel"),
        ]
        indexes=[models.Index(fields=["payroll_run","kind","state"],name="payroll_release_run_state_idx")]
