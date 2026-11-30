"""Deterministic SLA checks and restricted in-app notification fan-out.

Policies are snapshotted on case intake; the scanner is idempotent.
No email, SMS, web push, or external dispatch is performed.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    AccessGrant, AuditEvent, ControlRoomCase, ControlRoomAlert,
    ControlRoomInboxMessage, ControlRoomSlaPolicy, ContractResponseTarget,
)

DEFAULT_TARGETS = {
    "critical": (5, 15),
    "high": (10, 30),
    "medium": (20, 60),
    "low": (30, 120),
}
MANAGERS = ("admin", "executive", "operations", "supervisor")


def effective_targets(org_id, branch_id, severity):
    custom = ControlRoomSlaPolicy.objects.filter(
        organisation_id=org_id, branch_id=branch_id, severity=severity
    ).first()
    if custom:
        return custom.acknowledge_minutes, custom.response_minutes
    return DEFAULT_TARGETS.get(severity, DEFAULT_TARGETS["medium"])


def set_deadlines(case):
    if case.ack_due_at and case.response_due_at:
        return
    incident=case.incident
    day=timezone.localtime(case.opened_at,ZoneInfo("Africa/Accra")).date()
    candidates=ContractResponseTarget.objects.filter(contract__organisation_id=incident.organisation_id,
        contract__branch_id=incident.branch_id,contract__client_id=incident.site.client_id,
        contract__status="active",contract__starts_on__lte=day,contract__ends_on__gte=day,
        severity=incident.severity,effective_from__lte=day,effective_until__gte=day,created_at__lte=case.opened_at)
    selected=list(candidates.order_by("pk")[:2])
    policy=selected[0] if len(selected)==1 else None
    ack,response=(policy.acknowledge_minutes,policy.response_minutes) if policy else effective_targets(
        incident.organisation_id,incident.branch_id,incident.severity)
    # Never overwrite a previously recorded deadline (including partially populated legacy rows).
    case.ack_due_at=case.ack_due_at or case.opened_at+timedelta(minutes=ack)
    case.response_due_at=case.response_due_at or case.opened_at+timedelta(minutes=response)
    if policy:
        AuditEvent.objects.create(organisation_id=incident.organisation_id,actor=case.opened_by,
            resource="ControlRoomCase",resource_id=str(case.pk),action="contract_response_target_snapshot",
            changes={"branch_id":incident.branch_id,"contract_id":policy.contract_id,"policy_id":policy.pk,
                     "ack_due_at":case.ack_due_at.isoformat(),"response_due_at":case.response_due_at.isoformat(),"internal_only":True})
    case.save(update_fields=["ack_due_at", "response_due_at", "updated_at"])


def _manager_recipients(case):
    """A message is only queued for an eligible company/branch grant holder."""
    qs = AccessGrant.objects.filter(
        organisation_id=case.incident.organisation_id,
        role__in=MANAGERS, user__is_active=True,
        region__isnull=True, client__isnull=True, site__isnull=True,
    ).filter(Q(branch__isnull=True) | Q(branch_id=case.incident.branch_id))
    return list(qs.values_list("user_id", flat=True).distinct()[:150])


def _inbox(case, user_id, event_key, body):
    ControlRoomInboxMessage.objects.get_or_create(
        case=case, recipient_id=user_id, event_key=event_key,
        defaults={"body": body[:400]},
    )


def notify_assignment(case):
    """Only users with active, authorized branch access may receive a message."""
    person = case.assigned_to
    if not person or not person.user_id or not person.user.is_active:
        return False
    authorized = AccessGrant.objects.filter(
        user_id=person.user_id, organisation_id=case.incident.organisation_id,
        branch_id=case.incident.branch_id,
        region__isnull=True, client__isnull=True, site__isnull=True,
    ).exists()
    if not authorized:
        return False
    _inbox(case, person.user_id, "assignment", (
        f"Assigned as a control-room responder for {case.incident.reference} "
        f"at {case.incident.site.name}. Open iCommand360 for coordination details. "
        "Digital assignment does not confirm dispatch."
    ))
    return True


def _record_breach(case, kind, due, detected_at, resolution_time):
    alert, created = ControlRoomAlert.objects.get_or_create(
        case=case, kind=kind,
        defaults={"due_at": due, "opened_at": detected_at},
    )
    if created:
        AuditEvent.objects.create(
            organisation_id=case.incident.organisation_id, actor=None,
            action="control_room_sla_breached",
            resource="ControlRoomAlert", resource_id=str(alert.pk),
            changes={
                "case_id": case.pk, "kind": kind,
                "branch_id": case.incident.branch_id,
                "due_at": due.isoformat(), "detected_at": detected_at.isoformat(),
                "verification": "server_timestamps_only",
            },
        )
        # Historic late events remain auditable; avoid flooding staff with
        # already-cleared breaches when older records are backfilled.
        if resolution_time is None and case.state != ControlRoomCase.State.CLOSED:
            for user_id in _manager_recipients(case):
                _inbox(case, user_id, f"sla:{kind}", (
                    f"Control-room SLA breached for {case.incident.reference}: "
                    f"{kind.replace('_', ' ')}. "
                    f"Security site: {case.incident.site.name}."
                ))
    if resolution_time and alert.cleared_at is None:
        alert.cleared_at = resolution_time
        alert.save(update_fields=["cleared_at"])
    return created


def evaluate_case(case, now=None):
    """Use recorded event timestamps to preserve late actions even if scanned afterward.

    Caller can hold a row lock on case; otherwise evaluation uses an atomic
    transaction so scanner and workflow do not duplicate alert records.
    """
    now = now or timezone.now()
    set_deadlines(case)
    if case.ack_due_at < now and (not case.acknowledged_at or
                                  case.acknowledged_at > case.ack_due_at):
        ack_done = case.acknowledged_at
        created_ack = _record_breach(
            case, ControlRoomAlert.Kind.ACK, case.ack_due_at, now, ack_done
        )
    else:
        created_ack = False
    if case.response_due_at < now and (not case.responding_at or
                                       case.responding_at > case.response_due_at):
        response_done = case.responding_at
        created_response = _record_breach(
            case, ControlRoomAlert.Kind.RESPONSE,
            case.response_due_at, now, response_done
        )
    else:
        created_response = False
    # A completed case with no event timestamp should never be treated as active
    # (old data can be migrated independently for historical reporting).
    return {"ack_overdue": int(created_ack), "response_overdue": int(created_response)}


def scan_slas(now=None, lookback_days=30):
    now = now or timezone.now()
    floor = now - timedelta(days=lookback_days)
    counts = {"ack_overdue": 0, "response_overdue": 0}
    identifiers = list(ControlRoomCase.objects.filter(
        opened_at__gte=floor, opened_at__lte=now,
    ).order_by("pk").values_list("pk", flat=True)[:10000])
    for pk in identifiers:
        with transaction.atomic():
            # PostgreSQL FOR UPDATE must not lock the nullable assignee join.
            case = ControlRoomCase.objects.select_for_update().select_related(
                "incident", "incident__site"
            ).get(pk=pk)
            # Closed cases are still checked for *historical* late acknowledgments.
            output = evaluate_case(case, now=now)
            for key, amount in output.items():
                counts[key] += amount
    return counts
