from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


def fk(to,**kwargs):
    return models.ForeignKey(to=to,on_delete=deletion.PROTECT,**kwargs)


def review_fields():
    return [
        ("requested_by",fk(settings.AUTH_USER_MODEL,related_name="+")),
        ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("state",models.CharField(max_length=16,default="pending")),
        ("reviewed_by",fk(settings.AUTH_USER_MODEL,related_name="+",null=True,blank=True)),
        ("reviewed_at",models.DateTimeField(null=True,blank=True)),
        ("review_note",models.CharField(max_length=700,blank=True)),
    ]


class Migration(migrations.Migration):
    dependencies=[("operations","0041_contract_response_target"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[
        migrations.CreateModel(name="StaffCredential",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("employee",fk("operations.employee",related_name="credentials")),
            ("category",models.CharField(max_length=24)),
            ("title",models.CharField(max_length=160)),
            ("issuer",models.CharField(max_length=160)),
            ("issued_on",models.DateField()),
            ("expires_on",models.DateField(null=True,blank=True)),
            *review_fields(),
        ],options={"indexes":[models.Index(fields=["employee","state","expires_on"],name="staff_credential_exp_idx")]}),
        migrations.CreateModel(name="StaffLeaveReview",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("employee",fk("operations.employee",related_name="leave_reviews")),
            ("organisation",fk("operations.organisation")),
            ("branch",fk("operations.branch")),
            ("starts_on",models.DateField()),
            ("ends_on",models.DateField()),
            *review_fields(),
        ],options={"indexes":[models.Index(fields=["organisation","branch","state","starts_on"],name="staff_leave_review_idx")]}),
    ]
