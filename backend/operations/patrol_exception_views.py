"""Supervisor-only patrol exceptions, reviews and deliberate control-room escalation."""
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .models import AuditEvent, Incident, PatrolException

REVIEW_ROLES = {"admin", "executive", "operations", "supervisor"}


def _permitted(user):
    org_ids, branch_ids = management_scopes(user, REVIEW_ROLES)
    return PatrolException.objects.filter(
        Q(round__route__organisation_id__in=org_ids) |
        Q(round__route__branch_id__in=branch_ids)
    ).select_related(
        "round", "round__officer", "round__route", "round__route__site",
        "round__route__branch", "visit", "visit__checkpoint",
        "acknowledged_by", "resolved_by", "incident"
    )


def _data(item):
    patrol = item.round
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
    if status == "active":
        queryset = queryset.exclude(status=PatrolException.Status.RESOLVED)
    elif status in PatrolException.Status.values:
        queryset = queryset.filter(status=status)
    elif status != "all":
        raise ValidationError({"status": "Choose active, open, acknowledged, resolved or all."})
    # Bounded response for the initial operations dashboard, latest first.
    items = queryset.order_by("-opened_at", "-pk")[:200]
    return Response({
        "results": [_data(item) for item in items],
        "limit": 200, "status_filter": status,
        "as_of": timezone.now().isoformat(),
        "notice": "Server-detected patrol exceptions; no automated SMS, email or push delivery.",
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review_exception(request, exception_id):
    if not isinstance(request.data, dict) or request.data.get("action") not in ("acknowledge", "resolve"):
        raise ValidationError({"action": "Choose acknowledge or resolve."})
    note = _note(request)
    with transaction.atomic():
        item = get_object_or_404(
            _permitted(request.user).select_for_update(), pk=exception_id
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
            _permitted(request.user).select_for_update(), pk=exception_id
        )
        if item.round.officer.user_id == request.user.pk:
            raise PermissionDenied("An officer cannot escalate their own patrol exception.")
        if item.status == PatrolException.Status.RESOLVED:
            return Response({"detail": "Resolved exceptions cannot be escalated."}, status=409)
        if item.incident_id:
            return Response({"detail": "Exception is already linked to an incident."}, status=409)
        patrol = item.round
        route = patrol.route
        incident = Incident(
            organisation=route.organisation, branch=route.branch, site=route.site,
            reference=f"PTRL-EX-{item.pk}",
            title=("Patrol exception: " + route.name)[:220],
            description=(
                "Escalated by a supervisor from an iCommand360 patrol exception. "
                "This report is based on patrol schedules and officer-entered observations; "
                "it does not independently verify physical presence.\n"
                f"Exception: {item.kind}\n"
                f"Patrol: {patrol.pk}, officer: {patrol.officer.full_name}\n"
                f"Detail: {item.description}\n"
                f"Supervisor rationale: {note}"
            ),
            occurred_at=item.opened_at,
            severity=(Incident.Severity.HIGH if item.kind != PatrolException.Kind.CHECKPOINT
                      else Incident.Severity.MEDIUM),
            status=Incident.Status.OPEN,
        )
        incident.full_clean()
        incident.save()
        item.incident = incident
        item.escalated_by = request.user
        item.escalated_at = timezone.now()
        item.save(update_fields=["incident", "escalated_by", "escalated_at"])
        _audit(request.user, item, "patrol_exception_escalated",
               {"incident_id": incident.pk, "reference": incident.reference,
                "rationale": note})
    return Response({"ok": True, "incident_id": incident.pk,
                     "incident_reference": incident.reference}, status=201)
