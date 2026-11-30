"""Independently reviewed commercial terms; no automatic charge or access cutoff."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class TenantPlanProposal(models.Model):
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT,related_name="plan_proposals")
    previous=models.ForeignKey("self",on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    submission_id=models.UUIDField()
    plan_code=models.CharField(max_length=32)
    mode=models.CharField(max_length=12,choices=[("trial","Trial"),("subscription","Subscription")])
    interval=models.CharField(max_length=12,choices=[("none","None"),("monthly","Monthly"),("annual","Annual")])
    amount=models.DecimalField(max_digits=13,decimal_places=2)
    duration_days=models.PositiveSmallIntegerField()
    branch_limit=models.PositiveIntegerField()
    employee_limit=models.PositiveIntegerField()
    account_limit=models.PositiveIntegerField()
    reason=models.CharField(max_length=700)
    state=models.CharField(max_length=12,choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected")],default="pending")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)
    effective_on=models.DateField(null=True,blank=True)
    expires_on=models.DateField(null=True,blank=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["organisation","submission_id"],name="tenant_plan_submission_once"),
            models.UniqueConstraint(fields=["organisation"],condition=Q(state="pending"),name="one_pending_tenant_plan"),
            models.CheckConstraint(condition=Q(mode="trial",interval="none",amount=0,duration_days__gte=1,duration_days__lte=90)|Q(mode="subscription",interval__in=["monthly","annual"],amount__gt=0,duration_days__gte=1,duration_days__lte=366),name="tenant_plan_terms_valid"),
            models.CheckConstraint(condition=Q(branch_limit__gt=0,employee_limit__gt=0,account_limit__gt=0),name="tenant_plan_positive_limits"),
            models.CheckConstraint(condition=Q(state="approved",effective_on__isnull=False,expires_on__isnull=False,expires_on__gt=models.F("effective_on"))|Q(state__in=["pending","rejected"],effective_on__isnull=True,expires_on__isnull=True),name="tenant_plan_effective_dates"),
        ]
        indexes=[models.Index(fields=["organisation","state","-reviewed_at"],name="tenant_plan_scope_idx")]
