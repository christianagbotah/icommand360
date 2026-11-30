"""Optional independent post-device attestations; no location collection."""
import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class PostVerifierDevice(models.Model):
    site=models.ForeignKey("operations.Site",on_delete=models.PROTECT,related_name="post_verifiers")
    verifier=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    label=models.CharField(max_length=80)
    public_key=models.CharField(max_length=43,unique=True)
    approval_reference=models.CharField(max_length=80)
    state=models.CharField(max_length=10,choices=[("pending","Pending"),("active","Active"),("rejected","Rejected"),("revoked","Revoked")],default="pending")
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    requested_at=models.DateTimeField(default=timezone.now)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=700,blank=True)
    revoked_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    revoked_at=models.DateTimeField(null=True,blank=True)


class PostProofChallenge(models.Model):
    public_id=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    visit=models.ForeignKey("operations.PatrolVisit",on_delete=models.PROTECT,related_name="post_proofs")
    device=models.ForeignKey(PostVerifierDevice,on_delete=models.PROTECT,related_name="challenges")
    issued_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="+")
    issued_at=models.DateTimeField(default=timezone.now)
    expires_at=models.DateTimeField()
    consumed_at=models.DateTimeField(null=True,blank=True)
    signature=models.CharField(max_length=86,blank=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["visit"],condition=Q(consumed_at__isnull=False),name="one_verified_post_proof_per_visit")]
        indexes=[models.Index(fields=["visit","issued_at"],name="post_proof_visit_issued_idx")]
