"""Assigned responder's explicit accept/decline actions and private task list.

The responder's decision is separate from a manager's dispatch coordination record.
"""
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .control_room_assignment_service import escalate_assignment, is_valid_responder, responder_availability
from .models import (
    AuditEvent, ControlRoomAssignmentEscalation, ControlRoomCase,
    ControlRoomEvent, Employee,
)


def _permitted(user, case):
    return (case.state == ControlRoomCase.State.ASSIGNED
            and case.assigned_to_id is not None
            and is_valid_responder(case.assigned_to, case, user=user))


def _task(case):
    return {
        "id": case.pk,
        "reference": case.incident.reference,
        "title": case.incident.title,
        "severity": case.incident.severity,
        "site_name": case.incident.site.name,
        "branch_name": case.incident.branch.name,
        "assignment_generation": case.assignment_generation,
        "assignment_status": case.assignment_status,
        "assigned_at": case.assignment_sent_at.isoformat() if case.assignment_sent_at else None,
        "accept_by": case.assignment_due_at.isoformat() if case.assignment_due_at else None,
        "responded_at": case.assignment_responded_at.isoformat() if case.assignment_responded_at else None,
        "notice": "Task acceptance confirms the digital assignment, not physical arrival or dispatch.",
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_assignments(request):
    rows = ControlRoomCase.objects.filter(
        state=ControlRoomCase.State.ASSIGNED, assigned_to__user=request.user
    ).select_related(
        "assigned_to", "assigned_to__user", "incident",
        "incident__site", "incident__branch",
    ).order_by("-assignment_sent_at", "-pk")[:100]
    return Response({
        "results": [_task(case) for case in rows if _permitted(request.user, case)],
        "as_of": timezone.now().isoformat(),
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide_assignment(request, case_id):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Provide JSON with action and note."})
    action = request.data.get("action")
    note = request.data.get("note")
    generation = request.data.get("generation")
    if action not in ("accept", "decline"):
        raise ValidationError({"action": "Choose accept or decline."})
    if type(generation) is not int or generation < 1:
        raise ValidationError({"generation": "Refresh and choose the current assignment."})
    if not isinstance(note, str) or not 10 <= len(note.strip()) <= 1000:
        raise ValidationError({"note": "Provide a 10–1000-character reason or confirmation."})
    note = note.strip()
    with transaction.atomic():
        # Lock only the case row; nullable related joins with SELECT FOR UPDATE
        # are inappropriate on PostgreSQL.
        case = get_object_or_404(
            ControlRoomCase.objects.select_for_update(), pk=case_id,
        )
        if not case.assigned_to_id:
            return Response({"detail": "Assignment not found."}, status=404)
        person=Employee.objects.select_for_update(of=("self",)).select_related("user").get(pk=case.assigned_to_id)
        if person.user_id != request.user.pk:
            return Response({"detail": "Assignment not found."}, status=404)
        case.assigned_to=person
        if not _permitted(request.user, case):
            return Response({"detail": "This assignment is no longer authorized."}, status=403)
        if case.assignment_generation != generation:
            return Response({"detail": "Assignment changed. Refresh your tasks."}, status=409)
        if case.assignment_status != "pending":
            return Response({"detail": "Assignment has already been answered or escalated."}, status=409)
        now = timezone.now()
        if not case.assignment_due_at or now > case.assignment_due_at:
            case.assignment_status = "overdue"
            case.save(update_fields=["assignment_status", "updated_at"])
            escalate_assignment(
                case, ControlRoomAssignmentEscalation.Reason.UNANSWERED, now=now
            )
            return Response({
                "detail": "Acceptance deadline passed. The control room must reassign the task."
            }, status=409)
        availability=responder_availability(case.assigned_to,case,now)
        if action=="accept" and not availability["capacity_available"]:
            return Response({"detail":"Another active response assignment exists. Contact the manager or decline this task."},status=409)
        case.assignment_status = "accepted" if action == "accept" else "declined"
        case.assignment_responded_at = now
        case.save(update_fields=["assignment_status", "assignment_responded_at", "updated_at"])
        event = ControlRoomEvent(
            case=case, actor=request.user, action="responder_" + action, note=note,
            assigned_to=case.assigned_to, recorded_at=now,
        )
        event.full_clean()
        event.save()
        AuditEvent.objects.create(
            actor=request.user, organisation_id=case.incident.organisation_id,
            action="control_room_responder_" + action,
            resource="ControlRoomCase", resource_id=str(case.pk),
            changes={
                "branch_id": case.incident.branch_id, "case_id": case.pk,
                "assignment_generation": generation, "recorded_at": now.isoformat(),
                "note": note, "digital_confirmation_only": True, "availability_at_decision":availability, "event_id":event.pk,
            },
        )
        if action == "decline":
            escalate_assignment(
                case, ControlRoomAssignmentEscalation.Reason.DECLINED, now=now
            )
    response=Response({"ok": True, "task": _task(case),"receipt":{"event_id":event.pk,"generation":generation,"decision":action,"recorded_at":now.isoformat(),"physical_arrival_verified":False}})
    response["Cache-Control"]="private, no-store"
    return response
