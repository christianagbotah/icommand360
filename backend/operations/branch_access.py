"""Branch-level management grants, intentionally excluding regional/site/client scopes."""
from django.db.models import F, Q
from rest_framework.exceptions import PermissionDenied, ValidationError
from . import models


def corporate_orgs(user, roles=None):
    if not user.is_authenticated or not user.is_active: return []
    if user.is_superuser:
        return list(models.Organisation.objects.values_list("id", flat=True))
    qs = models.AccessGrant.objects.filter(
        user=user, branch__isnull=True, region__isnull=True,
        client__isnull=True, site__isnull=True
    )
    if roles: qs = qs.filter(role__in=roles)
    return list(qs.values_list("organisation_id", flat=True).distinct())


def managed_branch_ids(user, roles=None):
    if not user.is_authenticated or not user.is_active: return []
    # Superuser access to branches is via corporate_orgs, never tenant grant.
    if user.is_superuser: return []
    qs = models.AccessGrant.objects.filter(
        user=user, branch__isnull=False, region__isnull=True,
        client__isnull=True, site__isnull=True, branch__status="active",
        branch__organisation_id=F("organisation_id")
    )
    if roles: qs = qs.filter(role__in=roles)
    return list(qs.values_list("branch_id", flat=True).distinct())


def management_scopes(user, roles=None):
    return corporate_orgs(user, roles), managed_branch_ids(user, roles)


def permitted_branch(user, branch, organisation_id, roles):
    """Check a selected branch against permissions without falling through to HQ."""
    if branch is None:
        raise ValidationError({"branch": "Choose the operating branch."})
    if branch.organisation_id != organisation_id:
        raise ValidationError({"branch": "Branch must belong to the selected organisation."})
    orgs, branches = management_scopes(user, roles)
    if organisation_id not in orgs and branch.pk not in branches:
        raise PermissionDenied("You do not have access to this branch.")
    if branch.status != "active":
        raise ValidationError({"branch": "Inactive branches do not accept new records."})


def scoped_filter(user, roles, org_field="organisation_id", branch_field="branch_id"):
    orgs, branches = management_scopes(user, roles)
    return Q(**{org_field+"__in":orgs}) | Q(**{branch_field+"__in":branches})


def dashboard_scope(user, organisation_id, branch_id, roles):
    """Corporate users may view consolidated data; branch users only granted branch."""
    orgs, branches = management_scopes(user, roles)
    if organisation_id in orgs:
        if branch_id is None: return None
        b = models.Branch.objects.filter(pk=branch_id, organisation_id=organisation_id).first()
        if b is None: raise ValidationError({"branch_id":"Unknown branch for this organisation."})
        return b.pk
    owned = list(models.Branch.objects.filter(
        pk__in=branches, organisation_id=organisation_id
    ).values_list("id", flat=True))
    if not owned: raise PermissionDenied("No management access to this organisation.")
    if branch_id is None:
        if len(owned)==1: return owned[0]
        raise ValidationError({"branch_id":"Choose one of your authorised branches."})
    if branch_id not in owned: raise PermissionDenied("Another branch is not available to your account.")
    return branch_id
