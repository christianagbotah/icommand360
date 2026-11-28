"""Live officer duty authorization shared by roster, attendance and handovers."""
from django.db.models import Exists, F, OuterRef, Q
from .models import AccessGrant, ShiftAssignment


def current_guard_assignments(user):
    if not user.is_authenticated or not user.is_active:
        return ShiftAssignment.objects.none()
    grants = AccessGrant.objects.filter(
        user_id=user.pk, role="guard", organisation_id=OuterRef("shift__organisation_id"),
        region__isnull=True, site__isnull=True, client__isnull=True,
    )
    branch_grants = grants.filter(branch_id=OuterRef("shift__branch_id"))
    corporate_grants = grants.filter(branch__isnull=True)
    return ShiftAssignment.objects.filter(
        employee__user_id=user.pk, employee__status="active", employee__role="guard",
        employee__organisation_id=F("shift__organisation_id"),
        shift__site__organisation_id=F("shift__organisation_id"),
        shift__site__status="active",
    ).filter(
        Q(shift__branch__isnull=True, shift__site__branch__isnull=True,
          employee__branch__isnull=True)
        | Q(shift__branch__status="active",
            shift__branch__organisation_id=F("shift__organisation_id"),
            shift__site__branch_id=F("shift__branch_id"),
            employee__branch_id=F("shift__branch_id"))
    ).annotate(branch_guard=Exists(branch_grants), corporate_guard=Exists(corporate_grants)).filter(
        Q(shift__branch__isnull=False, branch_guard=True)
        | Q(shift__branch__isnull=True, corporate_guard=True)
    )


def can_attest(user, assignment):
    return current_guard_assignments(user).filter(pk=assignment.pk).exists()
