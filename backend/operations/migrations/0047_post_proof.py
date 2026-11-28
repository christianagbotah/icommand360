from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone
import uuid


class Migration(migrations.Migration):
    dependencies=[("operations","0046_tenant_plan_proposal"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[
        migrations.CreateModel(name="PostVerifierDevice",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("site",models.ForeignKey(to="operations.site",on_delete=deletion.PROTECT,related_name="post_verifiers")),
            ("verifier",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
            ("label",models.CharField(max_length=80)),
            ("public_key",models.CharField(max_length=43,unique=True)),
            ("approval_reference",models.CharField(max_length=80)),
            ("state",models.CharField(max_length=10,choices=[("pending","Pending"),("active","Active"),("rejected","Rejected"),("revoked","Revoked")],default="pending")),
            ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
            ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
            ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
            ("reviewed_at",models.DateTimeField(null=True,blank=True)),
            ("review_note",models.CharField(max_length=700,blank=True)),
            ("revoked_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,null=True,blank=True,related_name="+")),
            ("revoked_at",models.DateTimeField(null=True,blank=True)),
        ]),
        migrations.CreateModel(name="PostProofChallenge",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("public_id",models.UUIDField(default=uuid.uuid4,unique=True,editable=False)),
            ("visit",models.ForeignKey(to="operations.patrolvisit",on_delete=deletion.PROTECT,related_name="post_proofs")),
            ("device",models.ForeignKey(to="operations.postverifierdevice",on_delete=deletion.PROTECT,related_name="challenges")),
            ("issued_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
            ("issued_at",models.DateTimeField(default=django.utils.timezone.now)),
            ("expires_at",models.DateTimeField()),
            ("consumed_at",models.DateTimeField(null=True,blank=True)),
            ("signature",models.CharField(max_length=86,blank=True)),
        ],options={"constraints":[models.UniqueConstraint(fields=["visit"],condition=models.Q(consumed_at__isnull=False),name="one_verified_post_proof_per_visit")],
            "indexes":[models.Index(fields=["visit","issued_at"],name="post_proof_visit_issued_idx")]}),
    ]
