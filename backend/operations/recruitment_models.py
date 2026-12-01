"""Private HR candidate-to-employee records; no external applicant portal."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class RecruitmentCase(models.Model):
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT)
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT)
    reference=models.CharField(max_length=64)
    submission_id=models.UUIDField()
    employee_number=models.CharField(max_length=40)
    first_name=models.CharField(max_length=100)
    last_name=models.CharField(max_length=100)
    role=models.CharField(max_length=30)
    starts_on=models.DateField()
    reason=models.CharField(max_length=700)
    state=models.CharField(max_length=12,default="pending")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)
    completed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+",null=True,blank=True)
    completed_at=models.DateTimeField(null=True,blank=True)
    completion_note=models.CharField(max_length=700,blank=True)
    onboarding_reference=models.CharField(max_length=64,blank=True)
    employee=models.OneToOneField("operations.Employee",on_delete=models.PROTECT,related_name="recruitment_case",null=True,blank=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["organisation","reference"],name="recruitment_reference_once"),
            models.UniqueConstraint(fields=["organisation","submission_id"],name="recruitment_submission_once"),
            models.UniqueConstraint(fields=["organisation","employee_number"],condition=models.Q(state__in=["pending","approved","converted"]),name="recruitment_number_reserved"),
            models.CheckConstraint(condition=models.Q(state__in=["pending","approved","rejected","converted","withdrawn"]),name="recruitment_valid_state"),
            models.CheckConstraint(condition=models.Q(state="pending",reviewed_by__isnull=True,reviewed_at__isnull=True)|models.Q(state__in=["approved","rejected","converted","withdrawn"],reviewed_by__isnull=False,reviewed_at__isnull=False)&~models.Q(reviewed_by=models.F("requested_by")),name="recruitment_review_provenance"),
            models.CheckConstraint(condition=models.Q(state="converted",employee__isnull=False,completed_by__isnull=False,completed_at__isnull=False)&~models.Q(onboarding_reference="")|models.Q(state="withdrawn",employee__isnull=True,completed_by__isnull=False,completed_at__isnull=False)|models.Q(state__in=["pending","approved","rejected"],employee__isnull=True,completed_by__isnull=True,completed_at__isnull=True),name="recruitment_completion_provenance"),
        ]
        indexes=[models.Index(fields=["organisation","branch","state","-requested_at"],name="recruitment_scope_idx")]
