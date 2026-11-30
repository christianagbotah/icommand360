from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0040_shift_staffing_target"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="ContractResponseTarget",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("severity",models.CharField(max_length=20)),
        ("effective_from",models.DateField()),
        ("effective_until",models.DateField()),
        ("acknowledge_minutes",models.PositiveSmallIntegerField()),
        ("response_minutes",models.PositiveSmallIntegerField()),
        ("reason",models.CharField(max_length=700)),
        ("created_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("contract",models.ForeignKey(to="operations.contract",on_delete=deletion.PROTECT,related_name="response_targets")),
        ("created_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT)),
    ],options={"indexes":[models.Index(fields=["contract","severity","effective_from"],name="contract_resp_target_idx")]})]
