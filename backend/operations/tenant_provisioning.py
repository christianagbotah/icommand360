"""Optional admission checks for reviewed provisioning paths, not runtime licensing."""
from zoneinfo import ZoneInfo
from django.conf import settings
from django.db import connection
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .models import AccessGrant, Branch, Employee, Organisation, TenantPlanProposal
from .provisioning_policy import admission_error, term_status

GHANA = ZoneInfo("Africa/Accra")


def enabled():
    return settings.IC_TENANT_PROVISIONING_LIMITS_ENABLED


def lock_organisation(organisation_id):
    if not enabled():
        return
    if not connection.in_atomic_block:
        raise RuntimeError("Provisioning checks require a transaction.")
    # NO KEY UPDATE serializes admission and plan decisions while allowing
    # unrelated foreign-key references from duty and incident workflows.
    Organisation.objects.select_for_update(no_key=True).get(pk=organisation_id)


def plan_status(plan):
    if plan is None:
        return "not_configured"
    state=term_status(timezone.localdate(timezone=GHANA),plan.effective_on,plan.expires_on)
    return "invalid" if state=="not_configured" else state


def usage_counts(organisation_id):
    # Count all occupied account seats, including dormant accounts; removal
    # of the last grant frees a seat. Branch/staff reactivation is checked.
    return {
        "branches":Branch.objects.filter(organisation_id=organisation_id,status="active").count(),
        "employees":Employee.objects.filter(organisation_id=organisation_id,status="active").count(),
        "accounts":AccessGrant.objects.filter(organisation_id=organisation_id).values("user_id").distinct().count(),
    }


def require_capacity(organisation_id, kind, increase=1):
    if not enabled() or increase==0:
        return
    if not connection.in_atomic_block:
        raise RuntimeError("Provisioning checks require a transaction.")
    lock_organisation(organisation_id)
    plan=TenantPlanProposal.objects.filter(organisation_id=organisation_id,state="approved").order_by("-reviewed_at","-pk").first()
    if plan is None:
        # Existing uncontracted installations are not automatically converted.
        return
    fields={"branches":"branch_limit","employees":"employee_limit","accounts":"account_limit"}
    count=usage_counts(organisation_id)[kind]
    error=admission_error(enabled=True,state=plan_status(plan),used=count,
        limit=getattr(plan,fields[kind]),increase=increase)
    if error:
        raise ValidationError({"detail":error})
