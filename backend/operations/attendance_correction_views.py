"""Security-officer attendance dispute and independently reviewed corrections.

A correction is a documented manual decision, not evidence of physical
presence, and does not automatically change or re-run an approved payroll.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.serializers import DateTimeField

from .branch_access import management_scopes
from .duty_access import current_guard_assignments, can_attest
from .models import AccessGrant, AuditEvent, AttendanceCorrection, ShiftAssignment, Employee

REVIEW_ROLES = {"supervisor", "operations", "hr", "admin", "executive"}
TARGET = {"present", "late", "absent"}


def _iso(value):
    return value.isoformat() if value else None


def _as_id(value, name):
    if (type(value) is not int or value < 1 or value > 2**63 - 1):
        raise ValidationError({name: "Provide a valid positive record identifier."})
    return value


def _bounded_page_number(value, key, *, minimum=0, maximum=10000):
    if (not isinstance(value, str) or not value.isascii() or
            not value.isdecimal() or len(value) > 6):
        raise ValidationError({key: "Provide a valid page number."})
    number = int(value)
    if number < minimum or number > maximum:
        raise ValidationError({key: f"Choose a value from {minimum} to {maximum}."})
    return number


def _parsed_time(data, key):
    raw = data.get(key)
    if raw in (None, ""):
        return None
    if not isinstance(raw, str) or len(raw) > 38:
        raise ValidationError({key: "Provide an ISO-8601 timestamp with a timezone."})
    # Require an explicit zone: an ambiguous local timestamp cannot be audited.
    if not (raw.endswith("Z") or "+" in raw[10:] or "-" in raw[10:]):
        raise ValidationError({key: "Include a timezone offset or Z."})
    return DateTimeField().run_validation(raw)


def _review_note(value):
    if not isinstance(value, str) or not 10 <= len(value.strip()) <= 700:
        raise ValidationError({"note": "Explain the decision in 10–700 characters."})
    return value.strip()


def _snapshot(item):
    return {
        "attendance": item.attendance,
        "check_in": _iso(item.check_in),
        "check_out": _iso(item.check_out),
    }


def _payload(correction, *, viewer=None, manager_scopes=None):
    assignment = correction.assignment
    shift = assignment.shift
    original = {
        "attendance": correction.original_attendance,
        "check_in": _iso(correction.original_check_in),
        "check_out": _iso(correction.original_check_out),
    }
    # Only pending requests are stale; a reviewed correction intentionally
    # changes assignment, which is not a new conflict.
    stale_source = (correction.status == AttendanceCorrection.Status.PENDING
                    and _snapshot(assignment) != original)
    can_review = False
    if viewer is not None and manager_scopes is not None:
        orgs, branches = manager_scopes
        can_review = bool(
            correction.status == AttendanceCorrection.Status.PENDING
            and (shift.organisation_id in orgs or shift.branch_id in branches)
            and viewer.pk not in (correction.requested_by_id, assignment.employee.user_id)
        )
    return {
        "id": correction.id,
        "stale_source": stale_source,
        "can_review": can_review,
        "assignment_id": correction.assignment_id,
        "organisation": shift.organisation_id,
        "branch": shift.branch_id,
        "branch_name": shift.branch.name if shift.branch_id else "Head office",
        "site_name": shift.site.name,
        "officer_name": assignment.employee.full_name,
        "requested_by": correction.requested_by_id,
        "starts_at": _iso(shift.starts_at),
        "ends_at": _iso(shift.ends_at),
        "status": correction.status,
        "reason": correction.reason,
        "original": original,
        "proposed": {
            "attendance": correction.proposed_attendance,
            "check_in": _iso(correction.proposed_check_in),
            "check_out": _iso(correction.proposed_check_out),
        },
        "submitted_at": _iso(correction.created_at),
        "review_note": correction.review_note,
        "reviewed_at": _iso(correction.reviewed_at),
        "reviewed_by": correction.reviewed_by_id,
        "presence_verification": "manual_supervisor_review_not_physical_proof",
        "payroll_reconciliation": "manual_review_required",
    }


def _manager_scope(user):
    return management_scopes(user, REVIEW_ROLES)


def _visible(user):
    orgs, branches = _manager_scope(user)
    return AttendanceCorrection.objects.filter(
        Q(requested_by=user, assignment_id__in=current_guard_assignments(user).values('pk')) |
        Q(assignment__shift__organisation_id__in=orgs) |
        Q(assignment__shift__branch_id__in=branches)
    ).filter(assignment__shift__site__organisation_id=F("assignment__shift__organisation_id")).filter(
        Q(assignment__shift__branch__isnull=True, assignment__shift__site__branch__isnull=True)
        | Q(assignment__shift__branch__organisation_id=F("assignment__shift__organisation_id"),
            assignment__shift__site__branch_id=F("assignment__shift__branch_id"))
    ).select_related(
        "assignment", "assignment__shift", "assignment__shift__site",
        "assignment__shift__branch", "assignment__employee",
    ).distinct()


def _managed(user, record):
    orgs, branches = _manager_scope(user)
    return (record.assignment.shift.organisation_id in orgs or
            record.assignment.shift.branch_id in branches)


def _validate_proposed(assignment, attendance, check_in, check_out):
    shift = assignment.shift
    if attendance not in TARGET:
        raise ValidationError({"attendance": "Choose present, late or absent."})
    if attendance == "absent":
        if check_in or check_out:
            raise ValidationError({"attendance": "Absent requires no claimed check-in or checkout."})
        return
    if not check_in:
        raise ValidationError({"check_in": "Provide the claimed check-in timestamp."})
    if check_in < shift.starts_at - timedelta(hours=1) or check_in > shift.ends_at:
        raise ValidationError({"check_in": "Check-in must fall within the scheduled duty window."})
    if check_out:
        if check_out <= check_in or check_out > shift.ends_at + timedelta(hours=12):
            raise ValidationError({"check_out": "Checkout must follow check-in and be within 12 hours after duty."})
    expected = "late" if check_in > shift.starts_at + timedelta(minutes=15) else "present"
    if attendance != expected:
        raise ValidationError({"attendance": f"Claimed check-in time corresponds to {expected} attendance."})


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def corrections(request):
    if not request.user.is_active:
        return Response({"detail": "Inactive accounts cannot access attendance corrections."}, status=403)
    if request.method == "GET":
        queryset = _visible(request.user)
        manager_scopes = _manager_scope(request.user)
        limit = _bounded_page_number(request.query_params.get("limit", "100"),
                                     "limit", minimum=1, maximum=100)
        offset = _bounded_page_number(request.query_params.get("offset", "0"),
                                      "offset")
        for key, field in (
            ("organisation", "assignment__shift__organisation_id"),
            ("branch", "assignment__shift__branch_id"),
        ):
            value = request.query_params.get(key)
            if value:
                if (not value.isascii() or not value.isdecimal() or
                        len(value) > 12 or int(value) < 1):
                    raise ValidationError({key: "Provide a positive numeric identifier."})
                queryset = queryset.filter(**{field: int(value)})
        state = request.query_params.get("status", "pending")
        if state != "all" and state not in AttendanceCorrection.Status.values:
            raise ValidationError({"status": "Choose pending, approved, rejected or all."})
        # Aggregation runs AFTER tenant/branch filters, BEFORE status pagination.
        # No private sibling-branch totals or unbounded payloads are exposed.
        summary = {"pending": 0, "approved": 0, "rejected": 0}
        for row in queryset.order_by().values("status").annotate(n=Count("pk")):
            if row["status"] in summary:
                summary[row["status"]] = row["n"]
        summary["all"] = sum(summary.values())
        total = summary["all"] if state == "all" else summary[state]
        if state != "all":
            queryset = queryset.filter(status=state)
        results = list(queryset.order_by("-created_at", "-pk")[offset:offset + limit])
        next_offset = offset + len(results) if offset + len(results) < total else None
        return Response({
            "results": [_payload(record, viewer=request.user, manager_scopes=manager_scopes)
                        for record in results],
            "limit": limit,
            "offset": offset,
            "total": total,
            "summary": summary,
            "has_more": next_offset is not None,
            "next_offset": next_offset,
            "status_filter": state,
            "as_of": timezone.now().isoformat(),
            "notice": "Manual attendance correction requests; not verified GPS, biometrics or payroll settlement.",
        })

    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit a JSON request."})
    _as_id(request.data.get("assignment_id"), "assignment_id")
    reason = request.data.get("reason")
    if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 700:
        raise ValidationError({"reason": "Explain the requested correction in 10–700 characters."})
    desired = request.data.get("attendance")
    check_in = _parsed_time(request.data, "check_in")
    check_out = _parsed_time(request.data, "check_out")
    with transaction.atomic():
        # branch is a nullable FK: joining it with SELECT FOR UPDATE causes
        # PostgreSQL to reject locking the nullable side of an OUTER JOIN.
        # Lock only required nonnullable relations and load branch lazily
        # for response metadata after validation.
        assignment = (ShiftAssignment.objects.select_for_update(of=("self",))
                      .select_related("shift", "shift__site", "employee")
                      .filter(pk=request.data["assignment_id"], employee__user=request.user)
                      .first())
        if assignment is None:
            return Response({"detail": "Assigned duty not found."}, status=404)
        shift = assignment.shift
        if not can_attest(request.user, assignment):
            return Response({"detail": "Duty access has been revoked or duty is inactive."}, status=403)
        now = timezone.now()
        if not (shift.starts_at - timedelta(hours=1) <= now <= shift.ends_at + timedelta(days=14)):
            return Response({"detail": "Corrections may be requested during duty or within 14 days after its end."}, status=409)
        if AttendanceCorrection.objects.filter(assignment=assignment, status="pending").exists():
            return Response({"detail": "A correction is already awaiting review."}, status=409)
        _validate_proposed(assignment, desired, check_in, check_out)
        if _snapshot(assignment) == {
            "attendance": desired, "check_in": _iso(check_in), "check_out": _iso(check_out)
        }:
            return Response({"detail": "No change to the recorded attendance was requested."}, status=409)
        record = AttendanceCorrection(
            assignment=assignment, requested_by=request.user, reason=reason.strip(),
            proposed_attendance=desired, proposed_check_in=check_in, proposed_check_out=check_out,
            original_attendance=assignment.attendance,
            original_check_in=assignment.check_in, original_check_out=assignment.check_out,
        )
        try:
            record.full_clean()
        except DjangoValidationError as exc:
            raise ValidationError({"detail": exc.messages})
        try:
            with transaction.atomic():
                record.save()
        except IntegrityError:
            return Response({"detail": "A correction is already awaiting review."}, status=409)
        AuditEvent.objects.create(
            organisation_id=shift.organisation_id, actor=request.user,
            action="attendance_correction_requested", resource="AttendanceCorrection",
            resource_id=str(record.id),
            changes={
                "assignment_id": assignment.id, "branch_id": shift.branch_id,
                "reason": reason.strip(), "original": _snapshot(assignment),
                "proposed": {"attendance": desired, "check_in": _iso(check_in), "check_out": _iso(check_out)},
                "physical_presence_verified": False,
            },
        )
    return Response({"ok": True, "correction": _payload(record)}, status=201)


def _duty_evidence(assignment):
    # Only application-generated self-attestation audit records for this
    # exact duty and original operating scope. No URLs or evidence uploads.
    shift = assignment.shift
    return AuditEvent.objects.filter(
        organisation_id=shift.organisation_id, resource="ShiftAssignment",
        resource_id=str(assignment.pk), action__in=("self_check_in", "self_check_out"),
        changes__shift_id=shift.pk, changes__site_id=shift.site_id,
        changes__branch_id=shift.branch_id,
    ).order_by("-occurred_at", "-pk")


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def correction_evidence(request, correction_id):
    record = _visible(request.user).filter(pk=correction_id).first()
    if not request.user.is_active or record is None or not _managed(request.user, record):
        return Response({"detail": "Correction not found."}, status=404)
    candidates = _duty_evidence(record.assignment)
    decision = AuditEvent.objects.filter(organisation_id=record.assignment.shift.organisation_id,
        resource="AttendanceCorrection", resource_id=str(record.pk),
        action__in=("attendance_correction_approved", "attendance_correction_rejected")
    ).order_by("-pk").first()
    response = Response({
        "results": [{"id": event.pk, "action": event.action, "occurred_at": _iso(event.occurred_at)}
                    for event in candidates[:50]],
        "total": candidates.count(),
        "reviewed_evidence_ids": decision.changes.get("evidence_event_ids", []) if decision else [],
        "notice": "Application self-attestations only; not independent evidence of physical presence.",
    })
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide_correction(request, correction_id):
    if not request.user.is_active:
        return Response({"detail": "An active reviewer is required."}, status=403)
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit a JSON review."})
    action = request.data.get("action")
    if action not in ("approve", "reject"):
        raise ValidationError({"action": "Choose approve or reject."})
    note = _review_note(request.data.get("note"))
    raw_evidence = request.data.get("evidence_event_ids", [])
    if (not isinstance(raw_evidence, list) or len(raw_evidence)>20
            or any(type(value) is not int or value<1 or value>2**63-1 for value in raw_evidence)):
        raise ValidationError({"evidence_event_ids": "Choose up to 20 internal audit event identifiers."})
    if len(set(raw_evidence)) != len(raw_evidence):
        raise ValidationError({"evidence_event_ids": "Duplicate evidence references are not permitted."})
    with transaction.atomic():
        # First enforce tenant/branch visibility; then acquire the assignment
        # lock BEFORE the correction row. Avoid SELECT FOR UPDATE on nullable
        # select_related branch joins, which PostgreSQL correctly refuses.
        visible = _visible(request.user).filter(pk=correction_id).first()
        if visible is None:
            return Response({"detail": "Correction not found."}, status=404)
        if not _managed(request.user, visible):
            return Response({"detail": "A supervisor or manager must review this branch."}, status=403)
        if request.user.pk in (visible.requested_by_id, visible.assignment.employee.user_id):
            return Response({"detail": "You cannot review your own attendance correction."}, status=403)
        assignment = (ShiftAssignment.objects.select_for_update(of=("self",))
                      .select_related("shift", "employee")
                      .get(pk=visible.assignment_id))
        record = AttendanceCorrection.objects.select_for_update().get(pk=visible.pk)
        if not _managed(request.user, record) or not _visible(request.user).filter(pk=record.pk).exists():
            return Response({"detail": "Correction not found."}, status=404)
        if request.user.pk in (record.requested_by_id, assignment.employee.user_id):
            return Response({"detail": "You cannot review your own attendance correction."}, status=403)
        if record.status != AttendanceCorrection.Status.PENDING:
            return Response({"detail": "This correction has already been reviewed."}, status=409)
        evidence_ids = sorted(_duty_evidence(assignment).filter(pk__in=raw_evidence).values_list("pk", flat=True))
        if evidence_ids != sorted(raw_evidence):
            raise ValidationError({"evidence_event_ids": "One or more references are not eligible for this duty."})
        source_at_review = _snapshot(assignment)
        stale_source = source_at_review != {
            "attendance": record.original_attendance,
            "check_in": _iso(record.original_check_in),
            "check_out": _iso(record.original_check_out),
        }
        if stale_source and action == "approve":
            return Response({
                "detail": "The original attendance has changed. This request cannot overwrite new evidence."
            }, status=409)
        # A rejection does not touch the assignment. Allowing a separate
        # supervisor to reject a stale claim closes an otherwise permanent
        # pending-request blocker without destroying newer duty evidence.
        if action == "approve":
            if assignment.employee.user_id != record.requested_by_id or not can_attest(record.requested_by, assignment):
                return Response({"detail": "Officer duty access changed. Reject and investigate; no attendance changes applied."}, status=409)
            _validate_proposed(
                assignment, record.proposed_attendance,
                record.proposed_check_in, record.proposed_check_out,
            )
            assignment.attendance = record.proposed_attendance
            assignment.check_in = record.proposed_check_in
            assignment.check_out = record.proposed_check_out
            try:
                assignment.full_clean()
            except DjangoValidationError as exc:
                raise ValidationError({"detail": exc.messages})
            assignment.save(update_fields=["attendance", "check_in", "check_out", "updated_at"])
            record.status = AttendanceCorrection.Status.APPROVED
        else:
            record.status = AttendanceCorrection.Status.REJECTED
        record.reviewed_by = request.user
        record.reviewed_at = timezone.now()
        record.review_note = note
        # A rejected historical claim remains closable after staff reassignment.
        if action == "approve":
            record.full_clean()
        record.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note", "updated_at"])
        AuditEvent.objects.create(
            organisation_id=assignment.shift.organisation_id, actor=request.user,
            action="attendance_correction_" + record.status,
            resource="AttendanceCorrection", resource_id=str(record.pk),
            changes={
                "assignment_id": assignment.pk, "branch_id": assignment.shift.branch_id,
                "reason": record.reason, "review_note": note,
                "original": {
                    "attendance": record.original_attendance,
                    "check_in": _iso(record.original_check_in),
                    "check_out": _iso(record.original_check_out),
                },
                "proposed": {
                    "attendance": record.proposed_attendance,
                    "check_in": _iso(record.proposed_check_in),
                    "check_out": _iso(record.proposed_check_out),
                },
                "physical_presence_verified": False,
                "automatic_payroll_adjustment": False,
                "evidence_event_ids": evidence_ids,
                "evidence_kind": "self_attestation_audit_only",
                "source_was_stale_at_review": stale_source,
                "recorded_source_at_review": source_at_review,
            },
        )
    return Response({"ok": True, "correction": _payload(record),
                     "notice": "Manual reviewer decision recorded. Payroll must be reconciled independently."})
