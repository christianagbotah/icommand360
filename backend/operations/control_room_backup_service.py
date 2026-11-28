"""Scoped optional backup roster recommendations, never auto-dispatch."""
from types import SimpleNamespace
from django.db.models import Q

from .control_room_assignment_service import is_valid_responder, responder_availability
from .models import ControlRoomBackupResponder, Employee


def eligible_candidates(org_id, branch_id, site_id=None, *, exclude_id=None, limit=100):
    scope = SimpleNamespace(incident=SimpleNamespace(
        organisation_id=org_id, branch_id=branch_id
    ))
    all_people = Employee.objects.filter(
        organisation_id=org_id, branch_id=branch_id,
        status=Employee.Status.ACTIVE,
        role__in=[Employee.Role.SUPERVISOR, Employee.Role.CONTROL],
        user__is_active=True,
    ).select_related("user").order_by("first_name", "last_name", "pk")[:200]

    roster = ControlRoomBackupResponder.objects.filter(
        organisation_id=org_id, branch_id=branch_id, active=True
    ).select_related("employee", "site").order_by("priority", "pk")
    if site_id is not None:
        roster = roster.filter(Q(site_id=site_id) | Q(site__isnull=True))
    else:
        roster = roster.filter(site__isnull=True)
    ranked = {}
    # Site-specific priority supersedes branch defaults. Do not infer on-duty
    # availability from HR records or presence of a roster entry.
    for row in roster:
        key = row.employee_id
        candidate = (
            (0 if site_id and row.site_id == site_id else 1),
            row.priority, row.pk,
        )
        existing = ranked.get(key)
        if existing is None or candidate < existing[0]:
            ranked[key] = (candidate, row)

    results = []
    for person in all_people:
        if person.pk == exclude_id or not is_valid_responder(person, scope):
            continue
        match = ranked.get(person.pk)
        results.append({
            "id": person.pk, "name": person.full_name, "role": person.role,
            "backup": match is not None,
            "backup_priority": match[1].priority if match else None,
            "backup_scope": ("site" if match and match[1].site_id is not None else
                             "branch" if match else None),
            "availability_verified": False,
            **responder_availability(person,scope),
            "_sort": match[0] if match else (2, 999, person.pk),
        })
    results.sort(key=lambda x:(x["_sort"], x["name"].lower()))
    for person in results:
        del person["_sort"]
    return results[:limit]
