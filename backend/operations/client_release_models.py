"""Explicit minimal client-facing release; never a source evidence export."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ClientServiceRelease(models.Model):
    site=models.ForeignKey("operations.Site",on_delete=models.PROTECT,related_name="client_releases")
    contract=models.ForeignKey("operations.Contract",on_delete=models.PROTECT)
    handover=models.ForeignKey("operations.ShiftHandover",on_delete=models.PROTECT,null=True,blank=True)
    incident=models.ForeignKey("operations.Incident",on_delete=models.PROTECT,null=True,blank=True)
    source_revision=models.DateTimeField()
    source_state=models.CharField(max_length=24)
    service_day=models.DateField()
    approval_reference=models.CharField(max_length=80)
    expires_on=models.DateField()
    state=models.CharField(max_length=10,choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected"),("revoked","Revoked")],default="pending")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)
    revoked_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    revoked_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        constraints=[
            models.CheckConstraint(condition=Q(handover__isnull=False,incident__isnull=True)|Q(handover__isnull=True,incident__isnull=False),name="client_release_exact_source"),
            models.UniqueConstraint(fields=["handover"],condition=Q(handover__isnull=False,state__in=["pending","approved"]),name="client_release_one_handover"),
            models.UniqueConstraint(fields=["incident"],condition=Q(incident__isnull=False,state__in=["pending","approved"]),name="client_release_one_incident"),
        ]
        indexes=[models.Index(fields=["site","state","expires_on"],name="client_release_site_state_idx")]
