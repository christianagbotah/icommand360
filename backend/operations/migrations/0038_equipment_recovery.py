from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion as deletion
import django.utils.timezone

CONDITIONS = [("good", "Good"), ("worn", "Worn"), ("faulty", "Faulty"), ("missing", "Missing")]

def fk(to, **kwargs):
    return models.ForeignKey(to=to, on_delete=deletion.PROTECT, **kwargs)


class Migration(migrations.Migration):
    dependencies = [("operations", "0037_equipment_custody"),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField(model_name="siteequipment", name="retired", field=models.BooleanField(default=False, db_default=False)),
        migrations.CreateModel(
            name="EquipmentRecovery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("repaired", "Repaired"), ("found", "Recovered"), ("replaced", "Replaced")], max_length=10)),
                ("state", models.CharField(choices=[("pending", "Pending independent review"), ("approved", "Approved"), ("rejected", "Rejected")], default="pending", max_length=10)),
                ("expected_revision", models.PositiveIntegerField()),
                ("expected_condition", models.CharField(choices=CONDITIONS, max_length=10)),
                ("resulting_condition", models.CharField(choices=CONDITIONS, max_length=10)),
                ("replacement_tag", models.CharField(blank=True, max_length=60)),
                ("replacement_name", models.CharField(blank=True, max_length=100)),
                ("requested_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("note", models.CharField(max_length=700)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.CharField(blank=True, max_length=700)),
                ("equipment", fk("operations.siteequipment", related_name="recovery_requests")),
                ("expected_holder", fk("operations.employee", related_name="+")),
                ("replacement", models.OneToOneField(to="operations.siteequipment", on_delete=deletion.PROTECT, null=True, blank=True, related_name="replacement_source")),
                ("requested_by", fk(settings.AUTH_USER_MODEL, related_name="+")),
                ("reviewed_by", fk(settings.AUTH_USER_MODEL, null=True, blank=True, related_name="+")),
            ],
            options={"ordering": ["-requested_at", "-pk"], "constraints": [
                models.UniqueConstraint(fields=("equipment",), condition=models.Q(state="pending"), name="equipment_one_pending_recovery"),
            ]},
        ),
    ]
