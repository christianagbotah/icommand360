"""Additive supervised officer duty handover, no existing data rewritten."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0031_attendancecorrection"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="ShiftHandover",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("outgoing_summary", models.TextField()),
                ("incident_notes", models.TextField(blank=True)),
                ("incident_snapshot", models.JSONField(default=list, blank=True)),
                ("equipment_manifest", models.JSONField(default=list, blank=True)),
                ("status", models.CharField(
                    choices=[("pending_receiver", "Awaiting incoming officer"), ("pending_supervisor", "Awaiting independent supervisor"),
                             ("approved", "Supervisor approved"), ("rejected", "Rejected")], default="pending_receiver", max_length=22)),
                ("receiver_note", models.CharField(blank=True, max_length=700)),
                ("supervisor_note", models.CharField(blank=True, max_length=700)),
                ("received_at", models.DateTimeField(blank=True, null=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("branch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="shift_handovers", to="operations.branch")),
                ("site", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="shift_handovers", to="operations.site")),
                ("organisation", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="operations.organisation")),
                ("outgoing", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="handovers_out", to="operations.shiftassignment")),
                ("incoming", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="handovers_in", to="operations.shiftassignment")),
                ("initiated_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="handovers_initiated", to=settings.AUTH_USER_MODEL)),
                ("receiver", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="handovers_acknowledged", to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="handovers_reviewed", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at", "-pk"]},
        ),
        migrations.AddConstraint(
            model_name="shifthandover",
            constraint=models.CheckConstraint(condition=~models.Q(outgoing=models.F("incoming")), name="handover_distinct_assignments"),
        ),
        migrations.AddConstraint(
            model_name="shifthandover",
            constraint=models.UniqueConstraint(fields=("outgoing",),
                condition=models.Q(status__in=["pending_receiver", "pending_supervisor"]),
                name="one_open_handover_per_outgoing"),
        ),
        migrations.AddIndex(
            model_name="shifthandover",
            index=models.Index(fields=["branch", "status", "-created_at"], name="handover_branch_queue_idx"),
        ),
    ]
