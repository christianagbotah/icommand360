"""Idempotent patrol-exception detection, usable by the periodic scanner and API."""
from datetime import timedelta
from django.db import transaction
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


def scan_overdue(now=None, lookback_days=30):
    """Detect missed/unfinished patrols and flagged visits without false claim of live GPS verification.

    Includes a bounded recent scan; historical archives require separate review.
    Returns counts of newly created alerts only; previously opened alerts stay open.
    """
    now = now or timezone.now()
    floor = now - timedelta(days=lookback_days)
    new_counts = {"missed_round": 0, "incomplete_round": 0, "checkpoint_flag": 0}
    qs = PatrolRound.objects.filter(
        scheduled_end__gte=floor, scheduled_end__lt=now
    ).select_related("route", "route__site", "officer").order_by("pk")[:10000]
    for patrol in qs.iterator(chunk_size=250):
        if (patrol.status == PatrolRound.Status.SCHEDULED
                and now > patrol.scheduled_end + timedelta(minutes=15)):
            _, created = _register(
                patrol, key=f"patrol:{patrol.pk}:missed",
                kind=PatrolException.Kind.MISSED,
                description="Assigned patrol did not start before its scheduled end (15-minute detection grace).",
                opened_at=patrol.scheduled_end + timedelta(minutes=15),
            )
            new_counts["missed_round"] += int(created)
        elif (patrol.status == PatrolRound.Status.IN_PROGRESS
              and now > patrol.scheduled_end + timedelta(hours=2)):
            _, created = _register(
                patrol, key=f"patrol:{patrol.pk}:unfinished",
                kind=PatrolException.Kind.INCOMPLETE,
                description="Patrol remained in progress beyond its scheduled end and two-hour completion window.",
                opened_at=patrol.scheduled_end + timedelta(hours=2),
            )
            new_counts["incomplete_round"] += int(created)
    visits = PatrolVisit.objects.filter(
        needs_attention=True, recorded_at__gte=floor,
        recorded_at__lte=now
    ).select_related("round", "round__route", "checkpoint").order_by("pk")[:10000]
    for visit in visits.iterator(chunk_size=250):
        _, created = _register(
            visit.round, key=f"patrol:{visit.round_id}:visit:{visit.pk}",
            kind=PatrolException.Kind.CHECKPOINT, visit=visit,
            description=f"Officer flagged checkpoint '{visit.checkpoint.name}' for attention. Note: {visit.note or 'No observation entered.'}",
            opened_at=visit.recorded_at,
        )
        new_counts["checkpoint_flag"] += int(created)
    return new_counts
