from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("operations", "0035_handover_escalation")]
    operations = [
        migrations.AddField(
            model_name="shifthandover", name="client_submission_id",
            field=models.UUIDField(blank=True, editable=False, null=True),
        ),
        migrations.AddConstraint(
            model_name="shifthandover",
            constraint=models.UniqueConstraint(
                fields=("initiated_by", "client_submission_id"),
                condition=models.Q(client_submission_id__isnull=False),
                name="handover_client_submission_once",
            ),
        ),
    ]
