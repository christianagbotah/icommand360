"""Tenant-scoped control-room case intake, assignments and response timeline.

These actions record internal coordination, not confirmation of external dispatch.
"""
from django.db import transaction
from types import SimpleNamespace
from django.db.models import Q, F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .models import (
    AccessGrant, AuditEvent, Branch, ControlRoomCase, ControlRoomEvent,
    Employee, Incident,
)
from .control_room_alert_service import evaluate_case, set_deadlines
from .control_room_assignment_service import create_assignment, is_valid_responder, responder_availability

CONTROL_ROLES = {"admin", "executive", "operations", "supervisor"}
ACTIONS = {
    "acknowledge": (ControlRoomCase.State.QUEUED, ControlRoomCase.State.ACKNOWLEDGED),
    "assign": (ControlRoomCase.State.ACKNOWLEDGED, ControlRoomCase.State.ASSIGNED),
    "start_response": (ControlRoomCase.State.ASSIGNED, ControlRoomCase.State.RESPONDING),
    "contain": (ControlRoomCase.State.RESPONDING, ControlRoomCase.State.CONTAINED),
    "close": (ControlRoomCase.State.CONTAINED, ControlRoomCase.State.CLOSED),
}


def _management_filter(user, org_field="incident__organisation_id", branch_field="incident__branch_id"):
    org_ids, branch_ids = management_scopes(user, CONTROL_ROLES)
    return Q(**{org_field + "__in": org_ids}) | Q(**{branch_field + "__in": branch_ids})


def _can_manage(user, incident):
    return bool(incident.branch_id) and incident.branch.organisation_id==incident.organisation_id and incident.site.organisation_id==incident.organisation_id and incident.site.branch_id==incident.branch_id and (
        incident.organisation_id in management_scopes(user, CONTROL_ROLES)[0]
        or incident.branch_id in management_scopes(user, CONTROL_ROLES)[1]
    )


def _cases(user):
    return ControlRoomCase.objects.filter(_management_filter(user),incident__branch__organisation_id=F("incident__organisation_id"),incident__site__organisation_id=F("incident__organisation_id"),incident__site__branch_id=F("incident__branch_id")).select_related(
        "incident", "incident__site", "incident__branch", "assigned_to",
        "opened_by", "acknowledged_by",
    ).prefetch_related("events", "events__actor", "events__assigned_to")


def _item(case):
    incident = case.incident
    return {
        "id": case.pk, "incident_id": incident.pk,
        "reference": incident.reference, "title": incident.title,
        "severity": incident.severity, "incident_status": incident.status,
        "organisation": incident.organisation_id, "branch": incident.branch_id,
        "branch_name": incident.branch.name if incident.branch_id else "",
        "site_name": incident.site.name, "state": case.state,
        "assigned_to": case.assigned_to_id,
        "assigned_name": case.assigned_to.full_name if case.assigned_to_id else None,
        "assignment_status": case.assignment_status,
        "assignment_generation": case.assignment_generation,
        "assignment_sent_at": case.assignment_sent_at.isoformat() if case.assignment_sent_at else None,
        "assignment_due_at": case.assignment_due_at.isoformat() if case.assignment_due_at else None,
        "assignment_responded_at": case.assignment_responded_at.isoformat() if case.assignment_responded_at else None,
        "opened_at": case.opened_at.isoformat(),
        "acknowledged_at": case.acknowledged_at.isoformat() if case.acknowledged_at else None,
        "responding_at": case.responding_at.isoformat() if case.responding_at else None,
        "contained_at": case.contained_at.isoformat() if case.contained_at else None,
        "closed_at": case.closed_at.isoformat() if case.closed_at else None,
        "ack_due_at": case.ack_due_at.isoformat() if case.ack_due_at else None,
        "response_due_at": case.response_due_at.isoformat() if case.response_due_at else None,
        "events": [
            {"id": e.pk, "action": e.action, "actor": e.actor.get_username(),
             "note": e.note, "recorded_at": e.recorded_at.isoformat(),
             "assigned_to": e.assigned_to_id,
             "assigned_name": e.assigned_to.full_name if e.assigned_to_id else None}
            for e in case.events.all()
        ],
    }


def _audit(actor, case, action, note, extra=None):
    AuditEvent.objects.create(
        actor=actor, organisation_id=case.incident.organisation_id,
        action=action, resource="ControlRoomCase", resource_id=str(case.pk),
        changes={
            "incident_id": case.incident_id,
            "branch_id": case.incident.branch_id,
            "site_id": case.incident.site_id,
            "note": note, **(extra or {}),
        },
    )


def _note(request):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Supply a JSON object."})
    value = request.data.get("note")
    if not isinstance(value, str):
        raise ValidationError({"note": "A written control-room explanation is required."})
    value = value.strip()
    if len(value) < 10 or len(value) > 1000:
        raise ValidationError({"note": "Write 10 to 1000 characters describing the action."})
    return value


def _record(case, actor, action, note, assigned_to=None):
    event = ControlRoomEvent(
        case=case, actor=actor, action=action, note=note, assigned_to=assigned_to
    )
    event.full_clean()
    event.save()
    _audit(actor, case, "control_room_" + action, note, {
        "assigned_to": assigned_to.pk if assigned_to else None, "state": case.state,
        **({"assignment_generation":case.assignment_generation,"availability_at_assignment":responder_availability(assigned_to,case)} if assigned_to and action in ("assign","reassign") else {}),
    })
    return event


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def cases(request):
    if request.method == "GET":
        qs = _cases(request.user)
        org = request.query_params.get("organisation")
        branch = request.query_params.get("branch")
        status = request.query_params.get("status", "active")
        if org:
            if not org.isdecimal(): raise ValidationError({"organisation": "Invalid company."})
            qs = qs.filter(incident__organisation_id=int(org))
        if branch:
            if not branch.isdecimal(): raise ValidationError({"branch": "Invalid branch."})
            qs = qs.filter(incident__branch_id=int(branch))
        if status == "active":
            qs = qs.exclude(state=ControlRoomCase.State.CLOSED)
        elif status in ControlRoomCase.State.values:
            qs = qs.filter(state=status)
        elif status != "all":
            raise ValidationError({"status": "Invalid status filter."})
        selected = list(qs.order_by("-opened_at", "-id")[:150])
        return Response({
            "results": [_item(item) for item in selected], "limit": 150,
            "notice": "Internal response coordination only; no automatic calls or external dispatch.",
            "as_of": timezone.now().isoformat(),
        })

    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Supply a JSON object."})
    raw_id = request.data.get("incident")
    if type(raw_id) is not int or raw_id < 1:
        raise ValidationError({"incident": "Choose a valid incident number."})
    note = _note(request)
    with transaction.atomic():
        incident = get_object_or_404(
            Incident.objects.select_for_update(),
            pk=raw_id
        )
        if not _can_manage(request.user, incident):
            raise PermissionDenied("You cannot open response cases for this incident.")
        if incident.branch.status!="active" or incident.site.status!="active":
            return Response({"detail":"Only active operating branches and sites can open new cases."},status=409)
        if incident.status not in (Incident.Status.OPEN, Incident.Status.INVESTIGATING):
            return Response({"detail": "Only unresolved incidents can enter the control room."}, status=409)
        if incident.site.branch_id != incident.branch_id:
            raise ValidationError({"incident": "The incident site must belong to its operating branch."})
        if ControlRoomCase.objects.filter(incident=incident).exists():
            return Response({"detail": "This incident already has a control-room case."}, status=409)
        case = ControlRoomCase(incident=incident, opened_by=request.user)
        case.full_clean()
        case.save()
        set_deadlines(case)
        _record(case, request.user, "opened", note)
    return Response({"ok": True, "case": _item(_cases(request.user).get(pk=case.pk))}, status=201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def incident_candidates(request):
    qs = Incident.objects.filter(
        _management_filter(
            request.user,
            org_field="organisation_id", branch_field="branch_id"
        ),
        status__in=[Incident.Status.OPEN, Incident.Status.INVESTIGATING],
        branch__status="active",site__status="active", control_room_case__isnull=True,
        branch__organisation_id=F("organisation_id"),site__organisation_id=F("organisation_id"),site__branch_id=F("branch_id"),
    ).select_related("site", "branch")
    org = request.query_params.get("organisation")
    branch = request.query_params.get("branch")
    if org:
        if not org.isdecimal(): raise ValidationError({"organisation": "Invalid company."})
        qs = qs.filter(organisation_id=int(org))
    if branch:
        if not branch.isdecimal(): raise ValidationError({"branch": "Invalid branch."})
        qs = qs.filter(branch_id=int(branch))
    return Response({"results": [
        {
            "id": case.pk, "reference": case.reference,
            "title": case.title, "severity": case.severity,
            "site_name": case.site.name, "branch": case.branch_id,
            "branch_name": case.branch.name,
        } for case in qs.order_by("-occurred_at", "-id")[:150]
    ]})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def available_responders(request):
    org_id = request.query_params.get("organisation")
    branch_id = request.query_params.get("branch")
    if not org_id or not branch_id or not org_id.isdecimal() or not branch_id.isdecimal():
        raise ValidationError({"detail": "Choose a company and branch."})
    org_id, branch_id = int(org_id), int(branch_id)
    scopes, branches = management_scopes(request.user, CONTROL_ROLES)
    if (org_id not in scopes and branch_id not in branches) or not Branch.objects.filter(pk=branch_id,organisation_id=org_id,status="active").exists():
        raise PermissionDenied("No responder-management access for this branch.")
    # Only show people who can actually acknowledge an assignment via their own account.
    scope = SimpleNamespace(incident=SimpleNamespace(
        organisation_id=org_id, branch_id=branch_id
    ))
    employees = Employee.objects.filter(
        organisation_id=org_id, branch_id=branch_id, status=Employee.Status.ACTIVE,
        role__in=[Employee.Role.CONTROL, Employee.Role.SUPERVISOR],
        user__is_active=True,
    ).select_related("user").order_by("first_name", "last_name")[:150]
    return Response({
        "results": [{"id": person.pk, "name": person.full_name, "role": person.role, **responder_availability(person,scope)}
                    for person in employees if is_valid_responder(person, scope)][:100],
        "notice": "Digital assignment does not constitute confirmation of field response.",
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def case_action(request, case_id):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Supply a JSON object."})
    action = request.data.get("action")
    if action not in (*ACTIONS.keys(), "note", "reassign"):
        raise ValidationError({"action": "Choose a supported response action."})
    note = _note(request)
    with transaction.atomic():
        # Lock only the case row. Outer-joining nullable assignees/branch with FOR UPDATE
        # fails on PostgreSQL; recheck access under the same transaction.
        case = get_object_or_404(
            ControlRoomCase.objects.select_for_update(), pk=case_id
        )
        if not _can_manage(request.user, case.incident):
            return Response({"detail": "Control-room case not found."}, status=404)
        if case.state == ControlRoomCase.State.CLOSED:
            return Response({"detail": "This control-room case is already closed."}, status=409)

        if action in ("assign","reassign","start_response") and (case.incident.branch.status!="active" or case.incident.site.status!="active"):
            return Response({"detail":"New response assignments require an active branch and site."},status=409)
        person = None
        now = timezone.now()
        # Preserve SLA breaches that occurred before this action (even if a scan
        # was delayed) using immutable original timestamps.
        evaluate_case(case, now=now)
        if action == "reassign":
            if case.state != ControlRoomCase.State.ASSIGNED:
                return Response({"detail": "Only assigned cases can be reassigned."}, status=409)
            raw = request.data.get("assigned_to")
            if type(raw) is not int or raw < 1:
                raise ValidationError({"assigned_to": "Choose a replacement responder."})
            person = get_object_or_404(
                Employee.objects.select_for_update(of=("self",)).select_related("user"),
                pk=raw, organisation_id=case.incident.organisation_id,
                branch_id=case.incident.branch_id,
            )
            if person.pk == case.assigned_to_id and case.assignment_generation > 0:
                raise ValidationError({"assigned_to": "Select a different responder."})
            if not is_valid_responder(person, case):
                raise ValidationError({"assigned_to": "Replacement must have active branch access and a login."})
            if not responder_availability(person,case,now)["capacity_available"]:
                return Response({"detail":"Responder already has an active response assignment."},status=409)
            create_assignment(case, person, now=now)
            _record(case, request.user, "reassign", note, assigned_to=person)
        elif action in ACTIONS:
            required_state, next_state = ACTIONS[action]
            if case.state != required_state:
                return Response({
                    "detail": f"Action {action} requires current state {required_state}."
                }, status=409)

            if action == "assign":
                raw = request.data.get("assigned_to")
                if type(raw) is not int or raw < 1:
                    raise ValidationError({"assigned_to": "Select a response officer."})
                person = get_object_or_404(
                    Employee.objects.select_for_update(of=("self",)).select_related("user"), pk=raw,
                    organisation_id=case.incident.organisation_id,
                    branch_id=case.incident.branch_id,
                )
                if not is_valid_responder(person, case):
                    raise ValidationError({"assigned_to": "An active branch responder login and access grant are required."})
                if not responder_availability(person,case,now)["capacity_available"]:
                    return Response({"detail":"Responder already has an active response assignment."},status=409)
                case.assigned_to = person
            elif action == "acknowledge":
                case.acknowledged_by = request.user
                case.acknowledged_at = now
            elif action == "start_response":
                if not case.assigned_to_id:
                    raise ValidationError({"detail": "Assign an officer before starting response."})
                responder=Employee.objects.select_for_update(of=("self",)).select_related("user").get(pk=case.assigned_to_id)
                case.assigned_to=responder
                if not is_valid_responder(responder, case):
                    raise ValidationError({"assigned_to": "Assigned responder is no longer authorized in this branch."})
                if case.assignment_status != "accepted":
                    return Response({"detail": "Assigned responder must explicitly accept before response may begin."}, status=409)
                if not responder_availability(responder,case,now)["capacity_available"]:
                    return Response({"detail":"Another active response assignment exists."},status=409)
                case.responding_at = now
            elif action == "contain":
                case.contained_at = now
            elif action == "close":
                case.closed_at = now
            case.state = next_state
            case.full_clean()
            case.save()
            if action == "assign":
                create_assignment(case, person, now=now)
            evaluate_case(case, now=now)
        if action != "reassign":
            _record(case, request.user, action, note, assigned_to=person)
    return Response({"ok": True, "case": _item(_cases(request.user).get(pk=case.pk))})
