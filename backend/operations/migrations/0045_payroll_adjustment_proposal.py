from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0044_customer_credit_proposal"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="PayrollAdjustmentProposal",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("correction",models.ForeignKey(to="operations.attendancecorrection",on_delete=deletion.PROTECT,related_name="payroll_proposals")),
        ("payslip",models.ForeignKey(to="operations.payslip",on_delete=deletion.PROTECT,related_name="adjustment_proposals")),
        ("organisation",models.ForeignKey(to="operations.organisation",on_delete=deletion.PROTECT)),
        ("branch",models.ForeignKey(to="operations.branch",on_delete=deletion.PROTECT)),
        ("submission_id",models.UUIDField()),
        ("snapshot",models.JSONField()),
        ("direction",models.CharField(max_length=12,choices=[("increase","Increase"),("decrease","Decrease"),("no_change","No change")])),
        ("amount",models.DecimalField(max_digits=13,decimal_places=2)),
        ("reason",models.CharField(max_length=700)),
        ("state",models.CharField(max_length=20,choices=[("pending_hr","Pending HR"),("pending_finance","Pending finance"),("reviewed","Reviewed"),("rejected","Rejected")],default="pending_hr")),
        ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
        ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("hr_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
        ("hr_at",models.DateTimeField(null=True,blank=True)),
        ("hr_note",models.CharField(max_length=700,blank=True)),
        ("finance_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
        ("finance_at",models.DateTimeField(null=True,blank=True)),
        ("finance_note",models.CharField(max_length=700,blank=True)),
    ],options={"constraints":[
        models.UniqueConstraint(fields=["correction","submission_id"],name="payroll_proposal_submission_once"),
        models.UniqueConstraint(fields=["correction"],condition=~models.Q(state="rejected"),name="one_active_payroll_proposal"),
        models.CheckConstraint(condition=models.Q(direction="no_change",amount=0)|models.Q(direction__in=["increase","decrease"],amount__gt=0),name="payroll_proposal_amount_direction"),
    ],"indexes":[models.Index(fields=["organisation","branch","state"],name="payroll_proposal_scope_idx")]})]
