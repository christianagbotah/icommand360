"""Manual reconciliation proposals only: never a change to wages, payslips or payments."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class PayrollAdjustmentProposal(models.Model):
    correction=models.ForeignKey("operations.AttendanceCorrection",on_delete=models.PROTECT,related_name="payroll_proposals")
    payslip=models.ForeignKey("operations.Payslip",on_delete=models.PROTECT,related_name="adjustment_proposals")
    organisation=models.ForeignKey("operations.Organisation",on_delete=models.PROTECT)
    branch=models.ForeignKey("operations.Branch",on_delete=models.PROTECT)
    submission_id=models.UUIDField()
    snapshot=models.JSONField()
    direction=models.CharField(max_length=12,choices=[("increase","Increase"),("decrease","Decrease"),("no_change","No change")])
    amount=models.DecimalField(max_digits=13,decimal_places=2)
    reason=models.CharField(max_length=700)
    state=models.CharField(max_length=20,choices=[("pending_hr","Pending HR"),("pending_finance","Pending finance"),("reviewed","Reviewed"),("rejected","Rejected")],default="pending_hr")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    hr_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    hr_at=models.DateTimeField(null=True,blank=True)
    hr_note=models.CharField(max_length=700,blank=True)
    finance_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    finance_at=models.DateTimeField(null=True,blank=True)
    finance_note=models.CharField(max_length=700,blank=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["correction","submission_id"],name="payroll_proposal_submission_once"),
            models.UniqueConstraint(fields=["correction"],condition=~Q(state="rejected"),name="one_active_payroll_proposal"),
            models.CheckConstraint(condition=Q(direction="no_change",amount=0)|Q(direction__in=["increase","decrease"],amount__gt=0),name="payroll_proposal_amount_direction"),
        ]
        indexes=[models.Index(fields=["organisation","branch","state"],name="payroll_proposal_scope_idx")]
