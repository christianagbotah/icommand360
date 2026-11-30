from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0050_payroll_release_review"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[
        migrations.AddField(model_name="payment",name="reversed_at",field=models.DateTimeField(null=True,blank=True)),
        migrations.CreateModel(name="ReceivableAction",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("invoice",models.ForeignKey(to="operations.invoice",on_delete=deletion.PROTECT,related_name="receivable_actions")),
            ("kind",models.CharField(max_length=20)),
            ("state",models.CharField(default="pending",max_length=10)),
            ("submission_id",models.UUIDField()),
            ("payload",models.JSONField()),
            ("snapshot",models.JSONField()),
            ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
            ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
            ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
            ("reviewed_at",models.DateTimeField(null=True,blank=True)),
            ("review_note",models.CharField(max_length=700,blank=True)),
            ("journal",models.OneToOneField(to="operations.journalentry",on_delete=deletion.PROTECT,null=True,blank=True,related_name="receivable_action")),
            ("payment",models.OneToOneField(to="operations.payment",on_delete=deletion.PROTECT,null=True,blank=True,related_name="receivable_action")),
            ("reversal_of",models.ForeignKey(to="operations.receivableaction",on_delete=deletion.PROTECT,null=True,blank=True,related_name="reversal_actions")),
        ],options={"constraints":[
            models.UniqueConstraint(fields=["invoice","submission_id"],name="ar_action_submission_once"),
            models.UniqueConstraint(fields=["invoice"],condition=models.Q(state="pending"),name="ar_action_one_pending"),
            models.UniqueConstraint(fields=["invoice"],condition=models.Q(kind="issue",state="posted"),name="ar_action_one_issue"),
            models.UniqueConstraint(fields=["reversal_of"],condition=models.Q(state="posted",reversal_of__isnull=False),name="ar_action_one_reversal"),
            models.CheckConstraint(condition=models.Q(kind__in=["issue","receipt","reverse_receipt","reverse_issue"]),name="ar_action_valid_kind"),
            models.CheckConstraint(condition=models.Q(state__in=["pending","posted","rejected"]),name="ar_action_valid_state"),
            models.CheckConstraint(condition=models.Q(state="posted",journal__isnull=False,reviewed_by__isnull=False,reviewed_at__isnull=False)|models.Q(state__in=["pending","rejected"],journal__isnull=True),name="ar_action_posted_provenance"),
        ]}),
    ]
