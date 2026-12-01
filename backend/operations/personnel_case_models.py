"""Internal referral metadata only; never a finding of misconduct or employment decision."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class PersonnelCaseReview(models.Model):
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT)
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT)
    employee=models.ForeignKey("operations.Employee",on_delete=models.PROTECT,related_name="personnel_case_reviews")
    reference=models.CharField(max_length=64)
    submission_id=models.UUIDField()
    category=models.CharField(max_length=20)
    referred_on=models.DateField()
    state=models.CharField(max_length=16,default="pending")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    disposition=models.CharField(max_length=32,blank=True)
    class Meta:
        indexes=[models.Index(fields=["organisation","branch","state","-requested_at"],name="personnel_review_scope_idx")]
        constraints=[
            models.UniqueConstraint(fields=["organisation","reference"],name="personnel_reference_once"),
            models.UniqueConstraint(fields=["organisation","submission_id"],name="personnel_submission_once"),
            models.CheckConstraint(condition=models.Q(category__in=["conduct","attendance","grievance","other"]),name="personnel_valid_category"),
            models.CheckConstraint(condition=models.Q(state="pending",reviewed_by__isnull=True,reviewed_at__isnull=True,disposition="")|
                (models.Q(state="acknowledged",disposition="independent_process_required",reviewed_by__isnull=False,reviewed_at__isnull=False)|
                 models.Q(state="returned",disposition__in=["scope_changed","incomplete","duplicate","withdrawn"],reviewed_by__isnull=False,reviewed_at__isnull=False))&
                ~models.Q(reviewed_by=models.F("requested_by")),name="personnel_review_provenance"),
        ]
