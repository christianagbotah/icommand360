"""Safe branch/site backup roster administration and case-specific recommendations."""
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .control_room_assignment_service import is_valid_responder
from .control_room_backup_service import eligible_candidates
from .models import (
    AuditEvent, Branch, ControlRoomBackupResponder, ControlRoomCase,
    Employee, Site,
)

ROLES = {"admin", "executive", "operations", "supervisor"}


def _can_manage(user, org_id, branch_id):
    orgs, branches = management_scopes(user, ROLES)
    return org_id in orgs or branch_id in branches


def _strict_id(data, key, required=True):
    value=data.get(key)
    if not required and value is None:
        return None
    if type(value) is not int or value < 1:
        raise ValidationError({key:"Provide a positive integer identifier."})
    return value


def _note(data):
    value=data.get("note")
    if not isinstance(value,str) or not 10<=len(value.strip())<=700:
        raise ValidationError({"note":"Document this roster change in 10–700 characters."})
    return value.strip()


def _scoped_branch(user, org_id, branch_id):
    if not _can_manage(user,org_id,branch_id):
        return None
    return Branch.objects.filter(
        pk=branch_id, organisation_id=org_id,status="active"
    ).first()


def _site(org_id, branch_id, site_id):
    if site_id is None:
        return None
    return get_object_or_404(
        Site,pk=site_id,organisation_id=org_id,branch_id=branch_id,status="active"
    )


def _row(item):
    return {
        "id":item.pk,"organisation":item.organisation_id,"branch":item.branch_id,
        "site":item.site_id,"site_name":item.site.name if item.site_id else None,
        "employee":item.employee_id,"employee_name":item.employee.full_name,
        "priority":item.priority,"active":item.active,
        "updated_at":item.updated_at.isoformat(),
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def backup_options(request):
    raw=request.query_params.get("organisation")
    if not raw or not raw.isdecimal():
        raise ValidationError({"organisation":"Choose an organisation."})
    org_id=int(raw)
    orgs,branches=management_scopes(request.user,ROLES)
    available=Branch.objects.filter(organisation_id=org_id,status="active")
    if org_id not in orgs:
        available=available.filter(id__in=branches)
    branch_list=list(available.order_by("-is_head_office","name").values(
        "id","name","code"
    )[:150])
    allowed=[x["id"] for x in branch_list]
    sites=Site.objects.filter(
        organisation_id=org_id,branch_id__in=allowed,status="active"
    ).order_by("name").values("id","name","branch_id")[:500]
    return Response({
        "branches":branch_list,"sites":list(sites),
        "notice":"Roster eligibility is checked again when an assignment is submitted.",
    })


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def backups(request):
    if request.method=="GET":
        raw_org=request.query_params.get("organisation","")
        raw_branch=request.query_params.get("branch","")
        if not raw_org.isdecimal() or not raw_branch.isdecimal():
            raise ValidationError({"detail":"Choose an organisation and branch."})
        org_id,branch_id=int(raw_org),int(raw_branch)
        if not _scoped_branch(request.user,org_id,branch_id):
            return Response({"detail":"Branch backup roster not found."},status=404)
        site_param=request.query_params.get("site")
        rows=ControlRoomBackupResponder.objects.filter(
            organisation_id=org_id,branch_id=branch_id,active=True
        )
        if site_param:
            if not site_param.isdecimal():
                raise ValidationError({"site":"Invalid site."})
            site=_site(org_id,branch_id,int(site_param))
            rows=rows.filter(site_id=site.pk)
        else:
            rows=rows.filter(site__isnull=True)
        people=eligible_candidates(org_id,branch_id,limit=200)
        eligible_ids={x["id"] for x in people}
        # Branch-wide eligibility is also required for site-scoped rosters.
        return Response({
            "results":[{**_row(x),"eligible_now":x.employee_id in eligible_ids}
                for x in rows.select_related("employee","site").order_by("priority","pk")[:100]],
            "notice":"Ranked recommendations are not confirmation of availability or dispatch.",
        })

    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Submit a JSON object."})
    data=request.data
    org_id=_strict_id(data,"organisation")
    branch_id=_strict_id(data,"branch")
    employee_id=_strict_id(data,"employee")
    site_id=_strict_id(data,"site",required=False)
    priority=data.get("priority")
    if type(priority) is not int or not 1<=priority<=10:
        raise ValidationError({"priority":"Choose a rank from 1 to 10."})
    note=_note(data)
    branch=_scoped_branch(request.user,org_id,branch_id)
    if branch is None:
        return Response({"detail":"Branch backup roster not found."},status=404)
    site=_site(org_id,branch_id,site_id)
    person=get_object_or_404(
        Employee.objects.select_related("user"),pk=employee_id,
        organisation_id=org_id,branch_id=branch_id
    )
    from types import SimpleNamespace
    scope=SimpleNamespace(incident=SimpleNamespace(
        organisation_id=org_id,branch_id=branch_id
    ))
    if not is_valid_responder(person,scope):
        raise ValidationError({"employee":"Responder must have active login and branch management access."})
    try:
        with transaction.atomic():
            # Serialize concurrent roster changes in this branch. The partial
            # unique constraints also prevent duplicate ranks and staff.
            Branch.objects.select_for_update().get(pk=branch_id)
            current=ControlRoomBackupResponder.objects.filter(
                branch=branch,site=site,employee=person,active=True
            ).first()
            conflict=ControlRoomBackupResponder.objects.filter(
                branch=branch,site=site,priority=priority,active=True
            )
            if current:
                conflict=conflict.exclude(pk=current.pk)
            if conflict.exists():
                return Response({"detail":"That backup priority is already assigned in this roster."},status=409)
            if current:
                current.priority=priority
                current.updated_by=request.user
                current.full_clean()
                current.save(update_fields=["priority","updated_by","updated_at"])
                created=False
                item=current
            else:
                item=ControlRoomBackupResponder(
                    organisation_id=org_id,branch=branch,site=site,
                    employee=person,priority=priority,active=True,
                    updated_by=request.user,
                )
                item.full_clean()
                item.save()
                created=True
            AuditEvent.objects.create(
                actor=request.user,organisation_id=org_id,
                action="control_room_backup_saved",
                resource="ControlRoomBackupResponder",resource_id=str(item.pk),
                changes={
                    "branch_id":branch_id,"site_id":site_id,
                    "employee_id":employee_id,"priority":priority,
                    "created":created,"note":note,
                    "automatic_dispatch":False,
                },
            )
    except IntegrityError:
        return Response({"detail":"Backup roster changed concurrently; refresh and try again."},status=409)
    return Response({"ok":True,"backup":_row(item)},status=201 if created else 200)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def disable_backup(request, backup_id):
    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Provide a documented reason."})
    note=_note(request.data)
    with transaction.atomic():
        # Lock branch before target, matching the roster write path.
        row=get_object_or_404(ControlRoomBackupResponder,pk=backup_id)
        Branch.objects.select_for_update().get(pk=row.branch_id)
        row=ControlRoomBackupResponder.objects.select_for_update().get(pk=backup_id)
        if not _scoped_branch(request.user,row.organisation_id,row.branch_id):
            return Response({"detail":"Backup entry not found."},status=404)
        if not row.active:
            return Response({"detail":"Backup entry already inactive."},status=409)
        row.active=False
        row.updated_by=request.user
        row.save(update_fields=["active","updated_by","updated_at"])
        AuditEvent.objects.create(
            actor=request.user,organisation_id=row.organisation_id,
            action="control_room_backup_disabled",
            resource="ControlRoomBackupResponder",resource_id=str(row.pk),
            changes={
                "branch_id":row.branch_id,"site_id":row.site_id,
                "employee_id":row.employee_id,"note":note,
            },
        )
    return Response({"ok":True,"backup":_row(row)})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def case_backups(request):
    raw=request.query_params.get("case")
    if not raw or not raw.isdecimal():
        raise ValidationError({"case":"Choose a control-room case."})
    case=get_object_or_404(
        ControlRoomCase.objects.select_related("incident","incident__site"),
        pk=int(raw),
    )
    incident=case.incident
    if (not incident.branch_id or incident.branch.organisation_id!=incident.organisation_id
            or incident.site.organisation_id!=incident.organisation_id or incident.site.branch_id!=incident.branch_id
            or not _can_manage(request.user,incident.organisation_id,incident.branch_id)):
        return Response({"detail":"Case not found."},status=404)
    return Response({
        "case":case.pk,
        "results":eligible_candidates(
            case.incident.organisation_id,case.incident.branch_id,
            case.incident.site_id,exclude_id=case.assigned_to_id if case.assignment_generation else None,
        ),
        "notice":"Backup ranking is advisory. Select a responder and document the assignment. Physical availability is unverified.",
    })
