"""Head-office controlled branch access for existing, tenant-associated users."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import transaction
from django.db.models import Q
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .branch_access import corporate_orgs
from . import tenant_provisioning as admission

BRANCH_ROLES = {"admin", "hr", "finance", "operations", "supervisor", "guard"}


def _hq(request, organisation_id):
    if organisation_id not in corporate_orgs(request.user, {"admin", "executive"}):
        raise PermissionDenied("Head-office administrator or executive authorisation is required.")


def _user_data(user, org_id):
    return {
        "id": user.pk, "username": user.username,
        "name": user.get_full_name() or user.username,
        "email": user.email,
        "employee_number": getattr(getattr(user, "_linked_staff", None), "employee_number", None),
        "grants": [{
            "id": g.pk,"role":g.role,"branch":g.branch_id,"branch_name":g.branch.name if g.branch_id else "Head office",
        } for g in user.cedar_grants.all() if g.organisation_id == org_id and
            not g.region_id and not g.client_id and not g.site_id],
    }


@api_view(["GET"])
def branch_users(request):
    try: organisation_id=int(request.query_params.get("organisation",""))
    except (ValueError, TypeError):raise ValidationError({"organisation":"Select a company."})
    _hq(request,organisation_id)
    # Never offer global user search: only an account already bound to the organisation.
    qs=get_user_model().objects.filter(
        Q(cedar_grants__organisation_id=organisation_id) |
        Q(cedar_employee__organisation_id=organisation_id),
        is_active=True,is_staff=False,is_superuser=False,
    ).distinct().prefetch_related("cedar_grants__branch").order_by("username")[:200]
    users=list(qs)
    employees=models.Employee.objects.filter(organisation_id=organisation_id,user_id__in=[u.pk for u in users])
    by_user={employee.user_id:employee for employee in employees}
    for user in users: user._linked_staff=by_user.get(user.pk)
    return Response([_user_data(u,organisation_id) for u in users])


@api_view(["POST"])
def grant_branch_access(request):
    data=request.data
    try:
        org_id=int(data.get("organisation",""))
        user_id=int(data.get("user",""))
        branch_id=int(data.get("branch",""))
    except (ValueError, TypeError):
        raise ValidationError({"detail":"Select company, existing account and branch."})
    _hq(request,org_id)
    role=str(data.get("role","")).lower()
    if role not in BRANCH_ROLES: raise ValidationError({"role":"Unsupported branch role."})
    if user_id==request.user.pk:
        raise PermissionDenied("You cannot change your own access permissions.")
    with transaction.atomic():
        admission.lock_organisation(org_id)
        _hq(request,org_id)
        branch=models.Branch.objects.filter(pk=branch_id,organisation_id=org_id,status="active").first()
        if not branch:raise ValidationError({"branch":"Select an active branch in this company."})
        user=get_user_model().objects.select_for_update().filter(pk=user_id,is_active=True,
            is_staff=False,is_superuser=False).first()
        if not user:raise ValidationError({"user":"An eligible existing account is required."})
        employee=models.Employee.objects.filter(user=user).first()
        if employee and (employee.organisation_id!=org_id or employee.branch_id!=branch_id):
            raise ValidationError({"user":"The linked employee must belong to this branch. Use the staff transfer workflow first."})
        if models.AccessGrant.objects.filter(user=user).exclude(organisation_id=org_id).exists():
            raise ValidationError({"user":"The account belongs to a different company."})
        if not models.AccessGrant.objects.filter(user=user,organisation_id=org_id).exists() and employee is None:
            raise ValidationError({"user":"Only existing members of this company can receive branch access."})
        if models.AccessGrant.objects.filter(user=user,organisation_id=org_id,branch=branch,role=role,
                region__isnull=True,client__isnull=True,site__isnull=True).exists():
            raise ValidationError({"role":"This access grant already exists."})
        if not models.AccessGrant.objects.filter(user=user,organisation_id=org_id).exists():
            admission.require_capacity(org_id,"accounts")
        grant=models.AccessGrant(user=user,organisation_id=org_id,branch=branch,role=role)
        try:grant.full_clean()
        except ModelValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc,"message_dict") else exc.messages)
        grant.save()
        models.AuditEvent.objects.create(organisation_id=org_id,actor=request.user,action="grant",
            resource="BranchAccessGrant",resource_id=str(grant.pk),
            changes={"user_id":user_id,"branch_id":branch_id,"role":role})
    return Response({"id":grant.pk,"user":user.pk,"username":user.username,"branch":branch_id,"role":role},status=201)


@api_view(["DELETE"])
def revoke_branch_access(request, pk):
    with transaction.atomic():
        grant=models.AccessGrant.objects.select_for_update().select_related("user").filter(pk=pk).first()
        if not grant:raise ValidationError({"grant":"Access grant does not exist."})
        _hq(request,grant.organisation_id)
        if grant.user_id==request.user.pk:
            raise PermissionDenied("You cannot change your own access permissions.")
        if not grant.branch_id or grant.region_id or grant.site_id or grant.client_id:
            raise ValidationError({"grant":"Only branch-wide grants can be revoked in this screen."})
        user_id=grant.user_id
        details={"user_id":user_id,"branch_id":grant.branch_id,"role":grant.role}
        org=grant.organisation_id
        grant.delete()
        models.AuditEvent.objects.create(organisation_id=org,actor=request.user,action="revoke",
            resource="BranchAccessGrant",resource_id=str(pk),changes=details)
    return Response(status=204)
