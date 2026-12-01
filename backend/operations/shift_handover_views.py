"""Three-party shift handover with branch isolation and immutable audit decisions.

Manual declarations never verify location, physical equipment transfer, incident
resolution, duty attendance, payroll, or CCTV status.
"""
import csv
import io
import uuid
import unicodedata
from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .duty_access import can_attest
from .models import (
    AccessGrant, AuditEvent, Branch, Employee, Incident, ShiftAssignment, ShiftHandover,
    ShiftHandoverFollowupPolicy,
)

SUPERVISOR_ROLES = {"supervisor", "operations", "hr", "admin", "executive"}
LIVE = {ShiftHandover.Status.PENDING_RECEIVER, ShiftHandover.Status.PENDING_SUPERVISOR}
ALREADY_FINALIZED = LIVE | {ShiftHandover.Status.APPROVED}
EQUIPMENT_CONDITIONS = {"good", "worn", "faulty", "missing"}
MAX_ROWS = 30
# Initial *illustrative* review windows, not contractual, certified SLAs.
RECEIVER_FOLLOWUP = timedelta(minutes=30)
SUPERVISOR_FOLLOWUP = timedelta(hours=2)
FOLLOWUP_FILTERS = {"overdue_receiver", "overdue_supervisor", "overdue_all"}


def _effective_followup_policy(organisation_id, branch_id):
    policies = list(ShiftHandoverFollowupPolicy.objects.filter(
        organisation_id=organisation_id,
    ).filter(Q(branch_id=branch_id) | Q(branch__isnull=True)).order_by(
        "-branch_id"
    ))
    for policy in policies:
        if branch_id is not None and policy.branch_id == branch_id:
            return policy.receiver_minutes, policy.supervisor_minutes, "branch"
    for policy in policies:
        if policy.branch_id is None:
            return policy.receiver_minutes, policy.supervisor_minutes, "company"
    return 30, 120, "built_in"


def _followup(h):
    """Persisted due times for new cases, stable legacy defaults for old ones."""
    if h.status == ShiftHandover.Status.PENDING_RECEIVER:
        due = (h.receiver_followup_due_at or
               max(h.created_at, h.incoming.shift.starts_at) + RECEIVER_FOLLOWUP)
    elif h.status == ShiftHandover.Status.PENDING_SUPERVISOR:
        due = (h.supervisor_followup_due_at or
               (h.received_at + SUPERVISOR_FOLLOWUP if h.received_at else None))
    else:
        due = None
    return due, bool(due and due < timezone.now())


def _overdue_queryset(qs, state, now):
    receiver = (
        Q(status=ShiftHandover.Status.PENDING_RECEIVER,
          receiver_followup_due_at__lt=now)
        | Q(status=ShiftHandover.Status.PENDING_RECEIVER,
            receiver_followup_due_at__isnull=True,
            created_at__lt=now - RECEIVER_FOLLOWUP,
            incoming__shift__starts_at__lt=now - RECEIVER_FOLLOWUP)
    )
    supervisor = (
        Q(status=ShiftHandover.Status.PENDING_SUPERVISOR,
          supervisor_followup_due_at__lt=now)
        | Q(status=ShiftHandover.Status.PENDING_SUPERVISOR,
            supervisor_followup_due_at__isnull=True,
            received_at__lt=now - SUPERVISOR_FOLLOWUP)
    )
    if state == "overdue_receiver":
        return qs.filter(receiver)
    if state == "overdue_supervisor":
        return qs.filter(supervisor)
    if state == "overdue_all":
        return qs.filter(receiver | supervisor)
    return qs



def _id(value, field):
    if type(value) is not int or value < 1 or value > 2**63-1:
        raise ValidationError({field: "Provide a positive numeric identifier."})
    return value


def _txt(value, field, *, minimum=0, maximum=700):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ValidationError({field: f"Provide {minimum}–{maximum} characters."})
    return value.strip()


def _equipment(data):
    if not isinstance(data, list) or len(data) > 20:
        raise ValidationError({"equipment_manifest": "Provide at most 20 declared equipment items."})
    result = []
    for item in data:
        if not isinstance(item, dict):
            raise ValidationError({"equipment_manifest": "Each equipment entry must be a structured object."})
        name = _txt(item.get("name"), "equipment_manifest.name", minimum=2, maximum=100)
        qty = _id(item.get("quantity"), "equipment_manifest.quantity")
        if qty > 10000:
            raise ValidationError({"equipment_manifest.quantity": "Quantity cannot exceed 10,000."})
        condition = item.get("condition")
        if condition not in EQUIPMENT_CONDITIONS:
            raise ValidationError({"equipment_manifest.condition": "Choose good, worn, faulty or missing."})
        note = _txt(item.get("note", ""), "equipment_manifest.note", maximum=200)
        result.append({"name": name, "quantity": qty, "condition": condition, "note": note})
    return result


def _manager_scopes(user):
    return management_scopes(user, SUPERVISOR_ROLES)


def _guard_grant(user, assignment):
    return bool(assignment.shift.branch_id) and can_attest(user, assignment)


def _valid_pair(outgoing, incoming):
    a, b = outgoing.shift, incoming.shift
    return (
        outgoing.pk != incoming.pk
        and outgoing.employee_id != incoming.employee_id
        and a.site_id == b.site_id
        and a.organisation_id == b.organisation_id
        and a.branch_id is not None
        and a.branch_id == b.branch_id
        and b.starts_at > a.starts_at
        and a.ends_at - timedelta(hours=6) <= b.starts_at <= a.ends_at + timedelta(hours=6)
    )


def _within_creation_window(outgoing):
    now = timezone.now()
    return now - timedelta(hours=72) <= outgoing.shift.ends_at <= now + timedelta(hours=12)


def _can_review(user, handover, scopes=None):
    orgs, branches = scopes if scopes is not None else _manager_scopes(user)
    return (user.is_active
            and (handover.organisation_id in orgs or handover.branch_id in branches)
            and user.pk not in (handover.initiated_by_id, handover.receiver_id,
                                handover.incoming.employee.user_id))


def _prior_rejected_id(h):
    """An earlier rejected attempt for this outgoing assignment; source retained."""
    return _structural_handovers().filter(
        outgoing_id=h.outgoing_id, organisation_id=h.organisation_id, branch_id=h.branch_id, site_id=h.site_id,
        status=ShiftHandover.Status.REJECTED,
    ).filter(
        Q(created_at__lt=h.created_at)
        | Q(created_at=h.created_at, pk__lt=h.pk)
    ).order_by("-created_at", "-pk").values_list("pk", flat=True).first()


def _row(h, user, scopes):
    followup_due, followup_overdue = _followup(h)
    return {
        "prior_rejected_handover_id": _prior_rejected_id(h),
        "followup_policy_source": h.followup_policy_source,
        "receiver_followup_minutes": h.receiver_followup_minutes or 30,
        "supervisor_followup_minutes": h.supervisor_followup_minutes or 120,
        "followup_due_at": followup_due.isoformat() if followup_due else None,
        "followup_overdue": followup_overdue,
        "followup_notice": "Illustrative internal follow-up only, not contractual or proof of physical handover.",
        "id": h.pk,
        "organisation": h.organisation_id,
        "branch": h.branch_id,
        "branch_name": h.branch.name,
        "site_name": h.site.name,
        "outgoing_assignment_id": h.outgoing_id,
        "incoming_assignment_id": h.incoming_id,
        "outgoing_officer": h.outgoing.employee.full_name,
        "incoming_officer": h.incoming.employee.full_name,
        "outgoing_ends_at": h.outgoing.shift.ends_at.isoformat(),
        "incoming_starts_at": h.incoming.shift.starts_at.isoformat(),
        "outgoing_summary": h.outgoing_summary,
        "incident_notes": h.incident_notes,
        "incident_snapshot": h.incident_snapshot,
        "equipment_manifest": h.equipment_manifest,
        "status": h.status,
        "receiver_note": h.receiver_note,
        "supervisor_note": h.supervisor_note,
        "initiated_by": h.initiated_by_id,
        "received_at": h.received_at.isoformat() if h.received_at else None,
        "reviewed_at": h.reviewed_at.isoformat() if h.reviewed_at else None,
        "created_at": h.created_at.isoformat(),
        "can_receive": (h.status == ShiftHandover.Status.PENDING_RECEIVER
                        and user.is_active and user.pk == h.incoming.employee.user_id
                        and _guard_grant(user, h.incoming)),
        "can_review": h.status == ShiftHandover.Status.PENDING_SUPERVISOR and _can_review(user, h, scopes),
    }


def _structural_handovers():
    """Exclude malformed imported cross-tenant/site records from every projection.

    Current employee branch or activity may change after a legitimate historical
    handover. Managers retain company history; guard grants are checked separately.
    """
    return ShiftHandover.objects.filter(
        branch__organisation_id=F("organisation_id"),
        site__organisation_id=F("organisation_id"),
        site__branch_id=F("branch_id"),
        outgoing__shift__organisation_id=F("organisation_id"),
        incoming__shift__organisation_id=F("organisation_id"),
        outgoing__shift__branch_id=F("branch_id"),
        incoming__shift__branch_id=F("branch_id"),
        outgoing__shift__site_id=F("site_id"),
        incoming__shift__site_id=F("site_id"),
        outgoing__employee__organisation_id=F("organisation_id"),
        incoming__employee__organisation_id=F("organisation_id"),
    )


def _visible(user):
    """Require LIVE grants to read confidential handover history.

    An ex-guard/branch transferee must not retain access to the incident
    snapshot, private instructions or itemized equipment just because their
    user ID appears as an original participant. Authorized managers are
    independently evaluated against currently valid company/branch grants.
    """
    orgs, branches = _manager_scopes(user)
    current_guard_grants = list(AccessGrant.objects.filter(
        user=user, role="guard", branch__isnull=False,
        branch__status="active", region__isnull=True,
        site__isnull=True, client__isnull=True,
        branch__organisation_id=F("organisation_id"),
    ).values_list("branch_id", "organisation_id").distinct())
    guard_scope = Q(pk__in=[])
    if user.is_active and current_guard_grants:
        current_record = Q(pk__in=[])
        for branch_id, organisation_id in current_guard_grants:
            current_record |= Q(branch_id=branch_id, organisation_id=organisation_id)
        current_record &= Q(branch__status="active", site__status="active",
                            branch__organisation_id=F("organisation_id"),
                            site__organisation_id=F("organisation_id"), site__branch_id=F("branch_id"))
        outgoing_guard = Q(
            initiated_by=user, outgoing__employee__user=user,
            outgoing__employee__status=Employee.Status.ACTIVE, outgoing__employee__role="guard",
            outgoing__employee__branch_id=F("branch_id"),
            outgoing__employee__organisation_id=F("organisation_id"),
            outgoing__shift__site_id=F("site_id"),
            outgoing__shift__branch_id=F("branch_id"),
            outgoing__shift__organisation_id=F("organisation_id"),
        )
        incoming_guard = Q(
            incoming__employee__user=user,
            incoming__employee__status=Employee.Status.ACTIVE, incoming__employee__role="guard",
            incoming__employee__branch_id=F("branch_id"),
            incoming__employee__organisation_id=F("organisation_id"),
            incoming__shift__site_id=F("site_id"),
            incoming__shift__branch_id=F("branch_id"),
            incoming__shift__organisation_id=F("organisation_id"),
        )
        guard_scope = current_record & (outgoing_guard | incoming_guard)
    return _structural_handovers().filter(
        guard_scope | Q(organisation_id__in=orgs) | Q(branch_id__in=branches)
    ).select_related(
        "branch", "site", "incoming", "incoming__employee", "incoming__shift",
        "outgoing", "outgoing__employee", "outgoing__shift",
    ).distinct()


def _query_number(query, field, default):
    raw = query.get(field, str(default))
    if (not isinstance(raw, str) or len(raw) > 6 or
            not raw.isascii() or not raw.isdecimal()):
        raise ValidationError({field: "Use a valid nonnegative integer."})
    return int(raw)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def handover_candidates(request):
    """Only own recent outgoing duties and valid incoming duties at the SAME site."""
    user = request.user
    if not user.is_active:
        return Response({"detail": "Inactive accounts cannot use handovers."}, status=403)
    now = timezone.now()
    scope = {}
    for field in ("organisation", "branch"):
        if request.query_params.get(field) is not None:
            scope["shift__"+field+"_id"] = _query_number(request.query_params, field, 0)
            if scope["shift__"+field+"_id"] < 1:
                raise ValidationError({field: "Choose a positive identifier."})
    outgoing = (ShiftAssignment.objects.filter(
        **scope,
        employee__user=user,
        employee__status=Employee.Status.ACTIVE,
        shift__branch__status="active",
        shift__site__status="active",
        shift__ends_at__gte=now-timedelta(hours=72),
        shift__ends_at__lte=now+timedelta(hours=12),
    ).exclude(handovers_out__status__in=ALREADY_FINALIZED).select_related(
        "shift", "shift__site", "shift__branch", "employee")
        .order_by("-shift__ends_at")[:30])
    results = []
    for assignment in outgoing:
        if not _guard_grant(user, assignment):
            continue
        incoming = ShiftAssignment.objects.filter(
            shift__site_id=assignment.shift.site_id,
            shift__branch_id=assignment.shift.branch_id,
            shift__starts_at__gt=assignment.shift.starts_at,
            shift__starts_at__gte=assignment.shift.ends_at-timedelta(hours=6),
            shift__starts_at__lte=assignment.shift.ends_at+timedelta(hours=6),
            employee__status=Employee.Status.ACTIVE,
            employee__user__isnull=False,
        ).exclude(employee_id=assignment.employee_id).select_related(
            "employee", "shift"
        ).order_by("shift__starts_at", "pk")[:30]
        recipients = []
        for next_duty in incoming:
            if next_duty.employee.branch_id != assignment.shift.branch_id:
                continue
            # No phantom guards without active branch grants.
            if not _guard_grant(next_duty.employee.user, next_duty):
                continue
            recipients.append({
                "id": next_duty.pk, "officer": next_duty.employee.full_name,
                "starts_at": next_duty.shift.starts_at.isoformat(),
            })
        results.append({
            "id": assignment.pk,
            "site_name": assignment.shift.site.name,
            "ends_at": assignment.shift.ends_at.isoformat(),
            "incoming": recipients,
        })
    response = Response({"results": results, "draft_account": str(user.pk),
                     "notice": "Duty pairings are roster data, not verified physical presence."})
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def handovers(request):
    user = request.user
    if not user.is_active:
        return Response({"detail": "Inactive accounts cannot use handovers."}, status=403)
    if request.method == "GET":
        queryset = _visible(user)
        for key in ("organisation", "branch"):
            value = request.query_params.get(key)
            if value is not None:
                number = _query_number(request.query_params, key, 0)
                if number < 1:
                    raise ValidationError({key: "Choose a positive identifier."})
                queryset = queryset.filter(**{key+"_id": number})
        state = request.query_params.get("status", "all")
        if state != "all" and state not in ShiftHandover.Status.values and state not in FOLLOWUP_FILTERS:
            raise ValidationError({"status": "Invalid handover state."})
        limit = _query_number(request.query_params, "limit", MAX_ROWS)
        offset = _query_number(request.query_params, "offset", 0)
        if limit < 1 or limit > 100 or offset > 10000:
            raise ValidationError({"limit": "Use limit 1–100 and offset no greater than 10,000."})
        summary = dict(queryset.order_by().values_list("status").annotate(n=Count("id")))
        totals = {name: summary.get(name, 0) for name in ShiftHandover.Status.values}
        totals["all"] = sum(totals.values())
        now = timezone.now()
        totals["overdue_receiver"] = _overdue_queryset(queryset, "overdue_receiver", now).count()
        totals["overdue_supervisor"] = _overdue_queryset(queryset, "overdue_supervisor", now).count()
        totals["overdue_all"] = totals["overdue_receiver"] + totals["overdue_supervisor"]
        if state in FOLLOWUP_FILTERS:
            queryset = _overdue_queryset(queryset, state, now)
        elif state != "all":
            queryset = queryset.filter(status=state)
        total = totals[state]
        objects = list(queryset.order_by("-created_at", "-pk")[offset:offset+limit])
        next_offset = offset+len(objects) if offset+len(objects) < total else None
        scopes = _manager_scopes(user)
        can_export = bool(scopes[0] or scopes[1])
        return Response({
            "can_export": can_export,
            "results": [_row(h, user, scopes) for h in objects],
            "total": total, "summary": totals, "limit": limit, "offset": offset,
            "next_offset": next_offset, "has_more": next_offset is not None,
            "notice": "Manual statements; no automatic incident closure, inventory movement or verified guard presence.",
        })

    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Provide a JSON object."})
    outgoing_id = _id(request.data.get("outgoing_assignment_id"), "outgoing_assignment_id")
    incoming_id = _id(request.data.get("incoming_assignment_id"), "incoming_assignment_id")
    summary = _txt(request.data.get("outgoing_summary"), "outgoing_summary", minimum=12, maximum=2000)
    incident_notes = _txt(request.data.get("incident_notes", ""), "incident_notes", maximum=2000)
    equipment = _equipment(request.data.get("equipment_manifest", []))
    raw_key = request.data.get("client_submission_id")
    key = None
    if raw_key is not None:
        try:
            if not isinstance(raw_key, str) or len(raw_key) != 36:
                raise ValueError()
            key = uuid.UUID(raw_key)
            if key.version != 4 or str(key) != raw_key:
                raise ValueError()
        except (ValueError, AttributeError, TypeError):
            raise ValidationError({"client_submission_id": "Provide a canonical random UUID v4."})
    with transaction.atomic():
        # Do not join nullable shift.branch with SELECT FOR UPDATE on PostgreSQL.
        assignments = list(ShiftAssignment.objects.select_for_update(of=("self",))
            .select_related("shift", "shift__site", "employee")
            .filter(pk__in=[outgoing_id, incoming_id]).order_by("pk"))
        by_id = {item.pk: item for item in assignments}
        outgoing, incoming = by_id.get(outgoing_id), by_id.get(incoming_id)
        if outgoing is None or incoming is None or not _guard_grant(user, outgoing):
            return Response({"detail": "Outgoing assigned duty not found."}, status=404)
        # Assignments alone do not protect the branch of an ended duty holder.
        # Lock both current employees in stable PK order before reading live
        # grants and creating a handover that must block staff transfer.
        holders={item.pk:item for item in Employee.objects.select_for_update(of=("self",))
            .filter(pk__in=[outgoing.employee_id,incoming.employee_id]).order_by("pk")}
        if len(holders)!=2:
            return Response({"detail":"Choose distinct current duty holders."},status=400)
        outgoing.employee=holders[outgoing.employee_id]
        incoming.employee=holders[incoming.employee_id]
        if not _guard_grant(user,outgoing):
            return Response({"detail":"Outgoing assigned duty not found."},status=404)
        if key is not None:
            existing = ShiftHandover.objects.filter(initiated_by=user, client_submission_id=key).first()
            if existing is not None:
                if (existing.outgoing_id != outgoing_id or existing.incoming_id != incoming_id
                        or existing.outgoing_summary != summary or existing.incident_notes != incident_notes
                        or existing.equipment_manifest != equipment):
                    return Response({"detail": "Submission identifier already used for different content. Check the register before starting another attempt."}, status=409)
                if not _visible(user).filter(pk=existing.pk).exists():
                    return Response({"detail": "Handover not found."}, status=404)
                replay = Response({"handover": _row(existing, user, _manager_scopes(user)),
                                   "replayed": True}, status=200)
                replay["Cache-Control"] = "private, no-store"
                return replay
        if not _valid_pair(outgoing, incoming):
            return Response({"detail": "Choose a different officer on the next duty at the same site, within six hours."}, status=400)
        incoming_user = incoming.employee.user
        if incoming_user is None or not _guard_grant(incoming_user, incoming):
            return Response({"detail": "Incoming duty is not assigned to an active, authorized officer."}, status=400)
        if not _within_creation_window(outgoing):
            return Response({"detail": "Submit within 12 hours before or 72 hours after outgoing duty ends."}, status=400)
        if ShiftHandover.objects.filter(outgoing=outgoing, status__in=ALREADY_FINALIZED).exists():
            return Response({
                "detail": "A pending or approved handover already exists for this outgoing duty."
            }, status=409)
        # Rejected attempts remain frozen. A corrected attempt can reference
        # the most recent rejection without rewriting or deleting its history.
        prior_rejected = ShiftHandover.objects.filter(
            outgoing=outgoing, status=ShiftHandover.Status.REJECTED
        ).order_by("-created_at", "-pk").values_list("pk", flat=True).first()
        # Freeze an explicit snapshot of open site incidents at submission; do
        # not claim it is live or complete beyond the capped result.
        incidents = list(Incident.objects.filter(
            organisation_id=outgoing.shift.organisation_id,
            branch_id=outgoing.shift.branch_id,
            site_id=outgoing.shift.site_id,
            status__in=["open", "investigating"],
        ).order_by("pk").values("id", "reference", "title", "severity", "status")[:51])
        snapshot = incidents[:50]
        if len(incidents) > 50:
            snapshot.append({"truncated": True, "notice": "More than 50 open incidents; consult incidents list."})
        receiver_minutes, supervisor_minutes, policy_source = _effective_followup_policy(
            outgoing.shift.organisation_id, outgoing.shift.branch_id
        )
        handover = ShiftHandover(
            client_submission_id=key,
            receiver_followup_minutes=receiver_minutes,
            supervisor_followup_minutes=supervisor_minutes,
            followup_policy_source=policy_source,
            organisation_id=outgoing.shift.organisation_id,
            branch_id=outgoing.shift.branch_id,
            site_id=outgoing.shift.site_id,
            outgoing=outgoing, incoming=incoming, initiated_by=user,
            outgoing_summary=summary, incident_notes=incident_notes,
            incident_snapshot=snapshot, equipment_manifest=equipment,
        )
        try:
            handover.full_clean()
            with transaction.atomic():
                handover.save()
            handover.receiver_followup_due_at = (
                max(handover.created_at, incoming.shift.starts_at)
                + timedelta(minutes=receiver_minutes)
            )
            handover.save(update_fields=["receiver_followup_due_at", "updated_at"])
        except DjangoValidationError as exc:
            raise ValidationError({"detail": exc.messages})
        except IntegrityError:
            return Response({"detail": "An active handover already exists for this duty."}, status=409)
        AuditEvent.objects.create(
            actor=user, organisation_id=handover.organisation_id,
            action="shift_handover_initiated", resource="shift_handover",
            resource_id=str(handover.pk),
            changes={"branch_id": handover.branch_id, "site_id": handover.site_id,
                     "outgoing_assignment_id": outgoing.pk, "incoming_assignment_id": incoming.pk,
                     "equipment_manifest": equipment, "incident_snapshot": snapshot,
                     "outgoing_summary": summary, "incident_notes": incident_notes,
                     "receiver_followup_minutes": receiver_minutes,
                     "supervisor_followup_minutes": supervisor_minutes,
                     "followup_policy_source": policy_source,
                     "receiver_followup_due_at": handover.receiver_followup_due_at.isoformat(),
                     "retry_of_rejected_handover_id": prior_rejected,
                     "not_verified_presence_or_inventory": True},
        )
    return Response({"handover": _row(handover, user, _manager_scopes(user))}, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def handover_action(request, handover_id):
    if not request.user.is_active:
        return Response({"detail": "Inactive accounts cannot process handovers."}, status=403)
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Provide a JSON object."})
    action = request.data.get("action")
    note = _txt(request.data.get("note"), "note", minimum=10, maximum=700)
    if action not in ("acknowledge", "reject_receiver", "approve", "reject_supervisor"):
        raise ValidationError({"action": "Choose acknowledge, reject_receiver, approve, reject_supervisor."})
    with transaction.atomic():
        # Establish visibility before acquiring locks. Lock the two assignment
        # rows in PK order, then the handover row, without locking joined tables.
        source = _visible(request.user).filter(pk=handover_id).values_list(
            "outgoing_id", "incoming_id").first()
        if source is None:
            return Response({"detail": "Handover not found."}, status=404)
        locked_ids = list(ShiftAssignment.objects.select_for_update(of=("self",))
                          .filter(pk__in=source).order_by("pk").values_list("pk", flat=True))
        if len(locked_ids) != 2:
            return Response({"detail": "Handover not found."}, status=404)
        h = _structural_handovers().select_for_update(of=("self",)).select_related(
            "incoming", "incoming__employee", "incoming__shift", "outgoing",
            "outgoing__employee", "outgoing__shift", "branch", "site"
        ).filter(pk=handover_id, outgoing_id=source[0], incoming_id=source[1]).first()
        if h is None or not _visible(request.user).filter(pk=h.pk).exists():
            return Response({"detail": "Handover not found."}, status=404)
        scopes = _manager_scopes(request.user)
        can_receive = (request.user.pk == h.incoming.employee.user_id
                       and _guard_grant(request.user, h.incoming))
        can_review = _can_review(request.user, h, scopes)
        if not can_receive and not can_review:
            # Hide unscoped handovers; do not expose a sibling branch's status.
            return Response({"detail": "Handover not found."}, status=404)
        receiver_action = action in ("acknowledge", "reject_receiver")
        if receiver_action and not can_receive:
            return Response({"detail": "Only the incoming officer may acknowledge."}, status=403)
        if not receiver_action and not can_review:
            return Response({"detail": "Independent branch supervisor review required."}, status=403)
        expected = (ShiftHandover.Status.PENDING_RECEIVER if receiver_action else
                    ShiftHandover.Status.PENDING_SUPERVISOR)
        if h.status != expected:
            return Response({"detail": "Handover has already moved beyond this review step."}, status=409)
        previous = h.status
        now = timezone.now()
        if receiver_action:
            h.receiver = request.user
            h.receiver_note = note
            h.received_at = now
            if action == "acknowledge" and h.supervisor_followup_minutes is not None:
                h.supervisor_followup_due_at = (
                    now + timedelta(minutes=h.supervisor_followup_minutes)
                )
            h.status = (ShiftHandover.Status.PENDING_SUPERVISOR if action == "acknowledge"
                        else ShiftHandover.Status.REJECTED)
        else:
            h.reviewed_by = request.user
            h.supervisor_note = note
            h.reviewed_at = now
            h.status = (ShiftHandover.Status.APPROVED if action == "approve"
                        else ShiftHandover.Status.REJECTED)
        try:
            h.full_clean()
        except DjangoValidationError:
            return Response({"detail": "Duty or participant scope has changed; reconcile the historical record before review."}, status=409)
        h.save(update_fields=["receiver", "receiver_note", "received_at",
                              "reviewed_by", "supervisor_note", "reviewed_at", "status",
                              "supervisor_followup_due_at", "updated_at"])
        AuditEvent.objects.create(
            actor=request.user, organisation_id=h.organisation_id,
            action="shift_handover_"+action, resource="shift_handover",
            resource_id=str(h.pk),
            changes={"branch_id": h.branch_id, "site_id": h.site_id,
                     "from_status": previous, "to_status": h.status,
                     "note": note, "actor_id": request.user.pk,
                     "not_verified_presence_or_inventory": True},
        )
        response = _row(h, request.user, scopes)
    return Response({"handover": response})


# Allowlisted labels only; raw AuditEvent.changes contains confidential incident
# snapshots, notes and equipment declarations. Never project that JSON to UI.
HANDOVER_EVENT_TYPES = {
    "shift_handover_initiated": "Outgoing officer recorded a handover",
    "shift_handover_acknowledge": "Incoming officer acknowledged the briefing",
    "shift_handover_reject_receiver": "Incoming officer disputed the briefing",
    "shift_handover_approve": "Independent supervisor approved the handover",
    "shift_handover_reject_supervisor": "Independent supervisor rejected the handover",
}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def handover_events(request, handover_id):
    """Read-only, currently-authorized timeline of API-recorded decisions.

    Application AuditEvents are not forensic/WORM evidence or a legally qualified
    electronic signature. No hidden changes JSON or discarded revisions leak.
    """
    if not request.user.is_active:
        return Response({"detail": "Handover not found."}, status=404)
    handover = _visible(request.user).filter(pk=handover_id).first()
    if handover is None:
        return Response({"detail": "Handover not found."}, status=404)
    events = list(AuditEvent.objects.filter(
        organisation_id=handover.organisation_id,
        resource="shift_handover",
        resource_id=str(handover.pk),
        action__in=HANDOVER_EVENT_TYPES,
    ).select_related("actor").order_by("occurred_at", "pk")[:25])
    return Response({
        "handover_id": handover.pk,
        "results": [{
            "event_id": item.pk,
            "occurred_at": item.occurred_at.isoformat(),
            "label": HANDOVER_EVENT_TYPES[item.action],
            "actor": item.actor.get_username() if item.actor else "Former staff account",
            "event_type": item.action,
        } for item in events],
        "notice": (
            "Application audit timeline only; not a forensic immutable ledger, "
            "legally qualified signature or proof of physical handover."
        ),
    })


CSV_EXPORT_FIELDS = [
    "Handover ID", "Organisation ID", "Branch", "Security site",
    "Submitted UTC", "Outgoing officer", "Incoming officer",
    "Current state", "Incoming acknowledged UTC", "Supervisor reviewed UTC",
    "Internal follow-up due UTC", "Internal follow-up overdue",
]


def _safe_csv(value):
    """Prevent spreadsheet execution without exporting raw private notes."""
    cleaned = str(value if value is not None else "").replace("\r", " ").replace("\n", " ")
    cleaned = cleaned.replace("\x00", "").replace("\t", " ")
    # Compatibility normalization is used only for formula detection.
    # Inspect past whitespace, Unicode format and control characters without
    # stripping legitimate names from the exported register.
    normalized = unicodedata.normalize("NFKC", cleaned)
    start = 0
    while start < len(normalized) and (normalized[start].isspace() or
            unicodedata.category(normalized[start]) in ("Cc", "Cf")):
        start += 1
    if (normalized[start:].startswith(("=", "+", "-", "@")) or
            (normalized and unicodedata.category(normalized[0]) in ("Cc", "Cf"))):
        return "'" + cleaned
    return cleaned


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def handover_export(request):
    """Small, privacy-minimized manager register; never a sensitive evidence dump."""
    if not request.user.is_active:
        return Response({"detail": "An active manager is required."}, status=403)
    orgs, branches = _manager_scopes(request.user)
    if not orgs and not branches:
        return Response({"detail": "Management role required for register export."}, status=403)
    days = _query_number(request.query_params, "days", 7)
    if days not in (7, 30):
        raise ValidationError({"days": "Choose the past 7 or 30 days."})
    qs = _structural_handovers().filter(
        Q(organisation_id__in=orgs) | Q(branch_id__in=branches),
        created_at__gte=timezone.now()-timedelta(days=days),
    )
    for field in ("organisation", "branch"):
        if field in request.query_params:
            value = _query_number(request.query_params, field, 0)
            if value < 1:
                raise ValidationError({field: "Choose a positive identifier."})
            qs = qs.filter(**{field+"_id": value})
    current_state = request.query_params.get("status", "all")
    if current_state not in ("all", *ShiftHandover.Status.values, *FOLLOWUP_FILTERS):
        raise ValidationError({"status": "Invalid handover register filter."})
    if current_state in FOLLOWUP_FILTERS:
        qs = _overdue_queryset(qs, current_state, timezone.now())
    elif current_state != "all":
        qs = qs.filter(status=current_state)
    if qs.count() > 1000:
        return Response({"detail": "More than 1,000 handovers match. Narrow the branch, status or period."},
                        status=409)
    rows = qs.select_related(
        "branch", "site", "incoming", "incoming__employee", "incoming__shift",
        "outgoing", "outgoing__employee", "outgoing__shift",
    ).order_by("-created_at", "-pk")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_EXPORT_FIELDS)
    for h in rows:
        due, overdue = _followup(h)
        writer.writerow([_safe_csv(value) for value in (
            h.pk, h.organisation_id, h.branch.name, h.site.name,
            h.created_at.isoformat(), h.outgoing.employee.full_name,
            h.incoming.employee.full_name, h.status,
            h.received_at.isoformat() if h.received_at else "",
            h.reviewed_at.isoformat() if h.reviewed_at else "",
            due.isoformat() if due else "", "yes" if overdue else "no",
        )])
    response = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="icommand360-handover-register.csv"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def handover_followup_policy(request):
    """Company defaults and branch-specific future-handover timing policies.

    No existing ShiftHandover is rewritten. Active staff grants are checked on
    every read and update, and a branch-only supervisor cannot edit HQ policy.
    """
    if not request.user.is_active:
        return Response({"detail": "An active manager is required."}, status=403)
    payload = request.query_params if request.method == "GET" else request.data
    if not isinstance(payload, dict):
        raise ValidationError({"detail": "Provide an object."})

    def positive_id(value, field, required):
        if value is None and not required:
            return None
        if request.method == "GET":
            if (not isinstance(value, str) or not value.isascii()
                    or not value.isdecimal() or len(value) > 16):
                raise ValidationError({field: "Provide a positive identifier."})
            value = int(value)
        return _id(value, field)

    org_id = positive_id(payload.get("organisation"), "organisation", True)
    branch_id = positive_id(payload.get("branch"), "branch", False)
    orgs, branches = _manager_scopes(request.user)
    if branch_id is None:
        if org_id not in orgs:
            return Response({"detail": "Company-wide management authorization required."}, status=403)
    else:
        branch_obj = Branch.objects.filter(
            pk=branch_id, organisation_id=org_id, status="active"
        ).first()
        if branch_obj is None:
            return Response({"detail": "Operating branch not found."}, status=404)
        if org_id not in orgs and branch_id not in branches:
            return Response({"detail": "Branch management authorization required."}, status=403)
    if request.method == "GET":
        receiver, supervisor, source = _effective_followup_policy(org_id, branch_id)
        override = ShiftHandoverFollowupPolicy.objects.filter(
            organisation_id=org_id, branch_id=branch_id,
        ).first()
        response = Response({
            "organisation": org_id, "branch": branch_id,
            "receiver_minutes": receiver, "supervisor_minutes": supervisor,
            "source": source, "custom": override is not None,
            "can_edit": True,
            "notice": "Illustrative targets for FUTURE submissions only. No contractual SLA or physical presence guarantee.",
        })
        response["Cache-Control"] = "private, no-store"
        return response
    receiver = _id(payload.get("receiver_minutes"), "receiver_minutes")
    supervisor = _id(payload.get("supervisor_minutes"), "supervisor_minutes")
    if receiver > 2880 or supervisor > 2880:
        raise ValidationError({"detail": "Choose 1–2880 minutes for each follow-up."})
    reason = _txt(payload.get("reason"), "reason", minimum=10, maximum=700)
    with transaction.atomic():
        policy, _ = ShiftHandoverFollowupPolicy.objects.update_or_create(
            organisation_id=org_id, branch_id=branch_id,
            defaults={
                "receiver_minutes": receiver, "supervisor_minutes": supervisor,
                "updated_by": request.user,
            },
        )
        policy.full_clean()
        AuditEvent.objects.create(
            actor=request.user, organisation_id=org_id,
            action="shift_handover_followup_policy_saved",
            resource="shift_handover_followup_policy",
            resource_id=str(policy.pk),
            changes={
                "branch_id": branch_id, "receiver_minutes": receiver,
                "supervisor_minutes": supervisor, "reason": reason,
                "future_handovers_only": True,
            },
        )
    response = Response({
        "organisation": org_id, "branch": branch_id,
        "receiver_minutes": receiver, "supervisor_minutes": supervisor,
        "source": "branch" if branch_id is not None else "company",
        "custom": True, "can_edit": True,
        "notice": "Saved for future submissions. Existing handover follow-up times remain unchanged.",
    })
    response["Cache-Control"] = "private, no-store"
    return response
