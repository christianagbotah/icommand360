from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0048_client_service_release"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="SiteLocationPolicy",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("site",models.ForeignKey(to="operations.site",on_delete=deletion.PROTECT,related_name="location_policies")),
        ("latitude",models.DecimalField(max_digits=8,decimal_places=6)),
        ("longitude",models.DecimalField(max_digits=9,decimal_places=6)),
        ("radius_m",models.PositiveSmallIntegerField()),
        ("max_accuracy_m",models.PositiveSmallIntegerField()),
        ("effective_on",models.DateField()),
        ("expires_on",models.DateField()),
        ("approval_reference",models.CharField(max_length=80)),
        ("state",models.CharField(max_length=10,choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected"),("revoked","Revoked")],default="pending")),
        ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
        ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
        ("reviewed_at",models.DateTimeField(null=True,blank=True)),
        ("review_note",models.CharField(max_length=700,blank=True)),
        ("revoked_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
        ("revoked_at",models.DateTimeField(null=True,blank=True)),
    ],options={"constraints":[
        models.CheckConstraint(condition=models.Q(latitude__gte=-90,latitude__lte=90,longitude__gte=-180,longitude__lte=180),name="location_policy_coordinate_range"),
        models.CheckConstraint(condition=models.Q(radius_m__gte=25,radius_m__lte=5000,max_accuracy_m__gte=1,max_accuracy_m__lte=1000) & models.Q(max_accuracy_m__lte=models.F("radius_m")),name="location_policy_radius_range"),
        models.CheckConstraint(condition=models.Q(expires_on__gt=models.F("effective_on")),name="location_policy_valid_period"),
        models.UniqueConstraint(fields=["site"],condition=models.Q(state="pending"),name="one_pending_location_policy"),
        models.UniqueConstraint(fields=["site"],condition=models.Q(state="approved"),name="one_approved_location_policy"),
    ]})]
