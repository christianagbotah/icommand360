from django.db import migrations,models


class Migration(migrations.Migration):
    dependencies=[("operations","0042_workforce_review")]
    operations=[migrations.CreateModel(name="ScanCheckpoint",fields=[
        ("key",models.CharField(max_length=64,primary_key=True,serialize=False)),
        ("cursor",models.PositiveBigIntegerField(default=0)),
        ("ceiling",models.PositiveBigIntegerField(default=0)),
        ("cutoff",models.DateTimeField(null=True,blank=True)),
        ("last_completed_at",models.DateTimeField(null=True,blank=True)),
        ("updated_at",models.DateTimeField(auto_now=True)),
    ])]
