from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Branch, Organisation


@receiver(post_save, sender=Organisation, dispatch_uid="icommand360_create_hq_branch")
def ensure_head_office(sender, instance, created, **kwargs):
    if created:
        Branch.objects.get_or_create(
            organisation=instance, code="HQ",
            defaults={"name": "Head Office", "is_head_office": True, "status": "active"},
        )
