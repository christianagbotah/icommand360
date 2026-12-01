from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0054_personnel_case_review"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="SyntheticDrillAttempt",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("organisation",models.ForeignKey(to="operations.organisation",on_delete=deletion.PROTECT)),
        ("branch",models.ForeignKey(to="operations.branch",on_delete=deletion.PROTECT)),
        ("participant",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
        ("submission_id",models.UUIDField()),
        ("version",models.PositiveSmallIntegerField(default=1)),
        ("answers",models.JSONField()),
        ("score",models.PositiveSmallIntegerField()),
        ("submitted_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+",null=True,blank=True)),
        ("reviewed_at",models.DateTimeField(null=True,blank=True)),
        ("review_state",models.CharField(max_length=24,default="pending")),
    ],options={"indexes":[models.Index(fields=["organisation","branch","-submitted_at"],name="synthetic_drill_scope_idx")],
        "constraints":[
            models.UniqueConstraint(fields=["organisation","participant","submission_id"],name="synthetic_drill_submission"),
            models.CheckConstraint(condition=models.Q(score__gte=0,score__lte=4,version=1),name="synthetic_drill_valid_score"),
            models.CheckConstraint(condition=models.Q(review_state="pending",reviewed_by__isnull=True,reviewed_at__isnull=True)|
                models.Q(review_state__in=["acknowledged","repeat_recommended"],reviewed_by__isnull=False,reviewed_at__isnull=False)&
                ~models.Q(reviewed_by=models.F("participant")),name="synthetic_drill_independent_review"),
        ]})]
