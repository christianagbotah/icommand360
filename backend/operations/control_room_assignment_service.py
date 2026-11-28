"""Server-side responder acceptance deadlines and internal reassignment escalation.

Assignment acceptance acknowledges a digital task, not physical deployment.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    AccessGrant, AuditEvent, ControlRoomAssignmentEscalation,
    ControlRoomCase, ControlRoomInboxMessage, Employee, Branch, ShiftAssignment,
)
from .control_room_alert_service import _inbox, _manager_recipients

# Illustrative initial response-acceptance deadlines, not contractual SLAs.
ASSIGNMENT_ACCEPT_MINUTES = {
    "critical": 3, "high": 5, "medium": 10, "low": 15,
}
# Example additional time allowed before an unresolved reassignment reaches HQ.
# These are not certified contractual targets; store a fixed deadline per event.
HQ_ESCALATION_MINUTES = {
    "critical": 5, "high": 10, "medium": 20, "low": 30,
}
HQ_MANAGER_ROLES = ("admin", "executive", "operations")


def is_valid_responder(person, case, user=None):
    if (not person or person.organisation_id != case.incident.organisation_id
            or person.branch_id != case.incident.branch_id
            or person.status != Employee.Status.ACTIVE
            or person.role not in (Employee.Role.CONTROL, Employee.Role.SUPERVISOR)
            or not person.user_id):
        return False
    if not Branch.objects.filter(pk=person.branch_id,organisation_id=person.organisation_id,status="active").exists():
        return False
    # A real case must retain its exact active incident/site/branch identity.
    # Advisory candidate lists use a scope namespace without a site.
    if hasattr(case.incident,"site_id"):
        site=case.incident.site
        if (site.organisation_id!=case.incident.organisation_id or site.branch_id!=case.incident.branch_id
                or site.status!="active"):
            return False
    linked_user = person.user
    if not linked_user.is_active or (user is not None and person.user_id != user.pk):
        return False
    return AccessGrant.objects.filter(
        user=linked_user, organisation_id=case.incident.organisation_id,
        branch_id=case.incident.branch_id,
        role__in=["operations", "supervisor", "admin", "executive"],
        region__isnull=True, client__isnull=True, site__isnull=True,
    ).exists()


def responder_availability(person, case, now=None):
    """Recorded roster evidence and concurrent assignments, not physical availability."""
    now=now or timezone.now()
    duties=ShiftAssignment.objects.filter(employee=person,shift__organisation_id=person.organisation_id,
        shift__branch_id=person.branch_id,shift__site__organisation_id=person.organisation_id,
        shift__site__branch_id=person.branch_id,shift__site__status="active",
        shift__starts_at__lte=now,shift__ends_at__gt=now)
    current=duties.filter(attendance__in=("present","late"),check_in__isnull=False,check_in__lte=now,check_out__isnull=True).count()
    scheduled=duties.count()
    busy=ControlRoomCase.objects.filter(assigned_to=person,incident__organisation_id=person.organisation_id).filter(
        Q(state="assigned",assignment_status__in=("pending","accepted"))|Q(state="responding"))
    if getattr(case,"pk",None):
        busy=busy.exclude(pk=case.pk)
    count=busy.count()
    return {"scheduled_duties":scheduled,"recorded_open_checkins":current,
            "roster_status":"recorded_on_duty" if current==1 and scheduled==1 else "ambiguous_roster" if scheduled>1 else "scheduled_unconfirmed" if scheduled else "not_rostered",
            "active_response_assignments":count,"capacity_available":count==0,
            "physical_availability_verified":False}


def create_assignment(case, person, now=None):
    now = now or timezone.now()
    # Clear prior active escalation while retaining historical audit evidence.
    ControlRoomAssignmentEscalation.objects.filter(
        case=case, cleared_at__isnull=True
    ).update(cleared_at=now)
    case.assigned_to = person
    case.assignment_generation += 1
    case.assignment_status = "pending"
    case.assignment_sent_at = now
    case.assignment_due_at = now + timedelta(
        minutes=ASSIGNMENT_ACCEPT_MINUTES.get(case.incident.severity, 10)
    )
    case.assignment_responded_at = None
    case.save()
    _inbox(
        case, person.user_id, f"assignment:{case.assignment_generation}",
        (f"Responder acceptance required for {case.incident.reference} at "
         f"{case.incident.site.name}. Accept or decline inside iCommand360 before "
         f"{case.assignment_due_at.isoformat()}. Digital assignment is not physical dispatch.")
    )


def escalate_assignment(case, reason, now=None):
    """Idempotent per assignment generation; notify authorized supervisors once."""
    now = now or timezone.now()
    escalation, created = ControlRoomAssignmentEscalation.objects.get_or_create(
        case=case, generation=case.assignment_generation,
        defaults={
            "reason": reason, "created_at": now,
            "hq_due_at": now + timedelta(
                minutes=HQ_ESCALATION_MINUTES.get(case.incident.severity, 20)
            ),
        },
    )
    if created:
        AuditEvent.objects.create(
            actor=None, organisation_id=case.incident.organisation_id,
            action="control_room_assignment_escalated",
            resource="ControlRoomAssignmentEscalation", resource_id=str(escalation.pk),
            changes={
                "case_id": case.pk, "branch_id": case.incident.branch_id,
                "generation": case.assignment_generation,
                "assigned_to": case.assigned_to_id, "reason": reason,
                "detected_at": now.isoformat(), "internal_only": True,
            },
        )
        for recipient_id in _manager_recipients(case):
            _inbox(
                case, recipient_id,
                f"assignment-escalated:{case.assignment_generation}",
                (f"Reassignment required for {case.incident.reference}: {reason}. "
                 f"Open the control-room board to assign an authorized replacement."),
            )
    return created


def scan_unanswered_assignments(now=None, lookback_days=30):
    now = now or timezone.now()
    floor = now - timedelta(days=lookback_days)
    ids = list(ControlRoomCase.objects.filter(
        state=ControlRoomCase.State.ASSIGNED,
        assignment_status="pending", assignment_due_at__lt=now,
        assignment_sent_at__gte=floor,
    ).order_by("pk").values_list("pk", flat=True)[:10000])
    created_count = 0
    for pk in ids:
        with transaction.atomic():
            case = ControlRoomCase.objects.select_for_update().get(pk=pk)
            if (case.state != ControlRoomCase.State.ASSIGNED or
                case.assignment_status != "pending" or
                case.assignment_due_at is None or case.assignment_due_at >= now):
                continue
            case.assignment_status = "overdue"
            case.save(update_fields=["assignment_status", "updated_at"])
            created_count += int(escalate_assignment(
                case, ControlRoomAssignmentEscalation.Reason.UNANSWERED, now=now
            ))
    return {"unanswered_assignments": created_count}


def _head_office_recipients(case):
    """Company-wide managers only; branch-only and cross-tenant users cannot receive HQ notices."""
    return list(AccessGrant.objects.filter(
        organisation_id=case.incident.organisation_id,
        role__in=HQ_MANAGER_ROLES,
        user__is_active=True,
        branch__isnull=True,
        region__isnull=True,
        client__isnull=True,
        site__isnull=True,
    ).order_by("user_id").values_list("user_id", flat=True).distinct()[:150])


def scan_hq_escalations(now=None, lookback_days=30):
    """Promote still-unresolved responder reassignment escalations to Head Office.

    A supervisor's review acknowledgment does not stop the timer. Only a real
    replacement assignment clears the escalation; no SMS, calls or push are sent.
    Lock case before alert, consistent with the reassignment write path.
    """
    now = now or timezone.now()
    floor = now - timedelta(days=lookback_days)
    rows = list(ControlRoomAssignmentEscalation.objects.filter(
        created_at__gte=floor, created_at__lte=now,
        cleared_at__isnull=True, hq_escalated_at__isnull=True,
        case__state=ControlRoomCase.State.ASSIGNED,
    ).order_by("pk").values_list("pk", "case_id")[:10000])
    created = 0
    for escalation_id, case_id in rows:
        with transaction.atomic():
            case = ControlRoomCase.objects.select_for_update().select_related(
                "incident", "incident__site"
            ).get(pk=case_id)
            escalation = ControlRoomAssignmentEscalation.objects.select_for_update().get(
                pk=escalation_id
            )
            if (escalation.cleared_at is not None or
                escalation.hq_escalated_at is not None or
                escalation.generation != case.assignment_generation or
                case.state != ControlRoomCase.State.ASSIGNED):
                continue
            due_at = escalation.hq_due_at
            if due_at is None:
                # Legacy rows created before this release use their original event time.
                due_at = escalation.created_at + timedelta(
                    minutes=HQ_ESCALATION_MINUTES.get(case.incident.severity, 20)
                )
                escalation.hq_due_at = due_at
                escalation.save(update_fields=["hq_due_at"])
            if now < due_at:
                continue
            people = _head_office_recipients(case)
            for user_id in people:
                _inbox(
                    case, user_id, f"hq-reassignment:{escalation.generation}",
                    (f"HEAD OFFICE FOLLOW-UP: {case.incident.reference} at "
                     f"{case.incident.site.name} still has an unresolved "
                     f"{escalation.reason.replace('_', ' ')} responder assignment. "
                     "Coordinate an authorized branch replacement in iCommand360; "
                     "no external dispatch has occurred."),
                )
            escalation.hq_escalated_at = now
            escalation.hq_inbox_recipients = len(people)
            escalation.save(update_fields=["hq_escalated_at", "hq_inbox_recipients"])
            AuditEvent.objects.create(
                organisation_id=case.incident.organisation_id,
                actor=None,
                action="control_room_assignment_escalated_to_hq",
                resource="ControlRoomAssignmentEscalation",
                resource_id=str(escalation.pk),
                changes={
                    "case_id": case.pk,
                    "branch_id": case.incident.branch_id,
                    "assignment_generation": escalation.generation,
                    "due_at": due_at.isoformat(),
                    "detected_at": now.isoformat(),
                    "hq_inbox_recipients": len(people),
                    "internal_only": True,
                    "external_dispatch": False,
                },
            )
            created += 1
    return {"head_office_escalations": created}
