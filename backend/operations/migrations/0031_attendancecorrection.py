"""Guard-initiated attendance corrections requiring an independent reviewer."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0030_incidentevidence_retention_last_review_note_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="AttendanceCorrection",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("reason", models.CharField(max_length=700)),
                ("proposed_attendance", models.CharField(
                    choices=[("scheduled", "Scheduled"), ("present", "Present"), ("absent", "Absent"), ("late", "Late")], max_length=20)),
                ("proposed_check_in", models.DateTimeField(blank=True, null=True)),
                ("proposed_check_out", models.DateTimeField(blank=True, null=True)),
                ("original_attendance", models.CharField(
                    choices=[("scheduled", "Scheduled"), ("present", "Present"), ("absent", "Absent"), ("late", "Late")], max_length=20)),
                ("original_check_in", models.DateTimeField(blank=True, null=True)),
                ("original_check_out", models.DateTimeField(blank=True, null=True)),
                ("status", models.CharField(
                    choices=[("pending", "Pending supervisor review"), ("approved", "Approved"), ("rejected", "Rejected")],
                    default="pending", max_length=20)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.CharField(blank=True, max_length=700)),
                ("assignment", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name="corrections",
                    to="operations.shiftassignment")),
                ("requested_by", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name="attendance_corrections_requested",
                    to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                    related_name="attendance_corrections_reviewed", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at", "-pk"]},
        ),
        migrations.AddConstraint(
            model_name="attendancecorrection",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "pending")), fields=("assignment",),
                name="one_pending_attendance_correction",
            ),
        ),
    ]
