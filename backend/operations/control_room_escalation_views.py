"""Manager-only incident reassignment escalation inbox, live role-scoped and audited."""
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .models import AuditEvent, ControlRoomAssignmentEscalation

MANAGER_ROLES = {"admin", "executive", "operations", "supervisor"}


def _scopes(user):
    return management_scopes(user, MANAGER_ROLES)


def _can_manage(user, case):
    org_ids, branches = _scopes(user)
    return (case.incident.organisation_id in org_ids
            or case.incident.branch_id in branches)


def _records(user):
    org_ids, branches = _scopes(user)
    return ControlRoomAssignmentEscalation.objects.filter(
        Q(case__incident__organisation_id__in=org_ids)
        | Q(case__incident__branch_id__in=branches)
    ).select_related(
        "case", "case__incident", "case__incident__site",
        "case__incident__branch", "case__assigned_to", "acknowledged_by",
    )


def _serialize(record):
    case = record.case
    return {
        "id": record.pk, "case_id": case.pk,
        "organisation": case.incident.organisation_id,
        "branch": case.incident.branch_id,
        "branch_name": case.incident.branch.name,
        "reference": case.incident.reference,
        "title": case.incident.title,
        "severity": case.incident.severity,
        "site_name": case.incident.site.name,
        "reason": record.reason, "generation": record.generation,
        "created_at": record.created_at.isoformat(),
        "cleared_at": record.cleared_at.isoformat() if record.cleared_at else None,
        "acknowledged_at": record.acknowledged_at.isoformat() if record.acknowledged_at else None,
        "acknowledged_by": record.acknowledged_by.get_username() if record.acknowledged_by_id else None,
        "acknowledgment_note": record.acknowledgment_note,
        "hq_due_at": record.hq_due_at.isoformat() if record.hq_due_at else None,
        "hq_escalated_at": record.hq_escalated_at.isoformat() if record.hq_escalated_at else None,
        "hq_inbox_recipients": record.hq_inbox_recipients,
        "assignment_status": case.assignment_status, "case_state": case.state,
        "assigned_name": case.assigned_to.full_name if case.assigned_to_id else None,
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def escalation_queue(request):
    qs = _records(request.user)
    for param, lookup in [
        ("organisation", "case__incident__organisation_id"),
        ("branch", "case__incident__branch_id"),
    ]:
        value = request.query_params.get(param)
        if value:
            if not value.isdecimal():
                raise ValidationError({param: "Invalid identifier."})
            qs = qs.filter(**{lookup: int(value)})
    status = request.query_params.get("status", "active")
    if status == "active":
        qs = qs.filter(cleared_at__isnull=True)
    elif status != "all":
        raise ValidationError({"status": "Choose active or all."})
    return Response({
        "results": [_serialize(record) for record in qs.order_by("-created_at", "-pk")[:200]],
        "as_of": timezone.now().isoformat(), "limit": 200,
        "notice": "Internal reassignment review only; an acknowledgment does not assign a replacement.",
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def acknowledge_escalation(request, escalation_id):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit JSON with a review note."})
    note = request.data.get("note")
    if not isinstance(note, str) or not 10 <= len(note.strip()) <= 700:
        raise ValidationError({"note": "Write 10–700 characters explaining your escalation review."})
    note = note.strip()
    with transaction.atomic():
        record = get_object_or_404(
            ControlRoomAssignmentEscalation.objects.select_for_update(),
            pk=escalation_id,
        )
        case = record.case
        if not _can_manage(request.user, case):
            return Response({"detail": "Escalation not found."}, status=404)
        if case.assigned_to_id and case.assigned_to.user_id == request.user.pk:
            return Response({"detail": "Responders cannot independently review their own escalation."}, status=403)
        if record.cleared_at is not None:
            return Response({"detail": "This escalation was already cleared by reassignment."}, status=409)
        if record.acknowledged_at is not None:
            return Response({"detail": "This escalation was already acknowledged."}, status=409)
        record.acknowledged_at = timezone.now()
        record.acknowledged_by = request.user
        record.acknowledgment_note = note
        record.save(update_fields=["acknowledged_at", "acknowledged_by", "acknowledgment_note"])
        AuditEvent.objects.create(
            actor=request.user, organisation_id=case.incident.organisation_id,
            action="control_room_assignment_escalation_reviewed",
            resource="ControlRoomAssignmentEscalation", resource_id=str(record.pk),
            changes={
                "branch_id": case.incident.branch_id, "case_id": case.pk,
                "generation": record.generation, "note": note,
                "reviewed_at": record.acknowledged_at.isoformat(),
                "assignment_unchanged": True,
            },
        )
    return Response({"ok": True, "escalation": _serialize(record)})
