"""Role-scoped control-room SLA policy, alert board and in-app message inbox."""
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .control_room_alert_service import DEFAULT_TARGETS
from .models import (
    AccessGrant, AuditEvent, Branch, ControlRoomAlert, ControlRoomInboxMessage,
    ControlRoomSlaPolicy,
)

MANAGER_ROLES = {"admin", "executive", "operations", "supervisor"}


def _scope(user):
    return management_scopes(user, MANAGER_ROLES)


def _manager(user, organisation_id, branch_id):
    orgs, branches = _scope(user)
    return organisation_id in orgs or branch_id in branches


def _filter(queryset, request, *, org_field, branch_field):
    organisation = request.query_params.get("organisation", "")
    branch = request.query_params.get("branch", "")
    if organisation:
        if not organisation.isdecimal():
            raise ValidationError({"organisation": "Invalid company identifier."})
        queryset = queryset.filter(**{org_field: int(organisation)})
    if branch:
        if not branch.isdecimal():
            raise ValidationError({"branch": "Invalid branch identifier."})
        queryset = queryset.filter(**{branch_field: int(branch)})
    return queryset


def _auditable_alerts(user):
    orgs, branches = _scope(user)
    return ControlRoomAlert.objects.filter(
        Q(case__incident__organisation_id__in=orgs) |
        Q(case__incident__branch_id__in=branches)
    ).select_related("case", "case__incident", "case__incident__site", "case__incident__branch")


def _alert_data(item):
    case = item.case
    return {
        "id": item.pk, "case": case.pk,
        "reference": case.incident.reference, "title": case.incident.title,
        "site_name": case.incident.site.name,
        "organisation": case.incident.organisation_id,
        "branch": case.incident.branch_id, "branch_name": case.incident.branch.name,
        "kind": item.kind, "due_at": item.due_at.isoformat(),
        "opened_at": item.opened_at.isoformat(),
        "acknowledged_at": item.acknowledged_at.isoformat() if item.acknowledged_at else None,
        "cleared_at": item.cleared_at.isoformat() if item.cleared_at else None,
        "case_state": case.state,
    }


def _message_allowed(user, case):
    """Always re-check current grants; stale notifications must never leak data."""
    if not user.is_active:
        return False
    if _manager(user, case.incident.organisation_id, case.incident.branch_id):
        return True
    if (case.assigned_to_id and case.assigned_to.user_id == user.pk and
        case.assigned_to.status == "active" and
        case.assigned_to.organisation_id == case.incident.organisation_id and
        case.assigned_to.branch_id == case.incident.branch_id):
        return AccessGrant.objects.filter(
            user=user, organisation_id=case.incident.organisation_id,
            branch_id=case.incident.branch_id, region__isnull=True,
            site__isnull=True, client__isnull=True,
        ).exists()
    return False


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def sla_policies(request):
    if request.method == "GET":
        org = request.query_params.get("organisation", "")
        branch = request.query_params.get("branch", "")
        if not org.isdecimal() or not branch.isdecimal():
            raise ValidationError({"detail": "Choose an operating company and branch."})
        org, branch = int(org), int(branch)
        if not _manager(request.user, org, branch):
            raise PermissionDenied("SLA policy scope is not authorized.")
        get_object_or_404(Branch, pk=branch, organisation_id=org, status="active")
        existing = {p.severity: p for p in ControlRoomSlaPolicy.objects.filter(
            organisation_id=org, branch_id=branch
        )}
        return Response({
            "organisation": org, "branch": branch,
            "results": [{
                "severity": severity,
                "acknowledge_minutes": existing[severity].acknowledge_minutes if severity in existing else defaults[0],
                "response_minutes": existing[severity].response_minutes if severity in existing else defaults[1],
                "custom": severity in existing,
            } for severity, defaults in DEFAULT_TARGETS.items()],
            "note": "Policy changes apply only to future control-room cases.",
        })

    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit a JSON object."})
    data = request.data
    org, branch, severity = data.get("organisation"), data.get("branch"), data.get("severity")
    ack, response = data.get("acknowledge_minutes"), data.get("response_minutes")
    if any(type(v) is not int or v < 1 for v in (org, branch, ack, response)):
        raise ValidationError({"detail": "Provide positive integer identifiers and minute limits."})
    if severity not in DEFAULT_TARGETS or not (1 <= ack <= 1440 and ack <= response <= 2880):
        raise ValidationError({"detail": "Invalid severity or response targets."})
    if not _manager(request.user, org, branch):
        raise PermissionDenied("You cannot change another branch's SLA policy.")
    branch_obj = get_object_or_404(Branch, pk=branch, organisation_id=org, status="active")
    with transaction.atomic():
        policy, _ = ControlRoomSlaPolicy.objects.update_or_create(
            organisation_id=org, branch=branch_obj, severity=severity,
            defaults={
                "acknowledge_minutes": ack, "response_minutes": response,
                "updated_by": request.user,
            },
        )
        policy.full_clean()
        AuditEvent.objects.create(
            actor=request.user, organisation_id=org,
            resource="ControlRoomSlaPolicy", resource_id=str(policy.pk),
            action="control_room_sla_policy_saved",
            changes={
                "branch_id": branch, "severity": severity,
                "acknowledge_minutes": ack, "response_minutes": response,
                "future_cases_only": True,
            },
        )
    return Response({"ok": True, "severity": severity,
                     "acknowledge_minutes": ack, "response_minutes": response})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def alerts(request):
    queryset = _auditable_alerts(request.user)
    queryset = _filter(
        queryset, request,
        org_field="case__incident__organisation_id",
        branch_field="case__incident__branch_id"
    )
    status = request.query_params.get("status", "active")
    if status == "active":
        queryset = queryset.filter(cleared_at__isnull=True)
    elif status != "all":
        raise ValidationError({"status": "Choose active or all."})
    return Response({
        "results": [_alert_data(x) for x in queryset.order_by("-opened_at", "-pk")[:200]],
        "as_of": timezone.now().isoformat(),
        "limit": 200, "notice": "In-app alerts only. No SMS, push, email, or external dispatch.",
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def acknowledge_alert(request, alert_id):
    with transaction.atomic():
        item = get_object_or_404(ControlRoomAlert.objects.select_for_update(), pk=alert_id)
        case = item.case
        if not _manager(request.user, case.incident.organisation_id, case.incident.branch_id):
            return Response({"detail": "Alert not found."}, status=404)
        if item.acknowledged_at:
            return Response({"detail": "Alert already acknowledged."}, status=409)
        item.acknowledged_by = request.user
        item.acknowledged_at = timezone.now()
        item.save(update_fields=["acknowledged_by", "acknowledged_at"])
        AuditEvent.objects.create(
            actor=request.user, organisation_id=case.incident.organisation_id,
            action="control_room_sla_alert_acknowledged",
            resource="ControlRoomAlert", resource_id=str(item.pk),
            changes={"case_id": case.pk, "branch_id": case.incident.branch_id, "kind": item.kind},
        )
    return Response({"ok": True, "alert": _alert_data(item)})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_messages(request):
    # Fetch only the current user's latest rows. Each message is then checked
    # against live grants before serialization (including revoked/moved staff).
    rows = ControlRoomInboxMessage.objects.filter(
        recipient=request.user
    ).select_related(
        "case", "case__incident", "case__incident__branch",
        "case__assigned_to"
    ).order_by("-created_at", "-id")[:200]
    eligible = [item for item in rows if _message_allowed(request.user, item.case)]
    return Response({
        "results": [{
            "id": item.pk, "case": item.case_id,
            "reference": item.case.incident.reference,
            "body": item.body,
            "created_at": item.created_at.isoformat(),
            "read_at": item.read_at.isoformat() if item.read_at else None,
        } for item in eligible],
        "unread": sum(1 for item in eligible if not item.read_at),
        "limit": 200, "notice": "Messages appear only inside iCommand360.",
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def mark_read(request, message_id):
    with transaction.atomic():
        item = get_object_or_404(
            ControlRoomInboxMessage.objects.select_for_update(),
            pk=message_id, recipient=request.user
        )
        if not _message_allowed(request.user, item.case):
            return Response({"detail": "Message not found."}, status=404)
        if item.read_at is None:
            item.read_at = timezone.now()
            item.save(update_fields=["read_at"])
    return Response({"ok": True, "read_at": item.read_at.isoformat()})
