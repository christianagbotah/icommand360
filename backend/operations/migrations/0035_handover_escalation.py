from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0034_handover_reminder"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="HandoverEscalation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reason", models.CharField(max_length=700)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("state", models.CharField(choices=[("pending", "Pending independent review"), ("approved", "Approved for internal coordination"), ("rejected", "Rejected")], default="pending", max_length=10)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.CharField(blank=True, max_length=700)),
                ("handover", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="control_room_escalations", to="operations.shifthandover")),
                ("incident", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="operations.incident")),
                ("case", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="handover_escalations", to="operations.controlroomcase")),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="handover_escalation_requests", to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="handover_escalation_reviews", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
                "constraints": [models.UniqueConstraint(fields=("handover", "incident"), name="handover_escalation_once_per_incident")],
                "indexes": [models.Index(fields=["state", "created_at"], name="handover_escalation_queue_idx")],
            },
        ),
    ]
