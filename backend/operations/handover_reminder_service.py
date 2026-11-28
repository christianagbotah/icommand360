"""Idempotent reminders for overdue, currently actionable handovers."""
from django.db import transaction
from django.db.models import F, Q, Exists, OuterRef
from django.utils import timezone
from .models import AccessGrant, Employee, HandoverReminder, ShiftHandover
from .shift_handover_views import SUPERVISOR_ROLES, _followup, _overdue_queryset


def _grants():
    return AccessGrant.objects.filter(
        region__isnull=True, site__isnull=True, client__isnull=True,
        user__is_active=True,
    )


def _manager_grants(handover):
    return _grants().filter(
        organisation_id=handover.organisation_id, role__in=SUPERVISOR_ROLES,
    ).filter(Q(branch__isnull=True) | Q(branch_id=handover.branch_id))


def _recipient_ids(handover):
    if (handover.branch.status != "active" or handover.site.status != "active"
            or handover.branch.organisation_id != handover.organisation_id
            or handover.site.organisation_id != handover.organisation_id
            or handover.site.branch_id != handover.branch_id):
        return []
    employee = handover.incoming.employee
    if handover.status == HandoverReminder.Stage.RECEIVER:
        if (not employee.user_id or employee.status != Employee.Status.ACTIVE or employee.role != "guard"
                or employee.organisation_id != handover.organisation_id
                or employee.branch_id != handover.branch_id
                or handover.incoming.shift.organisation_id != handover.organisation_id
                or handover.incoming.shift.branch_id != handover.branch_id
                or handover.incoming.shift.site_id != handover.site_id):
            return []
        return list(_grants().filter(
            user_id=employee.user_id, role="guard",
            organisation_id=handover.organisation_id, branch_id=handover.branch_id,
        ).values_list("user_id", flat=True).distinct())
    if handover.status == HandoverReminder.Stage.SUPERVISOR:
        participants = [pk for pk in (
            handover.initiated_by_id, handover.receiver_id, employee.user_id
        ) if pk is not None]
        return list(_manager_grants(handover).exclude(user_id__in=participants)
                    .values_list("user_id", flat=True).distinct())
    return []


def scan_handover_reminders(now=None):
    now = now or timezone.now()
    created = 0
    # Keyset iteration visits all due rows without silently dropping older work.
    cursor = 0
    while True:
        ids = list(_overdue_queryset(
            ShiftHandover.objects.filter(pk__gt=cursor, created_at__lte=now,
                branch__status="active", site__status="active"),
            "overdue_all", now,
        ).order_by("pk").values_list("pk", flat=True)[:200])
        if not ids:
            break
        cursor = ids[-1]
        for pk in ids:
            with transaction.atomic():
                # Lock the handover only; its action endpoint uses the same row.
                handover = ShiftHandover.objects.select_for_update(of=("self",)).select_related(
                    "branch", "site", "incoming__employee", "incoming__shift"
                ).filter(pk=pk).first()
                if handover is None:
                    continue
                due, _ = _followup(handover)
                if not due or due >= now:
                    continue
                for recipient in _recipient_ids(handover):
                    _, new = HandoverReminder.objects.get_or_create(
                        handover=handover, recipient_id=recipient,
                        stage=handover.status, defaults={"due_at": due, "created_at": now},
                    )
                    created += int(new)
    return created


def eligible_reminders(user):
    """Re-authorize in SQL before counting or pagination; old rows stay private."""
    rows = HandoverReminder.objects.filter(recipient_id=user.pk)
    if not user.is_authenticated or not user.is_active:
        return rows.none()
    scoped = _grants().filter(user_id=user.pk,
        organisation_id=OuterRef("handover__organisation_id"))
    receiver_grants = scoped.filter(role="guard",
        branch_id=OuterRef("handover__branch_id"))
    manager_grants = scoped.filter(role__in=SUPERVISOR_ROLES).filter(
        Q(branch__isnull=True) | Q(branch_id=OuterRef("handover__branch_id")))
    rows = rows.filter(
        stage=F("handover__status"),
        handover__branch__status="active", handover__site__status="active",
        handover__branch__organisation_id=F("handover__organisation_id"),
        handover__site__organisation_id=F("handover__organisation_id"),
        handover__site__branch_id=F("handover__branch_id"),
    ).annotate(receiver_access=Exists(receiver_grants), manager_access=Exists(manager_grants))
    return rows.filter(
        Q(stage=HandoverReminder.Stage.RECEIVER, receiver_access=True,
          handover__incoming__employee__user_id=user.pk,
          handover__incoming__employee__status=Employee.Status.ACTIVE,
          handover__incoming__employee__role="guard",
          handover__incoming__employee__organisation_id=F("handover__organisation_id"),
          handover__incoming__employee__branch_id=F("handover__branch_id"),
          handover__incoming__shift__organisation_id=F("handover__organisation_id"),
          handover__incoming__shift__branch_id=F("handover__branch_id"),
          handover__incoming__shift__site_id=F("handover__site_id"))
        | (Q(stage=HandoverReminder.Stage.SUPERVISOR, manager_access=True)
           & ~Q(handover__initiated_by_id=user.pk)
           & ~Q(handover__receiver_id=user.pk)
           & ~Q(handover__incoming__employee__user_id=user.pk))
    )
