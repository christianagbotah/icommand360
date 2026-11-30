from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0047_post_proof"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="ClientServiceRelease",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("site",models.ForeignKey(to="operations.site",on_delete=deletion.PROTECT,related_name="client_releases")),
        ("contract",models.ForeignKey(to="operations.contract",on_delete=deletion.PROTECT)),
        ("handover",models.ForeignKey(to="operations.shifthandover",on_delete=deletion.PROTECT,null=True,blank=True)),
        ("incident",models.ForeignKey(to="operations.incident",on_delete=deletion.PROTECT,null=True,blank=True)),
        ("source_revision",models.DateTimeField()),
        ("source_state",models.CharField(max_length=24)),
        ("service_day",models.DateField()),
        ("approval_reference",models.CharField(max_length=80)),
        ("expires_on",models.DateField()),
        ("state",models.CharField(max_length=10,choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected"),("revoked","Revoked")],default="pending")),
        ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
        ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
        ("reviewed_at",models.DateTimeField(null=True,blank=True)),
        ("review_note",models.CharField(max_length=700,blank=True)),
        ("revoked_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
        ("revoked_at",models.DateTimeField(null=True,blank=True)),
    ],options={"constraints":[
        models.CheckConstraint(condition=models.Q(handover__isnull=False,incident__isnull=True)|models.Q(handover__isnull=True,incident__isnull=False),name="client_release_exact_source"),
        models.UniqueConstraint(fields=["handover"],condition=models.Q(handover__isnull=False,state__in=["pending","approved"]),name="client_release_one_handover"),
        models.UniqueConstraint(fields=["incident"],condition=models.Q(incident__isnull=False,state__in=["pending","approved"]),name="client_release_one_incident"),
    ],"indexes":[models.Index(fields=["site","state","expires_on"],name="client_release_site_state_idx")]})]
