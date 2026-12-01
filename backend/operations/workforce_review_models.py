"""Minimal HR metadata; no identity scans, medical details or automatic payroll."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class StaffCredential(models.Model):
    employee=models.ForeignKey("operations.Employee",on_delete=models.PROTECT,related_name="credentials")
    category=models.CharField(max_length=24)
    title=models.CharField(max_length=160)
    issuer=models.CharField(max_length=160)
    issued_on=models.DateField()
    expires_on=models.DateField(null=True,blank=True)
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    state=models.CharField(max_length=16,default="pending")
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)

    renewal_of=models.ForeignKey("self",on_delete=models.PROTECT,related_name="renewals",null=True,blank=True)
    renewal_submission_id=models.UUIDField(null=True,blank=True)

    class Meta:
        indexes=[models.Index(fields=["employee","state","expires_on"],name="staff_credential_exp_idx")]
        constraints=[
            models.UniqueConstraint(fields=["employee","renewal_submission_id"],condition=models.Q(renewal_submission_id__isnull=False),
                name="staff_credential_renewal_retry"),
            models.UniqueConstraint(fields=["renewal_of"],condition=models.Q(renewal_of__isnull=False,state__in=["pending","acknowledged"]),
                name="staff_credential_one_renewal"),
            models.CheckConstraint(condition=models.Q(renewal_of__isnull=True,renewal_submission_id__isnull=True)|
                models.Q(renewal_of__isnull=False,renewal_submission_id__isnull=False),name="staff_credential_renewal_pair"),
            models.CheckConstraint(condition=~models.Q(renewal_of=models.F("id")),name="staff_credential_not_self"),
        ]


class StaffLeaveReview(models.Model):
    employee=models.ForeignKey("operations.Employee",on_delete=models.PROTECT,related_name="leave_reviews")
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT)
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT)
    starts_on=models.DateField()
    ends_on=models.DateField()
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    state=models.CharField(max_length=16,default="pending")
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)

    class Meta:
        indexes=[models.Index(fields=["organisation","branch","state","starts_on"],name="staff_leave_review_idx")]
