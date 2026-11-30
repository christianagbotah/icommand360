"""Signed, account-bound delayed reporting; never apply backdated attendance or patrol verification."""
from datetime import timedelta
import uuid
from django.core import signing
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .duty_access import can_attest
from .models import AuditEvent, OfflineDutyReceipt as Receipt, PatrolRound, ShiftAssignment
from .patrol_views import _officer_access, _valid_deployment

SALT = "icommand360.offline-duty.v1"
CAPTURE_WINDOW = timedelta(hours=4)
SYNC_WINDOW = timedelta(hours=24)
ROLES = {"admin","executive","operations","supervisor","hr"}
ACTIONS = {"duty": {"check-in","check-out"}, "patrol": {"start","finish"}}


def reply(data, status=200):
    response = Response(data,status=status)
    response["Cache-Control"] = "private, no-store"
    return response


def _json(request):
    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Submit a JSON object."})
    return request.data


def _time(value):
    if not isinstance(value,str) or len(value)>40:
        raise ValidationError({"claimed_at":"Use a timezone-aware ISO timestamp."})
    try:
        parsed = parse_datetime(value)
    except (ValueError,TypeError):
        parsed = None
    if parsed is None or timezone.is_naive(parsed):
        raise ValidationError({"claimed_at":"Use a timezone-aware ISO timestamp."})
    return parsed


def _iso(value):
    return value.isoformat() if value else None


def _target(user, kind, pk, lock=False):
    if not user.is_active:
        return None
    if kind=="duty":
        qs=ShiftAssignment.objects.filter(pk=pk,employee__user=user)
        if lock:
            qs=qs.select_for_update()
        row=qs.first()
        if row is None or not can_attest(user,row):
            return None
        s=row.shift
        return {"organisation":s.organisation_id,"branch":s.branch_id,"site":s.site_id,
                "officer":row.employee_id,"start":_iso(s.starts_at),"end":_iso(s.ends_at),
                "state":row.attendance,"check_in":_iso(row.check_in),"check_out":_iso(row.check_out)}
    qs=PatrolRound.objects.filter(pk=pk,officer__user=user)
    if lock:
        qs=qs.select_for_update()
    row=qs.first()
    if row is None or not _officer_access(user,row):
        return None
    if not _valid_deployment(row.officer,row.route,timezone.localdate()):
        return None
    route=row.route
    return {"organisation":route.organisation_id,"branch":route.branch_id,"site":route.site_id,
            "officer":row.officer_id,"start":_iso(row.scheduled_start),"end":_iso(row.scheduled_end),
            "state":row.status,"started_at":_iso(row.started_at),"finished_at":_iso(row.finished_at)}


def _scope(snapshot):
    return tuple(snapshot[k] for k in ("organisation","branch","site","officer"))


def _row(row):
    return {"id":row.pk,"event_id":str(row.event_id),"kind":row.kind,"target_id":row.target_id,
            "action":row.action,"claimed_at":_iso(row.claimed_at),"received_at":_iso(row.received_at),
            "conflict":row.conflict,"state":row.state,"reviewed_at":_iso(row.reviewed_at),
            "review_note":row.review_note,"verification":"delayed_self_report_only"}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def recovery_account(request):
    if not request.user.is_active:
        return reply({"detail":"Active account required."},403)
    # Stable opaque account binding, never a credential or authorization token.
    from django.utils.crypto import salted_hmac
    return reply({"account":salted_hmac("icommand360.offline.recovery.account",str(request.user.pk),algorithm="sha256").hexdigest()})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def prepare(request):
    data=_json(request)
    kind,action,pk=data.get("kind"),data.get("action"),data.get("target_id")
    if not isinstance(kind,str) or kind not in ACTIONS or not isinstance(action,str) or action not in ACTIONS[kind] or type(pk) is not int or not 0<pk<2**63:
        raise ValidationError({"detail":"Choose a supported duty or patrol action."})
    snapshot=_target(request.user,kind,pk)
    if snapshot is None:
        return reply({"detail":"Authorized duty or patrol not found."},404)
    now=timezone.now()
    start,end=_time(snapshot["start"]),_time(snapshot["end"])
    if now<start-timedelta(hours=1) or now>end+timedelta(hours=12):
        return reply({"detail":"Outside the supported duty reporting window."},409)
    if (kind=="duty" and (snapshot["check_in"] if action=="check-in" else snapshot["check_out"])) or (
        kind=="patrol" and (snapshot["started_at"] if action=="start" else snapshot["finished_at"])):
        return reply({"detail":"This action is already recorded online."},409)
    event=str(uuid.uuid4())
    payload={"event":event,"user":request.user.pk,"kind":kind,"action":action,"target":pk,
             "issued":_iso(now),"capture_until":_iso(now+CAPTURE_WINDOW),"snapshot":snapshot}
    ticket=signing.dumps(payload,salt=SALT,compress=True)
    return reply({"event_id":event,"ticket":ticket,"capture_until":payload["capture_until"],
                  "sync_until":_iso(now+SYNC_WINDOW),"notice":"Delayed report only; does not check in, check out, start or finish a patrol."},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def synchronize(request):
    data=_json(request)
    ticket=data.get("ticket")
    if not isinstance(ticket,str) or len(ticket)>8192:
        raise ValidationError({"ticket":"Provide a valid signed ticket."})
    try:
        payload=signing.loads(ticket,salt=SALT,max_age=int(SYNC_WINDOW.total_seconds()))
    except signing.BadSignature:
        return reply({"detail":"Invalid or expired reporting ticket."},400)
    if not request.user.is_active or payload["user"]!=request.user.pk:
        return reply({"detail":"Reporting ticket not found."},404)
    claimed=_time(data.get("claimed_at"))
    now=timezone.now()
    if not _time(payload["issued"])<=claimed<=min(_time(payload["capture_until"]),now+timedelta(seconds=60)):
        raise ValidationError({"claimed_at":"Claimed time is outside the signed capture window."})
    snapshot=payload["snapshot"]
    start,end=_time(snapshot["start"]),_time(snapshot["end"])
    earliest=start-timedelta(minutes=30 if payload["kind"]=="patrol" else 60)
    latest=end+(timedelta(hours=12) if payload["kind"]=="duty" and payload["action"]=="check-out" else timedelta(hours=2) if payload["kind"]=="patrol" and payload["action"]=="finish" else timedelta())
    if not earliest<=claimed<=latest:
        raise ValidationError({"claimed_at":"Claimed time is outside the duty reporting window."})
    with transaction.atomic():
        current=_target(request.user,payload["kind"],payload["target"],lock=True)
        if current is None or _scope(snapshot)!=_scope(current):
            return reply({"detail":"Current duty authorization or scope changed."},409)
        existing=Receipt.objects.filter(event_id=payload["event"],actor=request.user).first()
        if existing is not None:
            if existing.claimed_at!=claimed:
                return reply({"detail":"Event identifier already used for different content."},409)
            return reply({"receipt":_row(existing),"replayed":True})
        conflict=current!=snapshot or (
            payload["kind"]=="duty" and (
                current["state"]=="absent" or
                (payload["action"]=="check-in" and current["check_in"] is not None) or
                (payload["action"]=="check-out" and (current["check_in"] is None or current["check_out"] is not None)))) or (
            payload["kind"]=="patrol" and (
                (payload["action"]=="start" and current["state"]!="scheduled") or
                (payload["action"]=="finish" and current["state"]!="in_progress")))
        try:
            with transaction.atomic():
                row=Receipt.objects.create(event_id=payload["event"],actor=request.user,
                    organisation_id=current["organisation"],branch_id=current["branch"],site_id=current["site"],
                    officer_id=current["officer"],kind=payload["kind"],action=payload["action"],
                    target_id=payload["target"],claimed_at=claimed,initial_snapshot=snapshot,
                    received_snapshot=current,conflict=conflict)
        except IntegrityError:
            return reply({"detail":"Event already recorded; retry unchanged to recover the receipt."},409)
        AuditEvent.objects.create(actor=request.user,organisation_id=row.organisation_id,
            resource="OfflineDutyReceipt",resource_id=str(row.pk),action="offline_duty_report_received",
            changes={"event_id":str(row.event_id),"kind":row.kind,"target_id":row.target_id,
                     "branch_id":row.branch_id,"conflict":conflict,"claimed_at":_iso(claimed),
                     "physical_presence_verified":False,"online_record_changed":False})
        return reply({"receipt":_row(row),"replayed":False},201)


def _manager_rows(user):
    orgs,branches=management_scopes(user,ROLES)
    return Receipt.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        site__organisation_id=F("organisation_id")).filter(
        Q(branch__isnull=True,site__branch__isnull=True)|
        Q(branch__organisation_id=F("organisation_id"),site__branch_id=F("branch_id")))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def review_queue(request):
    qs=_manager_rows(request.user)
    for field in ("organisation","branch"):
        value=request.query_params.get(field)
        if value is not None:
            if not value.isascii() or not value.isdecimal() or len(value)>18 or int(value)<1:
                raise ValidationError({field:"Invalid scope."})
            qs=qs.filter(**{field+"_id":int(value)})
    state=request.query_params.get("state","pending")
    if state not in ("pending","acknowledged","rejected","all"):
        raise ValidationError({"state":"Invalid state."})
    if state!="all":
        qs=qs.filter(state=state)
    page=request.query_params.get("page","1")
    if not page.isascii() or not page.isdecimal() or len(page)>6 or int(page)<1:
        raise ValidationError({"page":"Invalid page."})
    page=int(page)
    rows=qs.select_related("officer","site","actor")[(page-1)*25:page*25]
    return reply({"results":[{**_row(r),"officer":r.officer.full_name,"site":r.site.name,
        "can_review":r.state=="pending" and request.user.pk not in (r.actor_id,r.officer.user_id)}
        for r in rows],"total":qs.count(),"page":page,"page_size":25})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review(request,receipt_id):
    data=_json(request)
    action,note=data.get("action"),data.get("note")
    if action not in ("acknowledge","reject") or not isinstance(note,str) or not 10<=len(note.strip())<=700:
        raise ValidationError({"detail":"Choose acknowledge/reject and provide a 10–700 character rationale."})
    with transaction.atomic():
        row=_manager_rows(request.user).select_for_update(of=("self",)).filter(pk=receipt_id).first()
        if row is None:
            return reply({"detail":"Receipt not found."},404)
        if request.user.pk in (row.actor_id,row.officer.user_id):
            return reply({"detail":"Independent manager required."},403)
        if row.state!="pending":
            return reply({"detail":"Receipt already reviewed."},409)
        row.state="acknowledged" if action=="acknowledge" else "rejected"
        row.reviewed_by=request.user
        row.reviewed_at=timezone.now()
        row.review_note=note.strip()
        row.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        AuditEvent.objects.create(actor=request.user,organisation_id=row.organisation_id,
            resource="OfflineDutyReceipt",resource_id=str(row.pk),action="offline_duty_report_"+row.state,
            changes={"event_id":str(row.event_id),"branch_id":row.branch_id,"note":row.review_note,
                     "physical_presence_verified":False,"online_record_changed":False})
        return reply(_row(row))
