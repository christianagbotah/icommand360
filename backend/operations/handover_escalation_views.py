"""Scoped human-reviewed handover escalation; no automatic emergency dispatch."""
from django.db import transaction
from django.db.models import Q, F
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .control_room_views import CONTROL_ROLES, _record
from .control_room_alert_service import set_deadlines
from .models import AuditEvent, ControlRoomCase, HandoverEscalation, Incident, ShiftHandover
from .shift_handover_views import _visible, _id, _txt, _guard_grant

UNRESOLVED = (Incident.Status.OPEN, Incident.Status.INVESTIGATING)


def response(data, status=200):
    r = Response(data, status=status)
    r["Cache-Control"] = "private, no-store"
    return r


def _manager(user, h):
    if not user.is_active:
        return False
    orgs, branches = management_scopes(user, CONTROL_ROLES)
    return h.organisation_id in orgs or h.branch_id in branches


def _active_scope(h):
    return (h.branch.status == "active" and h.site.status == "active"
            and h.branch.organisation_id == h.organisation_id
            and h.site.organisation_id == h.organisation_id
            and h.site.branch_id == h.branch_id)


def _independent(user, item):
    h = item.handover
    return (_manager(user, h) and user.pk not in (
        item.requested_by_id, h.initiated_by_id, h.receiver_id,
        h.outgoing.employee.user_id, h.incoming.employee.user_id,
    ))


def _may_request(user, h):
    return (_manager(user, h) or
            (h.initiated_by_id == user.pk and _guard_grant(user, h.outgoing)) or
            _guard_grant(user, h.incoming))


def _snapshot_ids(h):
    return [x["id"] for x in h.incident_snapshot if isinstance(x, dict)
            and type(x.get("id")) is int and x["id"] > 0][:50]


def _incidents(h):
    return Incident.objects.filter(
        pk__in=_snapshot_ids(h), organisation_id=h.organisation_id,
        branch_id=h.branch_id, site_id=h.site_id, status__in=UNRESOLVED,
    )


def _row(item, user):
    # Participant view exposes only state and the incident reference already in
    # their briefing; managerial notes and case details require control access.
    manager = _manager(user, item.handover)
    return {
        "id": item.pk, "handover": item.handover_id,
        "incident": item.incident_id, "reference": item.incident.reference,
        "state": item.state, "created_at": item.created_at.isoformat(),
        "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review": item.state == "pending" and _independent(user, item),
        **({"reason": item.reason, "review_note": item.review_note,
            "case": item.case_id, "site_name": item.handover.site.name,
            "branch_name": item.handover.branch.name} if manager else {}),
    }


def _audit(item, user, action):
    AuditEvent.objects.create(
        actor=user, organisation_id=item.handover.organisation_id,
        resource="HandoverEscalation", resource_id=str(item.pk),
        action="handover_escalation_" + action,
        changes={"handover_id": item.handover_id, "incident_id": item.incident_id,
                 "branch_id": item.handover.branch_id, "case_id": item.case_id,
                 "state": item.state, "reason": item.reason if action == "requested" else item.review_note,
                 "internal_coordination_only": True},
    )


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def handover_escalations(request, handover_id):
    user = request.user
    if not user.is_active:
        return response({"detail": "Handover not found."}, 404)
    with transaction.atomic():
        h = ShiftHandover.objects.select_for_update().filter(pk=handover_id).first()
        if h is None or not _visible(user).filter(pk=handover_id).exists():
            return response({"detail": "Handover not found."}, 404)
        if not _active_scope(h):
            return response({"detail": "Handover scope is inactive."}, 409)
        if request.method == "GET":
            existing = HandoverEscalation.objects.filter(
                handover=h, incident__organisation_id=h.organisation_id,
                incident__branch_id=h.branch_id, incident__site_id=h.site_id,
            ).select_related("incident", "handover")
            candidates = _incidents(h).exclude(pk__in=existing.values("incident_id"))
            return response({
                "results": [_row(x, user) for x in existing],
                "candidates": list(candidates.values("id", "reference", "title").order_by("pk"))
                if h.status != ShiftHandover.Status.APPROVED and _may_request(user, h) else [],
            })
        if not isinstance(request.data, dict):
            raise ValidationError({"detail": "Submit a JSON object."})
        incident_id = _id(request.data.get("incident"), "incident")
        reason = _txt(request.data.get("reason"), "reason", minimum=10, maximum=700)
        if h.status == ShiftHandover.Status.APPROVED:
            return response({"detail": "Approved handovers cannot initiate this escalation."}, 409)
        # Only a current participant or independently scoped control manager.
        # _visible also accepts HR management; HR-only grants do not authorize
        # control-room escalation unless the user is a current guard participant.
        if not _may_request(user, h):
            return response({"detail": "Control-room escalation access required."}, 403)
        incident = _incidents(h).select_for_update().filter(pk=incident_id).first()
        if incident is None:
            return response({"detail": "Choose an unresolved incident from this handover's original briefing."}, 409)
        item, created = HandoverEscalation.objects.get_or_create(
            handover=h, incident=incident, defaults={"requested_by": user, "reason": reason})
        if not created:
            return response({"detail": "An escalation already exists for this handover and incident."}, 409)
        _audit(item, user, "requested")
        return response(_row(item, user), 201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def review_queue(request):
    if not request.user.is_active:
        return response({"results": [], "total": 0})
    orgs, branches = management_scopes(request.user, CONTROL_ROLES)
    qs = HandoverEscalation.objects.filter(
        Q(handover__organisation_id__in=orgs) | Q(handover__branch_id__in=branches),
        handover__branch__organisation_id=F("handover__organisation_id"),
        handover__site__organisation_id=F("handover__organisation_id"),
        handover__site__branch_id=F("handover__branch_id"),
        incident__organisation_id=F("handover__organisation_id"),
        incident__branch_id=F("handover__branch_id"),
        incident__site_id=F("handover__site_id"),
    ).select_related("handover__branch", "handover__site", "incident",
                     "handover__incoming__employee", "handover__outgoing__employee")
    for field in ("organisation", "branch"):
        value = request.query_params.get(field)
        if value is not None:
            if not value.isascii() or not value.isdecimal() or len(value) > 18 or int(value) < 1:
                raise ValidationError({field: "Invalid identifier."})
            qs = qs.filter(**{"handover__"+field+"_id": int(value)})
    state = request.query_params.get("state", "pending")
    if state not in ("pending", "approved", "rejected", "all"):
        raise ValidationError({"state": "Unknown state."})
    if state != "all":
        qs = qs.filter(state=state)
    return response({"results": [_row(x, request.user) for x in qs[:100]], "total": qs.count(), "limit": 100})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review_escalation(request, escalation_id):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit a JSON object."})
    action = request.data.get("action")
    if action not in ("approve", "reject"):
        raise ValidationError({"action": "Choose approve or reject."})
    note = _txt(request.data.get("note"), "note", minimum=10, maximum=700)
    user = request.user
    with transaction.atomic():
        handover_id = HandoverEscalation.objects.filter(pk=escalation_id).values_list("handover_id", flat=True).first()
        if handover_id is None or not user.is_active:
            return response({"detail": "Escalation not found."}, 404)
        h = ShiftHandover.objects.select_for_update().get(pk=handover_id)
        item = HandoverEscalation.objects.select_for_update().get(pk=escalation_id)
        if (not _manager(user, h) or item.incident.organisation_id != h.organisation_id
                or item.incident.branch_id != h.branch_id or item.incident.site_id != h.site_id):
            return response({"detail": "Escalation not found."}, 404)
        if not _independent(user, item):
            return response({"detail": "An independent control-room manager must review."}, 403)
        if item.state != HandoverEscalation.State.PENDING:
            return response({"detail": "Escalation already reviewed."}, 409)
        if action == "approve":
            if not _active_scope(h) or h.status == ShiftHandover.Status.APPROVED:
                return response({"detail": "Handover no longer eligible; reject with explanation."}, 409)
            incident = _incidents(h).select_for_update().filter(pk=item.incident_id).first()
            if incident is None:
                return response({"detail": "Incident no longer unresolved in this scope; reject with explanation."}, 409)
            case = ControlRoomCase.objects.select_for_update().filter(incident=incident).first()
            if case is not None and case.state == ControlRoomCase.State.CLOSED:
                return response({"detail": "Existing control-room case is closed; reject this request."}, 409)
            if case is None:
                case = ControlRoomCase(incident=incident, opened_by=user)
                case.full_clean()
                case.save()
                set_deadlines(case)
                _record(case, user, "opened", f"Independent handover escalation #{item.pk}: {note}")
            else:
                _record(case, user, "note", f"Independent handover escalation #{item.pk}: {note}")
            item.case = case
            item.state = HandoverEscalation.State.APPROVED
        else:
            item.state = HandoverEscalation.State.REJECTED
        item.reviewed_by = user
        item.reviewed_at = timezone.now()
        item.review_note = note
        item.save(update_fields=["case", "state", "reviewed_by", "reviewed_at", "review_note"])
        _audit(item, user, action)
        return response(_row(item, user))
