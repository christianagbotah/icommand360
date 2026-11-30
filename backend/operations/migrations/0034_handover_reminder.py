from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0033_handover_followup_policy"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="HandoverReminder",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("stage", models.CharField(choices=[
                    ("pending_receiver", "Incoming acknowledgment overdue"),
                    ("pending_supervisor", "Independent review overdue"),
                ], max_length=22)),
                ("due_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("handover", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="followup_reminders", to="operations.shifthandover")),
                ("recipient", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="handover_reminders", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
                "constraints": [models.UniqueConstraint(
                    fields=("handover", "recipient", "stage"),
                    name="handover_reminder_once_per_stage")],
                "indexes": [models.Index(fields=["recipient", "read_at", "-created_at"],
                    name="handover_reminder_inbox_idx")],
            },
        ),
    ]
