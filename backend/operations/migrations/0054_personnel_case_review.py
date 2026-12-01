from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0053_credential_renewal"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="PersonnelCaseReview",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("organisation",models.ForeignKey(to="operations.organisation",on_delete=deletion.PROTECT)),
        ("branch",models.ForeignKey(to="operations.branch",on_delete=deletion.PROTECT)),
        ("employee",models.ForeignKey(to="operations.employee",on_delete=deletion.PROTECT,related_name="personnel_case_reviews")),
        ("reference",models.CharField(max_length=64)),
        ("submission_id",models.UUIDField()),
        ("category",models.CharField(max_length=20)),
        ("referred_on",models.DateField()),
        ("state",models.CharField(max_length=16,default="pending")),
        ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
        ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+",null=True,blank=True)),
        ("reviewed_at",models.DateTimeField(null=True,blank=True)),
        ("disposition",models.CharField(max_length=32,blank=True)),
    ],options={"indexes":[models.Index(fields=["organisation","branch","state","-requested_at"],name="personnel_review_scope_idx")],
        "constraints":[
            models.UniqueConstraint(fields=["organisation","reference"],name="personnel_reference_once"),
            models.UniqueConstraint(fields=["organisation","submission_id"],name="personnel_submission_once"),
            models.CheckConstraint(condition=models.Q(category__in=["conduct","attendance","grievance","other"]),name="personnel_valid_category"),
            models.CheckConstraint(condition=models.Q(state="pending",reviewed_by__isnull=True,reviewed_at__isnull=True,disposition="")|
                (models.Q(state="acknowledged",disposition="independent_process_required",reviewed_by__isnull=False,reviewed_at__isnull=False)|
                 models.Q(state="returned",disposition__in=["scope_changed","incomplete","duplicate","withdrawn"],reviewed_by__isnull=False,reviewed_at__isnull=False))&
                ~models.Q(reviewed_by=models.F("requested_by")),name="personnel_review_provenance"),
        ]})]
