"""Source-linked, independently approved customer receivable movements."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ReceivableAction(models.Model):
    invoice=models.ForeignKey("operations.Invoice",on_delete=models.PROTECT,related_name="receivable_actions")
    kind=models.CharField(max_length=20)
    state=models.CharField(max_length=10,default="pending")
    submission_id=models.UUIDField()
    payload=models.JSONField()
    snapshot=models.JSONField()
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)
    journal=models.OneToOneField("operations.JournalEntry",on_delete=models.PROTECT,null=True,blank=True,related_name="receivable_action")
    payment=models.OneToOneField("operations.Payment",on_delete=models.PROTECT,null=True,blank=True,related_name="receivable_action")
    reversal_of=models.ForeignKey("self",on_delete=models.PROTECT,null=True,blank=True,related_name="reversal_actions")

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["invoice","submission_id"],name="ar_action_submission_once"),
            models.UniqueConstraint(fields=["invoice"],condition=Q(state="pending"),name="ar_action_one_pending"),
            models.UniqueConstraint(fields=["invoice"],condition=Q(kind="issue",state="posted"),name="ar_action_one_issue"),
            models.UniqueConstraint(fields=["reversal_of"],condition=Q(state="posted",reversal_of__isnull=False),name="ar_action_one_reversal"),
            models.CheckConstraint(condition=Q(kind__in=["issue","receipt","reverse_receipt","reverse_issue"]),name="ar_action_valid_kind"),
            models.CheckConstraint(condition=Q(state__in=["pending","posted","rejected"]),name="ar_action_valid_state"),
            models.CheckConstraint(condition=Q(state="posted",journal__isnull=False,reviewed_by__isnull=False,reviewed_at__isnull=False)|Q(state__in=["pending","rejected"],journal__isnull=True),name="ar_action_posted_provenance"),
        ]
