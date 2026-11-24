"""Server-side responder acceptance deadlines and internal reassignment escalation.

Assignment acceptance acknowledges a digital task, not physical deployment.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    AccessGrant, AuditEvent, ControlRoomAssignmentEscalation,
    ControlRoomCase, ControlRoomInboxMessage, Employee,
)
from .control_room_alert_service import _inbox, _manager_recipients

# Illustrative initial response-acceptance deadlines, not contractual SLAs.
ASSIGNMENT_ACCEPT_MINUTES = {
    "critical": 3, "high": 5, "medium": 10, "low": 15,
}


def is_valid_responder(person, case, user=None):
    if (not person or person.organisation_id != case.incident.organisation_id
            or person.branch_id != case.incident.branch_id
            or person.status != Employee.Status.ACTIVE
            or person.role not in (Employee.Role.CONTROL, Employee.Role.SUPERVISOR)
            or not person.user_id):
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
        defaults={"reason": reason, "created_at": now},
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
