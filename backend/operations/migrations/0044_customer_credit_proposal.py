from django.conf import settings
from django.db import migrations,models
import django.db.models.deletion as deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies=[("operations","0043_scan_checkpoint"),migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations=[migrations.CreateModel(name="CustomerCreditProposal",fields=[
        ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
        ("invoice",models.ForeignKey(to="operations.invoice",on_delete=deletion.PROTECT,related_name="credit_proposals")),
        ("organisation",models.ForeignKey(to="operations.organisation",on_delete=deletion.PROTECT)),
        ("branch",models.ForeignKey(to="operations.branch",on_delete=deletion.PROTECT)),
        ("submission_id",models.UUIDField()),
        ("snapshot",models.JSONField(default=dict)),
        ("subtotal",models.DecimalField(max_digits=15,decimal_places=2)),
        ("tax",models.DecimalField(max_digits=15,decimal_places=2)),
        ("total",models.DecimalField(max_digits=15,decimal_places=2)),
        ("reason",models.CharField(max_length=700)),
        ("state",models.CharField(max_length=20,default="pending")),
        ("requested_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+")),
        ("requested_at",models.DateTimeField(default=django.utils.timezone.now)),
        ("reviewed_by",models.ForeignKey(to=settings.AUTH_USER_MODEL,on_delete=deletion.PROTECT,related_name="+",null=True,blank=True)),
        ("reviewed_at",models.DateTimeField(null=True,blank=True)),
        ("review_note",models.CharField(max_length=700,blank=True)),
    ],options={"constraints":[
        models.UniqueConstraint(fields=["invoice","submission_id"],name="customer_credit_submission_once"),
        models.UniqueConstraint(fields=["invoice"],condition=models.Q(state="pending"),name="one_pending_customer_credit"),
        models.CheckConstraint(condition=models.Q(subtotal__gte=0,tax__gte=0,total__gt=0,total=models.F("subtotal")+models.F("tax")),name="customer_credit_amounts_balance"),
    ],"indexes":[models.Index(fields=["organisation","branch","state"],name="customer_credit_scope_idx")]})]
