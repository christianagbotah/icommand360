"""Supervisor-only patrol exceptions, reviews and deliberate control-room escalation."""
from django.db import transaction
from django.db.models import F, Q, Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .models import AuditEvent, Incident, PatrolException, ControlRoomCase
from .control_room_views import _record
from .control_room_alert_service import set_deadlines

REVIEW_ROLES = {"admin", "executive", "operations", "supervisor"}


def _permitted(user):
    org_ids, branch_ids = management_scopes(user, REVIEW_ROLES)
    return PatrolException.objects.filter(
        Q(round__route__organisation_id__in=org_ids) |
        Q(round__route__branch_id__in=branch_ids),
        round__route__branch__organisation_id=F("round__route__organisation_id"),
        round__route__site__organisation_id=F("round__route__organisation_id"),
        round__route__site__branch_id=F("round__route__branch_id"),
    ).filter(Q(visit__isnull=True)|Q(visit__round_id=F("round_id"),
        visit__checkpoint__route_id=F("round__route_id"))).filter(
        Q(incident__isnull=True)|Q(incident__organisation_id=F("round__route__organisation_id"),
        incident__branch_id=F("round__route__branch_id"),incident__site_id=F("round__route__site_id"))
    ).select_related(
        "round", "round__officer", "round__route", "round__route__site",
        "round__route__branch", "visit", "visit__checkpoint",
        "acknowledged_by", "resolved_by", "incident", "incident__control_room_case"
    )


def _data(item):
    patrol = item.round
    case=getattr(item.incident,"control_room_case",None) if item.incident_id else None
    return {
        "id": item.pk, "kind": item.kind, "status": item.status,
        "description": item.description, "opened_at": item.opened_at.isoformat(),
        "round_id": patrol.pk, "route_name": patrol.route.name,
        "site_name": patrol.route.site.name,
        "branch": patrol.route.branch_id,
        "branch_name": patrol.route.branch.name,
        "organisation": patrol.route.organisation_id,
        "officer_name": patrol.officer.full_name,
        "scheduled_end": patrol.scheduled_end.isoformat(),
        "checkpoint_name": item.visit.checkpoint.name if item.visit_id else None,
        "review_note": item.review_note,
        "acknowledged_at": item.acknowledged_at.isoformat() if item.acknowledged_at else None,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        "incident": item.incident_id,
        "incident_reference": item.incident.reference if item.incident_id else None,
        "control_room_case":case.pk if case else None,
        "control_room_state":case.state if case else None,
        "escalated_at": item.escalated_at.isoformat() if item.escalated_at else None,
    }


def _note(request, required=True):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit a JSON object."})
    note = request.data.get("note", "")
    if not isinstance(note, str):
        raise ValidationError({"note": "Enter a valid review note."})
    note = note.strip()
    if required and len(note) < 10:
        raise ValidationError({"note": "Please explain your decision in at least 10 characters."})
    if len(note) > 700:
        raise ValidationError({"note": "Maximum 700 characters."})
    return note


def _audit(user, item, action, details):
    AuditEvent.objects.create(
        actor=user, organisation_id=item.round.route.organisation_id,
        resource="PatrolException", resource_id=str(item.pk),
        action=action,
        changes={
            "round_id": item.round_id, "branch_id": item.round.route.branch_id,
            "site_id": item.round.route.site_id, **details,
        },
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def exceptions(request):
    queryset = _permitted(request.user)
    organisation = request.query_params.get("organisation")
    branch = request.query_params.get("branch")
    status = request.query_params.get("status", "active")
    if organisation:
        if not organisation.isdecimal():
            raise ValidationError({"organisation": "Invalid organisation."})
        queryset = queryset.filter(round__route__organisation_id=int(organisation))
    if branch:
        if not branch.isdecimal():
            raise ValidationError({"branch": "Invalid branch."})
        queryset = queryset.filter(round__route__branch_id=int(branch))
    summary={x["status"]:x["n"] for x in queryset.order_by().values("status").annotate(n=Count("pk"))}
    summary["escalated"]=queryset.filter(incident__isnull=False).count()
    if status == "active":
        queryset = queryset.exclude(status=PatrolException.Status.RESOLVED)
    elif status in PatrolException.Status.values:
        queryset = queryset.filter(status=status)
    elif status != "all":
        raise ValidationError({"status": "Choose active, open, acknowledged, resolved or all."})
    raw_page=request.query_params.get("page","1")
    if not raw_page.isascii() or not raw_page.isdecimal() or len(raw_page)>6 or int(raw_page)<1:
        raise ValidationError({"page":"Invalid page."})
    page=int(raw_page);total=queryset.count()
    items = queryset.order_by("-opened_at", "-pk")[(page-1)*25:page*25]
    response=Response({
        "results": [_data(item) for item in items],
        "limit":25,"page":page,"total":total,"summary":summary,"status_filter":status,
        "as_of": timezone.now().isoformat(),
        "notice": "Server-detected patrol exceptions; no automated SMS, email or push delivery.",
    })
    response["Cache-Control"]="private, no-store"
    return response


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review_exception(request, exception_id):
    if not isinstance(request.data, dict) or request.data.get("action") not in ("acknowledge", "resolve"):
        raise ValidationError({"action": "Choose acknowledge or resolve."})
    note = _note(request)
    with transaction.atomic():
        item = get_object_or_404(
            _permitted(request.user).select_for_update(of=("self",)), pk=exception_id
        )
        if item.round.officer.user_id == request.user.pk:
            raise PermissionDenied("An officer cannot approve their own patrol exception.")
        if item.status == PatrolException.Status.RESOLVED:
            return Response({"detail": "This exception is already resolved."}, status=409)
        action = request.data["action"]
        if action == "acknowledge":
            if item.status != PatrolException.Status.OPEN:
                return Response({"detail": "Exception already acknowledged."}, status=409)
            item.status = PatrolException.Status.ACKNOWLEDGED
            item.acknowledged_by = request.user
            item.acknowledged_at = timezone.now()
            fields = ["status", "acknowledged_by", "acknowledged_at"]
        else:
            if item.status != PatrolException.Status.ACKNOWLEDGED:
                return Response({"detail": "Acknowledge the exception before resolving it."}, status=409)
            item.status = PatrolException.Status.RESOLVED
            item.resolved_by = request.user
            item.resolved_at = timezone.now()
            fields = ["status", "resolved_by", "resolved_at"]
        item.review_note = note
        item.save(update_fields=fields + ["review_note"])
        _audit(request.user, item, "patrol_exception_" + action,
               {"review_note": note, "status": item.status})
    return Response({"ok": True, "exception": _data(item)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def escalate_exception(request, exception_id):
    note = _note(request)
    with transaction.atomic():
        item = get_object_or_404(
            _permitted(request.user).select_for_update(of=("self",)), pk=exception_id
        )
        if item.round.officer.user_id == request.user.pk:
            raise PermissionDenied("An officer cannot escalate their own patrol exception.")
        if item.status == PatrolException.Status.RESOLVED:
            return Response({"detail": "Resolved exceptions cannot be escalated."}, status=409)
        patrol=item.round
        route=patrol.route
        if route.branch.status!="active" or route.site.status!="active":
            return Response({"detail":"Active site and branch required for control-room triage."},status=409)
        existing=bool(item.incident_id)
        if existing:
            incident=Incident.objects.select_for_update().get(pk=item.incident_id)
            if (incident.organisation_id,incident.branch_id,incident.site_id)!=(route.organisation_id,route.branch_id,route.site_id):
                return Response({"detail":"Incident scope is inconsistent."},status=409)
            if incident.status not in (Incident.Status.OPEN,Incident.Status.INVESTIGATING):
                return Response({"detail":"Linked incident is no longer open."},status=409)
            if ControlRoomCase.objects.filter(incident=incident).exists():
                return Response({"detail":"Exception already has a control-room case."},status=409)
        else:
            incident=Incident(
                organisation=route.organisation,branch=route.branch,site=route.site,
                reference=f"PTRL-EX-{item.pk}",title=("Patrol exception: "+route.name)[:220],
                description=(
                    "Escalated by a supervisor from an iCommand360 patrol exception. "
                    "This report is based on patrol schedules and officer-entered observations; "
                    "it does not independently verify physical presence.\n"
                    f"Exception: {item.kind}\nPatrol: {patrol.pk}, officer: {patrol.officer.full_name}\n"
                    f"Detail: {item.description}\nSupervisor rationale: {note}"
                ),occurred_at=item.opened_at,
                severity=Incident.Severity.HIGH if item.kind!=PatrolException.Kind.CHECKPOINT else Incident.Severity.MEDIUM,
                status=Incident.Status.OPEN)
            incident.full_clean();incident.save()
            item.incident=incident;item.escalated_by=request.user;item.escalated_at=timezone.now()
            item.save(update_fields=["incident","escalated_by","escalated_at"])
        case=ControlRoomCase(incident=incident,opened_by=request.user)
        case.full_clean();case.save();set_deadlines(case)
        _record(case,request.user,"opened",f"Patrol exception #{item.pk}, round #{patrol.pk}: {note}")
        _audit(request.user,item,"patrol_exception_triaged" if existing else "patrol_exception_escalated",
            {"incident_id":incident.pk,"reference":incident.reference,"case_id":case.pk,
             "rationale":note,"external_dispatch":False})
    return Response({"ok":True,"incident_id":incident.pk,"incident_reference":incident.reference,
                     "case_id":case.pk,"state":case.state},status=201)
