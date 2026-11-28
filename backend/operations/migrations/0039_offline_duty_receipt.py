from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion as deletion
import django.utils.timezone


def fk(to, **kwargs):
    return models.ForeignKey(to=to, on_delete=deletion.PROTECT, **kwargs)


class Migration(migrations.Migration):
    dependencies = [("operations","0038_equipment_recovery"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name="OfflineDutyReceipt", fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("event_id",models.UUIDField(editable=False,unique=True)),
            ("kind",models.CharField(max_length=12)),
            ("target_id",models.PositiveBigIntegerField()),
            ("action",models.CharField(max_length=24)),
            ("claimed_at",models.DateTimeField()),
            ("received_at",models.DateTimeField(default=django.utils.timezone.now)),
            ("initial_snapshot",models.JSONField(default=dict)),
            ("received_snapshot",models.JSONField(default=dict)),
            ("conflict",models.BooleanField(default=False)),
            ("state",models.CharField(max_length=16,default="pending",choices=[("pending","Pending review"),("acknowledged","Report acknowledged"),("rejected","Report rejected")])),
            ("reviewed_at",models.DateTimeField(null=True,blank=True)),
            ("review_note",models.CharField(max_length=700,blank=True)),
            ("actor",fk(settings.AUTH_USER_MODEL,related_name="+")),
            ("organisation",fk("operations.organisation")),
            ("branch",fk("operations.branch",null=True,blank=True)),
            ("site",fk("operations.site")),
            ("officer",fk("operations.employee")),
            ("reviewed_by",fk(settings.AUTH_USER_MODEL,null=True,blank=True,related_name="+")),
        ],options={"ordering":["-received_at","-pk"],"indexes":[models.Index(fields=["organisation","branch","state"],name="offline_duty_review_idx")]}),
    ]
