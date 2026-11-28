from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("operations","0039_offline_duty_receipt"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name="ShiftStaffingTarget", fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("required_guards",models.PositiveIntegerField()),
            ("updated_at",models.DateTimeField(default=django.utils.timezone.now)),
            ("revision",models.PositiveIntegerField(default=1)),
            ("reason",models.CharField(max_length=700)),
            ("shift",models.OneToOneField(to="operations.shift",on_delete=deletion.PROTECT,related_name="staffing_target")),
            ("contract",models.ForeignKey(to="operations.contract",on_delete=deletion.PROTECT)),
            ("updated_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT)),
        ]),
    ]
