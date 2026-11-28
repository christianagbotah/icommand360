"""Read-only shift attendance exception monitoring.

Status describes missing self-reported timestamps only, not physical absence,
payroll entitlement, geolocation, or disciplinary findings.
"""
from datetime import timedelta

from django.db.models import Case, CharField, Count, Exists, F, OuterRef, Q, Value, When
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .models import AttendanceCorrection, ShiftAssignment

REVIEW_ROLES = {"executive", "admin", "operations", "supervisor", "hr"}
STATES = {"unconfirmed_check_in", "overdue_check_out"}


def _positive(value, key, *, min_value=0, max_value=10000):
    if (not isinstance(value, str) or not value.isascii()
            or not value.isdecimal() or len(value) > 12):
        raise ValidationError({key: "Provide a valid positive integer."})
    number = int(value)
    if number < min_value or number > max_value:
        raise ValidationError({key: "Value outside the supported range."})
    return number


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def attendance_coverage(request):
    if not request.user.is_active:
        return Response({"detail": "An active manager is required."}, status=403)
    orgs, branches = management_scopes(request.user, REVIEW_ROLES)
    if not orgs and not branches:
        return Response({"detail": "No authorized attendance management scope."}, status=403)
    window = request.query_params.get("window", "7d")
    if window not in ("7d", "30d"):
        raise ValidationError({"window": "Choose 7d or 30d."})
    state = request.query_params.get("status", "all")
    if state not in STATES and state != "all":
        raise ValidationError({"status": "Choose unconfirmed_check_in, overdue_check_out or all."})
    limit = _positive(request.query_params.get("limit", "25"), "limit", min_value=1, max_value=100)
    offset = _positive(request.query_params.get("offset", "0"), "offset")
    now = timezone.now()
    earliest = now - timedelta(days=7 if window == "7d" else 30)

    # Grants are evaluated anew for every request, including deactivated or
    # revoked branch memberships. Site/client/regional grants are excluded.
    qs = ShiftAssignment.objects.filter(
        Q(shift__organisation_id__in=orgs) | Q(shift__branch_id__in=branches),
        shift__starts_at__gte=earliest, shift__starts_at__lte=now,
        shift__ends_at__lte=now,
        shift__site__organisation_id=F("shift__organisation_id"),
        employee__organisation_id=F("shift__organisation_id"),
    ).filter(
        Q(shift__branch__isnull=True, shift__site__branch__isnull=True)
        | Q(shift__branch__organisation_id=F("shift__organisation_id"),
            shift__site__branch_id=F("shift__branch_id"))
    )
    for key, field in (("organisation", "shift__organisation_id"),
                       ("branch", "shift__branch_id")):
        value = request.query_params.get(key)
        if value is not None:
            qs = qs.filter(**{field: _positive(value, key, min_value=1, max_value=2**31 - 1)})
    # Count all ended scheduled duty assignments before exception-state filtering.
    # Never treat a manual record or a supervisor correction as physical verification.
    recorded = Q(attendance__in=("present", "late"), check_in__isnull=False)
    complete = recorded & Q(check_out__isnull=False, check_out__gt=F("check_in"))
    metrics = dict(
        scheduled_duties=Count("pk"),
        recorded_check_in=Count("pk", filter=recorded),
        recorded_complete=Count("pk", filter=complete),
        recorded_absent=Count("pk", filter=Q(attendance="absent")),
    )
    def metric_row(row):
        total = row["scheduled_duties"]
        return {**row,
            "recorded_completeness_pct": round(100*row["recorded_complete"]/total, 1) if total else None,
            "independently_verified_presence": None,
            "verification_status": "not_measured",
        }
    quality = metric_row(qs.aggregate(**metrics))
    branches_qs = qs.order_by().values("shift__organisation_id", "shift__branch_id", "shift__branch__name").annotate(
        **metrics).order_by("shift__organisation_id", "shift__branch_id")
    branch_total = branches_qs.count()
    branch_quality = [metric_row(row) for row in branches_qs[:100]]
    missing_check_in = Q(check_in__isnull=True, check_out__isnull=True, attendance="scheduled")
    missing_check_out = Q(
        check_in__isnull=False, check_out__isnull=True, attendance__in=("present", "late"),
        shift__ends_at__lt=now-timedelta(hours=12),
    )
    qs = qs.filter(missing_check_in | missing_check_out).annotate(
        exception_type=Case(
            When(missing_check_in, then=Value("unconfirmed_check_in")),
            default=Value("overdue_check_out"), output_field=CharField(),
        )
    )
    # Independent pending requests are a context flag, not an automatic
    # resolution; no write side effects occur in this endpoint.
    qs = qs.annotate(
        pending_correction=Exists(AttendanceCorrection.objects.filter(
            assignment_id=OuterRef("pk"), status="pending"))
    )
    summary = {"unconfirmed_check_in": 0, "overdue_check_out": 0}
    for item in qs.order_by().values("exception_type").annotate(n=Count("pk")):
        summary[item["exception_type"]] = item["n"]
    summary["all"] = sum(summary.values())
    total = summary["all"] if state == "all" else summary[state]
    if state != "all":
        qs = qs.filter(exception_type=state)
    rows = list(qs.select_related(
        "shift", "shift__site", "shift__branch", "employee"
    ).order_by("-shift__ends_at", "-pk")[offset:offset+limit])
    results = []
    for item in rows:
        shift = item.shift
        results.append({
            "assignment_id": item.pk,
            "organisation": shift.organisation_id,
            "branch": shift.branch_id,
            "branch_name": shift.branch.name if shift.branch_id else "Head office",
            "site_name": shift.site.name,
            "officer_name": item.employee.full_name,
            "shift_starts_at": shift.starts_at.isoformat(),
            "shift_ends_at": shift.ends_at.isoformat(),
            "attendance": item.attendance,
            "check_in": item.check_in.isoformat() if item.check_in else None,
            "check_out": item.check_out.isoformat() if item.check_out else None,
            "exception_type": item.exception_type,
            "pending_correction": bool(item.pending_correction),
        })
    next_offset = offset + len(rows) if offset + len(rows) < total else None
    response = Response({
        "results": results,
        "quality": quality,
        "branch_quality": branch_quality,
        "branch_quality_total": branch_total,
        "summary": summary,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": next_offset is not None,
        "next_offset": next_offset,
        "window": window,
        "status_filter": state,
        "as_of": now.isoformat(),
        "notice": (
            "Read-only timestamp exceptions, not evidence of physical absence; "
            "no attendance, incident, payroll or payment records were changed."
        ),
    })
    response["Cache-Control"] = "private, no-store"
    return response
