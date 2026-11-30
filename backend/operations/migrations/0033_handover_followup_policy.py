"""Additive handover deadline snapshots and optional company/branch policies."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("operations", "0032_shifthandover"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="shifthandover",
            name="receiver_followup_minutes",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="shifthandover",
            name="supervisor_followup_minutes",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="shifthandover",
            name="receiver_followup_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="shifthandover",
            name="supervisor_followup_due_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="shifthandover",
            name="followup_policy_source",
            field=models.CharField(default="legacy_default", db_default="legacy_default", max_length=20),
        ),
        migrations.CreateModel(
            name="ShiftHandoverFollowupPolicy",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False, auto_created=True, verbose_name="ID")),
                ("receiver_minutes", models.PositiveSmallIntegerField(default=30)),
                ("supervisor_minutes", models.PositiveSmallIntegerField(default=120)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("organisation", models.ForeignKey(
                    to="operations.organisation", on_delete=django.db.models.deletion.PROTECT,
                )),
                ("branch", models.ForeignKey(
                    to="operations.branch", related_name="handover_followup_policies",
                    null=True, blank=True, on_delete=django.db.models.deletion.PROTECT,
                )),
                ("updated_by", models.ForeignKey(
                    to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT,
                )),
            ],
        ),
        migrations.AddConstraint(
            model_name="shifthandoverfollowuppolicy",
            constraint=models.UniqueConstraint(
                fields=("organisation",), condition=models.Q(branch__isnull=True),
                name="handover_policy_one_company_default",
            ),
        ),
        migrations.AddConstraint(
            model_name="shifthandoverfollowuppolicy",
            constraint=models.UniqueConstraint(
                fields=("organisation", "branch"), condition=models.Q(branch__isnull=False),
                name="handover_policy_one_branch_override",
            ),
        ),
    ]
