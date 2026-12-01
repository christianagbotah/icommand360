"""Patrol planning and checkpoint proof-of-code workflows.

Do not interpret checkpoint code entry as verified geolocation or surveillance evidence.
"""
import re
import secrets
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.db.models import Q, Max, F, Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from .models import (
    AccessGrant, AuditEvent, Branch, Deployment, Employee, Organisation, Site,
    PatrolRoute, PatrolCheckpoint, PatrolRound, PatrolVisit,
)
from .branch_access import management_scopes


MANAGERS = {"admin", "executive", "operations", "supervisor"}
TAG_CODE_BYTES = 6  # 12-character randomly generated site label; shown only once.


class PatrolAttemptThrottle(UserRateThrottle):
    scope = "patrol_checkpoint"
    rate = "30/hour"


def integer(value, field):
    if type(value) is not int or value < 1:
        raise ValidationError({field: "Provide a valid positive integer."})
    return value


def parse_json(request):
    data = request.data
    if not isinstance(data, dict):
        raise ValidationError({"detail": "Provide a JSON object."})
    return data


def accessible_branches(user):
    return management_scopes(user, MANAGERS)


def manager_can(user, organisation_id, branch_id):
    organisations, branches = accessible_branches(user)
    return organisation_id in organisations or branch_id in branches


def require_manager(user, route):
    if not manager_can(user, route.organisation_id, route.branch_id):
        raise PermissionDenied("No patrol management permission for this operating branch.")


def _query_scope(queryset, user):
    org_ids, branch_ids = accessible_branches(user)
    return queryset.filter(Q(organisation_id__in=org_ids) | Q(branch_id__in=branch_ids))


def _manager_routes(user):
    org_ids, branch_ids = accessible_branches(user)
    return PatrolRoute.objects.filter(
        Q(organisation_id__in=org_ids) | Q(branch_id__in=branch_ids)
    ).select_related("site", "branch").prefetch_related("checkpoints").distinct()


def _manager_rounds(user):
    org_ids, branch_ids = accessible_branches(user)
    return PatrolRound.objects.filter(
        Q(route__organisation_id__in=org_ids) | Q(route__branch_id__in=branch_ids)
    ).select_related("route", "route__site", "officer").prefetch_related(
        "route__checkpoints", "visits"
    ).distinct()


def _audit(user, route, action, pk, details):
    AuditEvent.objects.create(
        actor=user, organisation_id=route.organisation_id,
        resource="Patrol", resource_id=str(pk), action=action,
        changes={"branch_id": route.branch_id, "site_id": route.site_id, **details},
    )


def _route_data(route):
    return {
        "id": route.pk, "organisation": route.organisation_id, "branch": route.branch_id,
        "branch_name": route.branch.name, "site": route.site_id,
        "site_name": route.site.name, "code": route.code, "name": route.name,
        "active": route.active,
        "checkpoints": [{
            "id": x.pk, "sequence": x.sequence, "name": x.name,
            "instructions": x.instructions, "active": x.active
        } for x in route.checkpoints.all()],
    }


def _round_data(item):
    visited = {v.checkpoint_id: v for v in item.visits.all()}
    steps = [{
        "id": cp.pk, "sequence": cp.sequence, "name": cp.name,
        "instructions": cp.instructions,
        "recorded_at": visited[cp.pk].recorded_at.isoformat() if cp.pk in visited else None,
        "needs_attention": visited[cp.pk].needs_attention if cp.pk in visited else False,
        "note": visited[cp.pk].note if cp.pk in visited else "",
    } for cp in item.route.checkpoints.all() if cp.active]
    return {
        "id": item.pk, "route": item.route_id, "route_name": item.route.name,
        "site_name": item.route.site.name, "branch": item.route.branch_id,
        "organisation": item.route.organisation_id,
        "officer": item.officer_id, "officer_name": item.officer.full_name,
        "scheduled_start": item.scheduled_start.isoformat(),
        "scheduled_end": item.scheduled_end.isoformat(), "status": item.status,
        "started_at": item.started_at.isoformat() if item.started_at else None,
        "finished_at": item.finished_at.isoformat() if item.finished_at else None,
        "completed_count": sum(1 for step in steps if step["recorded_at"]),
        "total_count": len(steps),
        "has_exception": any(step["needs_attention"] for step in steps),
        "checkpoints": steps, "verification": "code_knowledge_only",
    }


def _filter_org_branch(request, queryset, org_field="organisation_id", branch_field="branch_id"):
    org = request.query_params.get("organisation")
    branch = request.query_params.get("branch")
    if org:
        if not org.isdecimal(): raise ValidationError({"organisation": "Invalid organisation."})
        queryset = queryset.filter(**{org_field: int(org)})
    if branch:
        if not branch.isdecimal(): raise ValidationError({"branch": "Invalid branch."})
        queryset = queryset.filter(**{branch_field: int(branch)})
    return queryset


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def routes(request):
    if request.method == "GET":
        qs = _filter_org_branch(request, _manager_routes(request.user))
        return Response({"results": [_route_data(r) for r in qs[:150]]})

    data = parse_json(request)
    organisation = get_object_or_404(Organisation, pk=integer(data.get("organisation"), "organisation"))
    branch = get_object_or_404(Branch, pk=integer(data.get("branch"), "branch"),
                               organisation=organisation, status="active")
    site = get_object_or_404(Site, pk=integer(data.get("site"), "site"), organisation=organisation,
                             branch=branch, status="active")
    if not manager_can(request.user, organisation.pk, branch.pk):
        raise PermissionDenied("No patrol route creation permission for this branch.")
    code = str(data.get("code", "")).strip().upper()
    name = str(data.get("name", "")).strip()
    if not re.fullmatch(r"[A-Z0-9-]{3,35}", code):
        raise ValidationError({"code": "Use 3–35 letters, numbers or hyphens."})
    if not (3 <= len(name) <= 160):
        raise ValidationError({"name": "Route name must contain 3–160 characters."})
    with transaction.atomic():
        if PatrolRoute.objects.filter(organisation=organisation, code=code).exists():
            raise ValidationError({"code": "This route code is already in use."})
        route = PatrolRoute(organisation=organisation, branch=branch, site=site,
                            code=code, name=name, created_by=request.user)
        route.full_clean()
        route.save()
        _audit(request.user, route, "patrol_route_created", route.pk, {"route_code": code})
    return Response(_route_data(route), status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_checkpoint(request, route_id):
    data = parse_json(request)
    name = str(data.get("name", "")).strip()
    instructions = str(data.get("instructions", "")).strip()
    if not 2 <= len(name) <= 120:
        raise ValidationError({"name": "Checkpoint name must contain 2–120 characters."})
    if len(instructions) > 300:
        raise ValidationError({"instructions": "Maximum 300 characters."})
    with transaction.atomic():
        route = get_object_or_404(PatrolRoute.objects.select_for_update()
                                  .select_related("site", "branch"), pk=route_id, active=True)
        require_manager(request.user, route)
        if PatrolRound.objects.filter(route=route).exists():
            raise ValidationError({"detail": "Route checkpoints are frozen once the first patrol is scheduled. Create a new route version."})
        sequence = (PatrolCheckpoint.objects.filter(route=route).aggregate(m=Max("sequence"))["m"] or 0) + 1
        code = secrets.token_hex(TAG_CODE_BYTES).upper()
        checkpoint = PatrolCheckpoint(
            route=route, sequence=sequence, name=name, instructions=instructions,
            code_hash=make_password(code),
        )
        checkpoint.full_clean()
        checkpoint.save()
        _audit(request.user, route, "patrol_checkpoint_created", checkpoint.pk,
               {"route_id": route.pk, "sequence": sequence})
    response=Response({
        "id": checkpoint.pk, "sequence": sequence, "name": name,
        "checkpoint_code_once": code,
        "notice": "Print or securely place this checkpoint code at its intended post. It will not be shown again.",
    }, status=201)
    response["Cache-Control"]="private, no-store"
    return response


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def rotate_checkpoint(request, route_id, checkpoint_id):
    with transaction.atomic():
        route = get_object_or_404(PatrolRoute.objects.select_for_update(), pk=route_id)
        require_manager(request.user, route)
        checkpoint = get_object_or_404(PatrolCheckpoint.objects.select_for_update(),
                                       pk=checkpoint_id, route=route, active=True)
        if PatrolRound.objects.filter(route=route, status__in=[
            PatrolRound.Status.SCHEDULED, PatrolRound.Status.IN_PROGRESS,
        ]).exists():
            raise ValidationError({"detail": "Cannot rotate checkpoint codes while patrols are scheduled or underway."})
        code = secrets.token_hex(TAG_CODE_BYTES).upper()
        checkpoint.code_hash = make_password(code)
        checkpoint.save(update_fields=["code_hash", "updated_at"])
        _audit(request.user, route, "patrol_checkpoint_rotated", checkpoint.pk,
               {"route_id": route.pk, "sequence": checkpoint.sequence})
    response=Response({"id": checkpoint.pk, "checkpoint_code_once": code,
                     "notice": "The old code has been invalidated; distribute this new code securely."})
    response["Cache-Control"]="private, no-store"
    return response


def _valid_deployment(officer, route, date):
    return Deployment.objects.filter(
        employee=officer, organisation=route.organisation, branch=route.branch, site=route.site,
        status=Deployment.Status.ACTIVE, starts_on__lte=date
    ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=date)).exists()


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def rounds(request):
    if request.method == "GET":
        queryset = _filter_org_branch(
            request, _manager_rounds(request.user),
            org_field="route__organisation_id", branch_field="route__branch_id"
        )
        return Response({"results": [_round_data(round) for round in queryset[:150]]})

    data = parse_json(request)
    route = get_object_or_404(PatrolRoute.objects.select_related("site", "branch"),
                               pk=integer(data.get("route"), "route"), active=True)
    require_manager(request.user, route)
    officer = get_object_or_404(Employee, pk=integer(data.get("officer"), "officer"),
                                organisation=route.organisation, branch=route.branch,
                                status=Employee.Status.ACTIVE)
    if officer.role not in (Employee.Role.GUARD, Employee.Role.SUPERVISOR):
        raise ValidationError({"officer": "Assign an active guard or field supervisor."})
    if not officer.user_id or not officer.user.is_active:
        raise ValidationError({"officer": "Officer needs an active login to verify patrols."})
    if not AccessGrant.objects.filter(
        user=officer.user, organisation=route.organisation,
        branch=route.branch, role__in=["guard", "supervisor"],
        region__isnull=True, client__isnull=True, site__isnull=True,
    ).exists():
        raise ValidationError({"officer": "Officer must have branch-scoped security access."})
    if not PatrolCheckpoint.objects.filter(route=route, active=True).exists():
        raise ValidationError({"route": "Add at least one checkpoint before scheduling."})
    try:
        from django.utils.dateparse import parse_datetime
        start = parse_datetime(data.get("scheduled_start", ""))
        end = parse_datetime(data.get("scheduled_end", ""))
    except (ValueError, TypeError):
        start, end = None, None
    if not start or not end or timezone.is_naive(start) or timezone.is_naive(end):
        raise ValidationError({"scheduled_start": "Provide timezone-aware start and end timestamps."})
    if end <= start or end - start > timedelta(hours=12):
        raise ValidationError({"scheduled_end": "Round must last more than zero and no longer than 12 hours."})
    if start < timezone.now() - timedelta(minutes=30) or start > timezone.now() + timedelta(days=180):
        raise ValidationError({"scheduled_start": "Schedule from the current duty window up to 180 days ahead."})
    if not _valid_deployment(officer, route, timezone.localtime(start).date()):
        raise ValidationError({"officer": "Officer needs an active deployment at this site for the patrol date."})
    with transaction.atomic():
        route=PatrolRoute.objects.select_for_update(of=("self",)).get(pk=route.pk)
        require_manager(request.user,route)
        officer=Employee.objects.select_for_update(of=("self",)).filter(pk=officer.pk,
            organisation_id=route.organisation_id,branch_id=route.branch_id,status="active",
            role__in=("guard","supervisor"),user__is_active=True).first()
        if officer is None or not AccessGrant.objects.filter(user_id=officer.user_id,
            organisation_id=route.organisation_id,branch_id=route.branch_id,role__in=("guard","supervisor"),
            region__isnull=True,site__isnull=True,client__isnull=True).exists():
            raise ValidationError({"officer":"Officer scope changed; refresh before scheduling."})
        if not route.active or route.site.status!="active" or route.branch.status!="active" or not _valid_deployment(officer,route,timezone.localtime(start).date()):
            raise ValidationError({"route":"Route or deployment changed; refresh before scheduling."})
        if PatrolRound.objects.filter(route=route, officer=officer, scheduled_start=start).exists():
            raise ValidationError({"scheduled_start": "Duplicate patrol schedule for this officer and route."})
        item = PatrolRound(route=route, officer=officer, scheduled_start=start,
                           scheduled_end=end, created_by=request.user)
        item.full_clean()
        item.save()
        _audit(request.user, route, "patrol_round_scheduled", item.pk,
               {"officer_id": officer.pk, "scheduled_start": start.isoformat()})
    item = _manager_rounds(request.user).get(pk=item.pk)
    return Response(_round_data(item), status=201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_rounds(request):
    grants=AccessGrant.objects.filter(user=request.user, organisation_id=OuterRef("route__organisation_id"),
        branch_id=OuterRef("route__branch_id"), region__isnull=True,client__isnull=True,site__isnull=True,
        role=OuterRef("officer__role"))
    qs=PatrolRound.objects.filter(officer__user=request.user,officer__user__is_active=True,
        officer__status="active",officer__role__in=("guard","supervisor"),route__active=True,
        route__branch__status="active",route__site__status="active",
        route__branch__organisation_id=F("route__organisation_id"),
        route__site__organisation_id=F("route__organisation_id"),
        route__site__branch_id=F("route__branch_id"),
        officer__organisation_id=F("route__organisation_id"),officer__branch_id=F("route__branch_id")
    ).annotate(live_grant=Exists(grants)).filter(live_grant=True).select_related(
        "route","route__site","officer").prefetch_related("route__checkpoints","visits").order_by("-scheduled_start","-pk")
    response=Response({"results":[_round_data(r) for r in qs[:80]]})
    response["Cache-Control"]="private, no-store"
    return response


def _officer_access(user,item):
    officer,route=item.officer,item.route
    if not user.is_active or officer.user_id!=user.pk or officer.status!="active" or officer.role not in ("guard","supervisor"):
        return False
    if (not route.active or route.site.status!="active" or route.branch.status!="active"
        or route.branch.organisation_id!=route.organisation_id or route.site.organisation_id!=route.organisation_id
        or route.site.branch_id!=route.branch_id or officer.organisation_id!=route.organisation_id
        or officer.branch_id!=route.branch_id):
        return False
    return AccessGrant.objects.filter(user=user,organisation_id=route.organisation_id,
        branch_id=route.branch_id,role=officer.role,region__isnull=True,client__isnull=True,site__isnull=True).exists()



@api_view(["POST"])
@permission_classes([IsAuthenticated])
def start_round(request, round_id):
    with transaction.atomic():
        item = get_object_or_404(PatrolRound.objects.select_for_update().select_related(
            "route", "route__site", "officer"
        ), pk=round_id, officer__user=request.user)
        if not _officer_access(request.user, item):
            raise PermissionDenied("Patrol access is no longer valid.")
        now = timezone.now()
        if item.status != PatrolRound.Status.SCHEDULED:
            return Response({"detail": "This patrol is already started or completed."}, status=409)
        if now < item.scheduled_start - timedelta(minutes=30) or now > item.scheduled_end:
            return Response({"detail": "Patrol starts at most 30 minutes before its scheduled time and before its end."}, status=409)
        if not _valid_deployment(item.officer, item.route, timezone.localtime(now).date()):
            raise PermissionDenied("Active site deployment is required.")
        item.started_at = now
        item.status = PatrolRound.Status.IN_PROGRESS
        item.save(update_fields=["status", "started_at", "updated_at"])
        _audit(request.user, item.route, "patrol_round_started", item.pk,
               {"officer_id": item.officer_id, "timestamp": now.isoformat()})
    return Response({"ok": True, "status": item.status})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([PatrolAttemptThrottle])
def verify_checkpoint(request, round_id, checkpoint_id):
    data = parse_json(request)
    code = data.get("code")
    note = data.get("note", "")
    attention = data.get("needs_attention", False)
    if not isinstance(code, str) or not re.fullmatch(r"[A-Fa-f0-9]{12}", code.strip()):
        raise ValidationError({"code": "Enter the 12-character code printed at the checkpoint."})
    if not isinstance(note, str) or len(note) > 500 or type(attention) is not bool:
        raise ValidationError({"detail": "Invalid patrol observation."})
    with transaction.atomic():
        item = get_object_or_404(PatrolRound.objects.select_for_update().select_related(
            "route", "route__site", "officer"
        ), pk=round_id, officer__user=request.user)
        if not _officer_access(request.user, item):
            raise PermissionDenied("Patrol access is no longer valid.")
        if item.status != PatrolRound.Status.IN_PROGRESS:
            return Response({"detail": "Start your patrol before recording checkpoints."}, status=409)
        now = timezone.now()
        if now > item.scheduled_end + timedelta(hours=2):
            return Response({"detail": "Checkpoint window has ended. Contact the supervisor."}, status=409)
        if not _valid_deployment(item.officer,item.route,timezone.localtime(now).date()):
            raise PermissionDenied("Active site deployment is required.")
        checkpoint = get_object_or_404(PatrolCheckpoint, pk=checkpoint_id,
                                       route=item.route, active=True)
        if PatrolVisit.objects.filter(round=item, checkpoint=checkpoint).exists():
            return Response({"detail": "This checkpoint has already been recorded."}, status=409)
        pending = PatrolCheckpoint.objects.filter(
            route=item.route, active=True
        ).exclude(pk__in=PatrolVisit.objects.filter(round=item).values("checkpoint_id")).order_by("sequence").first()
        if not pending or pending.pk != checkpoint.pk:
            return Response({"detail": "Complete the checkpoints in their assigned order."}, status=409)
        # Durable per-round/checkpoint limit under the round transaction lock.
        # Cache throttling remains defense in depth; failed attempts survive worker restart.
        failures=AuditEvent.objects.filter(organisation_id=item.route.organisation_id,actor=request.user,
            resource="Patrol",resource_id=str(item.pk),action="patrol_checkpoint_denied",
            occurred_at__gte=now-timedelta(minutes=15),changes__checkpoint_id=checkpoint.pk,
            changes__reason="invalid_code")
        if failures.count()>=5:
            response=Response({"detail":"Checkpoint attempt limit reached. Wait 15 minutes or contact your supervisor."},status=429)
            response["Retry-After"]="900"
            return response
        if not check_password(code.strip().upper(), checkpoint.code_hash):
            _audit(request.user, item.route, "patrol_checkpoint_denied", item.pk,
                   {"checkpoint_id": checkpoint.pk, "reason": "invalid_code",
                    "timestamp": now.isoformat()})
            return Response({"detail": "Incorrect checkpoint code."}, status=403)
        visit = PatrolVisit(round=item, checkpoint=checkpoint, officer=item.officer,
                            note=note.strip(), needs_attention=attention, recorded_at=now)
        visit.full_clean()
        visit.save()
        if attention:
            from .patrol_exception_service import flag_visit
            flag_visit(visit)
        _audit(request.user, item.route, "patrol_checkpoint_recorded", visit.pk,
               {"round_id": item.pk, "checkpoint_id": checkpoint.pk, "needs_attention": attention,
                "verification": "code_knowledge_only", "timestamp": now.isoformat()})
    return Response({"ok": True, "checkpoint_id": checkpoint.pk, "recorded_at": now.isoformat(),
                     "verification": "code_knowledge_only"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def finish_round(request, round_id):
    with transaction.atomic():
        item = get_object_or_404(PatrolRound.objects.select_for_update().select_related(
            "route", "route__site", "officer"
        ), pk=round_id, officer__user=request.user)
        if not _officer_access(request.user, item):
            raise PermissionDenied("Patrol access is no longer valid.")
        if item.status != PatrolRound.Status.IN_PROGRESS:
            return Response({"detail": "Only an active patrol can be finished."}, status=409)
        if timezone.now() > item.scheduled_end + timedelta(hours=2):
            return Response({"detail": "Patrol completion window ended. Contact the supervisor."}, status=409)
        if not _valid_deployment(item.officer,item.route,timezone.localdate()):
            raise PermissionDenied("Active site deployment is required.")
        total = PatrolCheckpoint.objects.filter(route=item.route, active=True).count()
        completed = PatrolVisit.objects.filter(round=item, checkpoint__active=True).count()
        if not total or completed != total:
            return Response({"detail": f"Complete all checkpoints before finishing ({completed}/{total})."}, status=409)
        now = timezone.now()
        item.status = PatrolRound.Status.COMPLETED
        item.finished_at = now
        item.save(update_fields=["status", "finished_at", "updated_at"])
        attention_count = PatrolVisit.objects.filter(round=item, needs_attention=True).count()
        _audit(request.user, item.route, "patrol_round_completed", item.pk,
               {"officer_id": item.officer_id, "timestamp": now.isoformat(),
                "checkpoints": completed, "exceptions": attention_count})
    return Response({"ok": True, "status": item.status, "exceptions": attention_count})
