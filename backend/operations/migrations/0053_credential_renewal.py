from django.db import migrations,models
import django.db.models.deletion as deletion


class Migration(migrations.Migration):
    dependencies=[("operations","0052_recruitment_case")]
    operations=[
        migrations.AddField(model_name="staffcredential",name="renewal_of",
            field=models.ForeignKey(to="operations.staffcredential",on_delete=deletion.PROTECT,
                related_name="renewals",null=True,blank=True)),
        migrations.AddField(model_name="staffcredential",name="renewal_submission_id",
            field=models.UUIDField(null=True,blank=True)),
        migrations.AddConstraint(model_name="staffcredential",constraint=models.UniqueConstraint(
            fields=["employee","renewal_submission_id"],condition=models.Q(renewal_submission_id__isnull=False),
            name="staff_credential_renewal_retry")),
        migrations.AddConstraint(model_name="staffcredential",constraint=models.UniqueConstraint(
            fields=["renewal_of"],condition=models.Q(renewal_of__isnull=False,state__in=["pending","acknowledged"]),
            name="staff_credential_one_renewal")),
        migrations.AddConstraint(model_name="staffcredential",constraint=models.CheckConstraint(
            condition=models.Q(renewal_of__isnull=True,renewal_submission_id__isnull=True)|
                models.Q(renewal_of__isnull=False,renewal_submission_id__isnull=False),
            name="staff_credential_renewal_pair")),
        migrations.AddConstraint(model_name="staffcredential",constraint=models.CheckConstraint(
            condition=~models.Q(renewal_of=models.F("id")),name="staff_credential_not_self")),
    ]
