"""Idempotent patrol-exception detection, usable by the periodic scanner and API."""
from datetime import timedelta
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone
from .models import AuditEvent, PatrolRound, PatrolVisit, PatrolException


def _register(round_obj, *, key, kind, description, opened_at, visit=None):
    # The unique source key prevents repeated scans from raising duplicate alarms.
    with transaction.atomic():
        exception, created = PatrolException.objects.get_or_create(
            source_key=key,
            defaults={
                "round": round_obj, "visit": visit, "kind": kind,
                "description": description[:700], "opened_at": opened_at,
            }
        )
        if created:
            AuditEvent.objects.create(
                organisation_id=round_obj.route.organisation_id,
                actor=None, resource="PatrolException", resource_id=str(exception.pk),
                action="patrol_exception_opened",
                changes={
                    "kind": kind, "round_id": round_obj.pk,
                    "branch_id": round_obj.route.branch_id,
                    "site_id": round_obj.route.site_id,
                    "visit_id": visit.pk if visit else None,
                    "source_key": key,
                    "detected_at": timezone.now().isoformat(),
                },
            )
        return exception, created


def flag_visit(visit):
    if not visit.needs_attention:
        return None
    patrol = visit.round
    point = visit.checkpoint
    return _register(
        patrol, key=f"patrol:{patrol.pk}:visit:{visit.pk}", visit=visit,
        kind=PatrolException.Kind.CHECKPOINT,
        description=f"Officer flagged checkpoint '{point.name}' for attention. Note: {visit.note or 'No observation entered.'}",
        opened_at=visit.recorded_at,
    )[0]


def scan_overdue(now=None, lookback_days=30, batch_limit=1000):
    """Bounded scans skip existing exception sources to prevent old-row starvation.

    Re-read the patrol under its row lock before creating a missed/unfinished
    alert; never reopen a resolved source or modify the patrol itself.
    """
    if type(batch_limit) is not int or not 1<=batch_limit<=10000:
        raise ValueError("Invalid batch limit.")
    now=now or timezone.now()
    floor=now-timedelta(days=lookback_days)
    new_counts={"missed_round":0,"incomplete_round":0,"checkpoint_flag":0}
    scope=dict(route__branch__organisation_id=F("route__organisation_id"),
               route__site__organisation_id=F("route__organisation_id"),
               route__site__branch_id=F("route__branch_id"))
    missed=PatrolException.objects.filter(round_id=OuterRef("pk"),kind=PatrolException.Kind.MISSED)
    incomplete=PatrolException.objects.filter(round_id=OuterRef("pk"),kind=PatrolException.Kind.INCOMPLETE)
    candidates=PatrolRound.objects.filter(scheduled_end__gte=floor,**scope).annotate(
        already_missed=Exists(missed),already_incomplete=Exists(incomplete)).filter(
        Q(status=PatrolRound.Status.SCHEDULED,scheduled_end__lt=now-timedelta(minutes=15),already_missed=False)
        |Q(status=PatrolRound.Status.IN_PROGRESS,scheduled_end__lt=now-timedelta(hours=2),already_incomplete=False))
    ids=list(candidates.order_by("scheduled_end","pk").values_list("pk",flat=True)[:batch_limit])
    for pk in ids:
        with transaction.atomic():
            patrol=PatrolRound.objects.select_for_update(of=("self",)).filter(pk=pk,**scope).select_related("route","route__site","officer").first()
            if patrol is None or patrol.scheduled_end<floor:continue
            if patrol.status==PatrolRound.Status.SCHEDULED and now>patrol.scheduled_end+timedelta(minutes=15):
                _,created=_register(patrol,key=f"patrol:{patrol.pk}:missed",kind=PatrolException.Kind.MISSED,
                    description="Assigned patrol did not start before its scheduled end (15-minute detection grace).",
                    opened_at=patrol.scheduled_end+timedelta(minutes=15))
                new_counts["missed_round"]+=int(created)
            elif patrol.status==PatrolRound.Status.IN_PROGRESS and now>patrol.scheduled_end+timedelta(hours=2):
                _,created=_register(patrol,key=f"patrol:{patrol.pk}:unfinished",kind=PatrolException.Kind.INCOMPLETE,
                    description="Patrol remained in progress beyond its scheduled end and two-hour completion window.",
                    opened_at=patrol.scheduled_end+timedelta(hours=2))
                new_counts["incomplete_round"]+=int(created)
    registered=PatrolException.objects.filter(visit_id=OuterRef("pk"),kind=PatrolException.Kind.CHECKPOINT)
    visits=PatrolVisit.objects.filter(needs_attention=True,recorded_at__gte=floor,recorded_at__lte=now,
        checkpoint__route_id=F("round__route_id"),officer_id=F("round__officer_id"),
        round__route__site__branch_id=F("round__route__branch_id"),
        round__route__site__organisation_id=F("round__route__organisation_id"),
        round__route__branch__organisation_id=F("round__route__organisation_id")
    ).annotate(already_flagged=Exists(registered)).filter(already_flagged=False).select_related(
        "round","round__route","checkpoint").order_by("recorded_at","pk")[:batch_limit]
    for visit in visits:
        _,created=_register(visit.round,key=f"patrol:{visit.round_id}:visit:{visit.pk}",
            kind=PatrolException.Kind.CHECKPOINT,visit=visit,
            description=f"Officer flagged checkpoint '{visit.checkpoint.name}' for attention. Note: {visit.note or 'No observation entered.'}",
            opened_at=visit.recorded_at)
        new_counts["checkpoint_flag"]+=int(created)
    return new_counts
