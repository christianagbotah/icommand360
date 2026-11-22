"""Authenticated guard self-service duty attendance.

This is a timestamped self-attestation only, NOT location, post, or biometric verification.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import AccessGrant, AuditEvent, Employee, ShiftAssignment
from .serializers import ShiftAssignmentSerializer


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def self_service_attendance(request, assignment_id, action):
    if action not in ("check-in", "check-out"):
        return Response({"detail": "Unknown duty action."}, status=404)

    with transaction.atomic():
        record = (ShiftAssignment.objects.select_for_update()
                  .select_related("employee", "shift", "shift__site")
                  .filter(pk=assignment_id, employee__user=request.user)
                  .first())
        if not record:
            return Response({"detail": "Assigned duty not found."}, status=404)

        employee = record.employee
        shift = record.shift
        if employee.status != Employee.Status.ACTIVE or shift.site.status != "active":
            return Response({"detail": "This duty or employee is not active."}, status=403)
        if (employee.organisation_id != shift.organisation_id or
                (shift.branch_id and employee.branch_id != shift.branch_id)):
            return Response({"detail": "Assignment scope is invalid."}, status=403)

        # Grant must still authorize this company and branch, including corporate employees.
        grant_filter = (Q(branch_id=shift.branch_id) if shift.branch_id else Q(branch__isnull=True))
        if not AccessGrant.objects.filter(
            user=request.user, organisation_id=shift.organisation_id,
            region__isnull=True, client__isnull=True, site__isnull=True
        ).filter(Q(branch__isnull=True) | grant_filter).exists():
            return Response({"detail": "Duty access is no longer authorized."}, status=403)

        now = timezone.now()
        if action == "check-in":
            if record.check_in:
                return Response({"detail": "You have already checked in for this duty."}, status=409)
            if now < shift.starts_at - timedelta(minutes=60) or now > shift.ends_at:
                return Response({"detail": "Check-in is permitted from 60 minutes before duty until its scheduled end."}, status=409)
            if record.attendance in (ShiftAssignment.Attendance.ABSENT,):
                return Response({"detail": "Duty attendance has been marked absent. Contact your supervisor."}, status=409)
            record.check_in = now
            record.attendance = (ShiftAssignment.Attendance.LATE
                                 if now > shift.starts_at + timedelta(minutes=15)
                                 else ShiftAssignment.Attendance.PRESENT)
            action_name = "self_check_in"
        else:
            if not record.check_in:
                return Response({"detail": "Check in before checking out."}, status=409)
            if record.check_out:
                return Response({"detail": "You have already checked out for this duty."}, status=409)
            if now > shift.ends_at + timedelta(hours=12):
                return Response({"detail": "Checkout window has ended. Contact your supervisor."}, status=409)
            if now <= record.check_in:
                return Response({"detail": "Checkout must follow check-in."}, status=409)
            record.check_out = now
            action_name = "self_check_out"

        record.full_clean()
        record.save(update_fields=["attendance", "check_in", "check_out", "updated_at"])
        AuditEvent.objects.create(
            organisation_id=shift.organisation_id, actor=request.user,
            action=action_name, resource="ShiftAssignment", resource_id=str(record.pk),
            changes={
                "shift_id": shift.pk, "site_id": shift.site_id,
                "branch_id": shift.branch_id, "recorded_at": now.isoformat(),
                "verification": "self_attested_only",
            },
        )
        return Response({"ok": True, "record": ShiftAssignmentSerializer(record).data,
                         "verification": "self_attested_only"})
