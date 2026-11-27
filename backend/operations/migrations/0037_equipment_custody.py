from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion as deletion
import django.utils.timezone

CONDITIONS = [("good", "Good"), ("worn", "Worn"), ("faulty", "Faulty"), ("missing", "Missing")]
STATES = [("pending_receiver", "Awaiting incoming report"), ("pending_review", "Awaiting independent review"),
          ("transferred", "Transfer recorded"), ("exception", "Discrepancy recorded"), ("rejected", "Rejected")]


def fk(to, **kwargs):
    return models.ForeignKey(to=to, on_delete=deletion.PROTECT, **kwargs)


class Migration(migrations.Migration):
    dependencies = [("operations", "0036_handover_client_submission"),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="SiteEquipment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tag", models.CharField(max_length=60)),
                ("name", models.CharField(max_length=100)),
                ("condition", models.CharField(choices=CONDITIONS, default="good", max_length=10)),
                ("registered_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("quarantined", models.BooleanField(default=False)),
                ("organisation", fk("operations.organisation")), ("branch", fk("operations.branch")),
                ("site", fk("operations.site")), ("custodian", fk("operations.employee")),
                ("registered_by", fk(settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["tag", "pk"],
                     "constraints": [models.UniqueConstraint(fields=("organisation", "tag"), name="site_equipment_unique_tag")],
                     "indexes": [models.Index(fields=["branch", "site", "custodian"], name="equipment_scope_holder_idx")]},
        ),
        migrations.CreateModel(
            name="EquipmentReconciliation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("expected_revision", models.PositiveIntegerField()),
                ("expected_condition", models.CharField(choices=CONDITIONS, max_length=10)),
                ("declared_condition", models.CharField(choices=CONDITIONS, max_length=10)),
                ("observed_condition", models.CharField(blank=True, choices=CONDITIONS, max_length=10)),
                ("state", models.CharField(choices=STATES, default="pending_receiver", max_length=20)),
                ("requested_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("request_note", models.CharField(max_length=700)),
                ("received_at", models.DateTimeField(blank=True, null=True)),
                ("receiver_note", models.CharField(blank=True, max_length=700)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.CharField(blank=True, max_length=700)),
                ("handover", fk("operations.shifthandover")),
                ("equipment", fk("operations.siteequipment")),
                ("from_holder", fk("operations.employee", related_name="+")),
                ("to_holder", fk("operations.employee", related_name="+")),
                ("requested_by", fk(settings.AUTH_USER_MODEL, related_name="+")),
                ("received_by", fk(settings.AUTH_USER_MODEL, null=True, blank=True, related_name="+")),
                ("reviewed_by", fk(settings.AUTH_USER_MODEL, null=True, blank=True, related_name="+")),
            ],
            options={"ordering": ["-requested_at", "-pk"], "constraints": [
                models.UniqueConstraint(fields=("handover", "equipment"), name="equipment_once_per_handover"),
                models.UniqueConstraint(fields=("equipment",), condition=models.Q(state__in=["pending_receiver", "pending_review"]), name="equipment_one_pending_transfer"),
            ]},
        ),
    ]
