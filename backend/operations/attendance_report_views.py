"""Branch/site shift attendance coverage — read-only management intelligence.

Each duty assignment belongs to exactly one recorded-timestamp category.
No category establishes physical presence, absence, proof of patrol, or payroll.
"""
from datetime import timedelta

from django.db.models import Case, CharField, Count, F, Q, Value, When
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .attendance_coverage_views import REVIEW_ROLES, _positive
from .branch_access import management_scopes
from .models import ShiftAssignment

CATEGORIES = (
    "completed", "checked_in", "awaiting_check_in", "ended_unconfirmed",
    "overdue_check_out", "recorded_absent", "requires_review",
)


def _classification(now):
    """Disjoint, exhaustive categories based only on stored attendance data."""
    expected = Q(attendance__in=("present", "late"))
    clean_absent = Q(attendance="absent", check_in__isnull=True, check_out__isnull=True)
    completed = expected & Q(check_in__isnull=False, check_out__isnull=False)
    overtime = expected & Q(
        check_in__isnull=False, check_out__isnull=True,
        shift__ends_at__lt=now - timedelta(hours=12),
    )
    in_progress = expected & Q(check_in__isnull=False, check_out__isnull=True)
    unconfirmed = Q(
        attendance="scheduled", check_in__isnull=True, check_out__isnull=True,
        shift__ends_at__lte=now,
    )
    expected_checkin = Q(
        attendance="scheduled", check_in__isnull=True, check_out__isnull=True,
        shift__ends_at__gt=now,
    )
    return Case(
        When(clean_absent, then=Value("recorded_absent")),
        When(completed, then=Value("completed")),
        When(overtime, then=Value("overdue_check_out")),
        When(in_progress, then=Value("checked_in")),
        When(unconfirmed, then=Value("ended_unconfirmed")),
        When(expected_checkin, then=Value("awaiting_check_in")),
        default=Value("requires_review"),
        output_field=CharField(),
    )


def _count_annotations():
    return {
        "total": Count("pk"),
        **{state: Count("pk", filter=Q(coverage_status=state)) for state in CATEGORIES},
    }


def _as_totals(record):
    return {field: int(record.get(field) or 0) for field in ("total", *CATEGORIES)}


def _needs_followup(row):
    return sum(row[state] for state in
               ("ended_unconfirmed", "overdue_check_out", "requires_review"))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def attendance_report(request):
    user = request.user
    if not user.is_active:
        return Response({"detail": "An active manager is required."}, status=403)
    orgs, branch_ids = management_scopes(user, REVIEW_ROLES)
    if not orgs and not branch_ids:
        return Response({"detail": "No authorized attendance management scope."}, status=403)
    window = request.query_params.get("window", "7d")
    if window not in ("7d", "30d"):
        raise ValidationError({"window": "Choose 7d or 30d."})
    site_limit = _positive(request.query_params.get("site_limit", "25"),
                           "site_limit", min_value=1, max_value=50)
    site_offset = _positive(request.query_params.get("site_offset", "0"), "site_offset")
    now = timezone.now()

    # Re-evaluate live company/branch grants for EVERY request; a broad
    # region/client/site grant cannot grant wider attendance visibility.
    scope = Q(shift__organisation_id__in=orgs)
    if branch_ids:
        scope |= Q(
            shift__branch_id__in=branch_ids,
            shift__branch__organisation_id=F("shift__organisation_id"),
        )
    records = ShiftAssignment.objects.filter(
        scope, shift__starts_at__gte=now-timedelta(days=7 if window == "7d" else 30),
        shift__starts_at__lte=now,
    )
    for name, column in (
        ("organisation", "shift__organisation_id"),
        ("branch", "shift__branch_id"),
        ("site", "shift__site_id"),
    ):
        raw = request.query_params.get(name)
        if raw is not None:
            records = records.filter(
                **{column: _positive(raw, name, min_value=1, max_value=2**31-1)}
            )
    records = records.annotate(coverage_status=_classification(now))
    totals = _as_totals(records.aggregate(**_count_annotations()))
    branches = list(
        records.values("shift__branch_id", "shift__branch__name")
        .annotate(**_count_annotations())
        .order_by("-total", "shift__branch_id")[:51]
    )
    total_branches = records.order_by().values("shift__branch_id").distinct().count()
    branch_rows = []
    for entry in branches[:50]:
        counts = _as_totals(entry)
        branch_rows.append({
            "branch": entry["shift__branch_id"],
            "branch_name": entry["shift__branch__name"] or "Head office",
            **counts, "needs_followup": _needs_followup(counts),
        })

    # Bounded pagination over SQL aggregate groups: never pull all tenants'
    # officers or export unbounded personally identifying records.
    sites = records.values(
        "shift__site_id", "shift__site__name",
        "shift__branch_id", "shift__branch__name",
    ).annotate(**_count_annotations())
    site_total = sites.count()
    site_rows = []
    for entry in sites.order_by("-total", "shift__site_id")[site_offset:site_offset+site_limit]:
        counts = _as_totals(entry)
        site_rows.append({
            "site": entry["shift__site_id"],
            "site_name": entry["shift__site__name"],
            "branch": entry["shift__branch_id"],
            "branch_name": entry["shift__branch__name"] or "Head office",
            **counts, "needs_followup": _needs_followup(counts),
        })
    next_offset = site_offset+len(site_rows) if site_offset+len(site_rows)<site_total else None
    return Response({
        "window": window,
        "as_of": now.isoformat(),
        "summary": {**totals, "needs_followup": _needs_followup(totals)},
        "branches": branch_rows,
        "branches_total": total_branches,
        "branches_truncated": total_branches > 50,
        "sites": site_rows,
        "sites_total": site_total,
        "site_offset": site_offset,
        "site_limit": site_limit,
        "site_has_more": next_offset is not None,
        "site_next_offset": next_offset,
        "notice": (
            "Stored duty check-in/out coverage only, not verified physical presence "
            "or an absence/payroll finding. No source records were changed."
        ),
    })
