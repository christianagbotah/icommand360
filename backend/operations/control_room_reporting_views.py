"""Append-only operator log and internal response performance, Ghana calendar dates."""
from datetime import date, datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo
import uuid
from django.db import transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from .branch_access import management_scopes
from .models import AuditEvent,Branch,ControlRoomCase,ControlRoomEvent

ROLES={"admin","executive","operations","supervisor"}
GHANA=ZoneInfo("Africa/Accra")
KINDS={"handover","observation","equipment","coordination","correction"}


def reply(data,status=200):
    r=Response(data,status=status);r["Cache-Control"]="private, no-store";return r


def scope(user,org,branch=None):
    orgs,branches=management_scopes(user,ROLES)
    qs=Branch.objects.filter(organisation_id=org).filter(Q(organisation_id__in=orgs)|Q(pk__in=branches))
    if branch is not None:qs=qs.filter(pk=branch)
    return qs


def positive(raw,key,limit=2**63-1):
    if not isinstance(raw,str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not 1<=int(raw)<=limit:
        raise ValidationError({key:"Invalid positive integer."})
    return int(raw)


def day(raw,key):
    try:
        parsed=date.fromisoformat(raw)
        if parsed.isoformat()!=raw:raise ValueError()
        return parsed
    except (ValueError,TypeError):
        raise ValidationError({key:"Use YYYY-MM-DD."})


def bounds(start,end):
    return datetime.combine(start,time.min,GHANA),datetime.combine(end+timedelta(days=1),time.min,GHANA)


def cases_for(org,ids):
    return ControlRoomCase.objects.filter(incident__organisation_id=org,incident__branch_id__in=ids,
        incident__site__organisation_id=F("incident__organisation_id"),
        incident__site__branch_id=F("incident__branch_id"))


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def operator_log(request):
    if request.method=="POST":
        d=request.data
        if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
        org,branch,kind,note=d.get("organisation"),d.get("branch"),d.get("kind"),d.get("note")
        if type(org) is not int or type(branch) is not int or not 0<org<2**63 or not 0<branch<2**63 or not isinstance(kind,str) or kind not in KINDS or not isinstance(note,str) or not 10<=len(note.strip())<=1000:
            raise ValidationError({"detail":"Choose company, branch and log category; enter 10–1000 characters."})
        try:
            event_id=str(uuid.UUID(str(d.get("event_id"))))
            if str(d.get("event_id"))!=event_id or uuid.UUID(event_id).version!=4:raise ValueError()
        except (ValueError,TypeError,AttributeError):
            raise ValidationError({"event_id":"Use a canonical UUID v4."})
        with transaction.atomic():
            b=scope(request.user,org,branch).filter(status="active").select_for_update().first()
            if b is None:return reply({"detail":"Branch not found."},404)
            existing=AuditEvent.objects.filter(organisation_id=org,resource="ControlRoomDailyLog",
                resource_id=event_id,changes__branch_id=branch).first()
            if existing:
                if existing.actor_id!=request.user.pk or existing.changes.get("kind")!=kind or existing.changes.get("note")!=note.strip():
                    return reply({"detail":"Log identifier already used."},409)
                return reply({"id":existing.pk,"replayed":True})
            entry=AuditEvent.objects.create(organisation_id=org,actor=request.user,resource="ControlRoomDailyLog",
                resource_id=event_id,action="control_room_daily_log",changes={"branch_id":branch,"kind":kind,"note":note.strip(),"internal_only":True})
            return reply({"id":entry.pk,"replayed":False},201)
    org=positive(request.query_params.get("organisation"),"organisation")
    raw=request.query_params.get("branch");branch=positive(raw,"branch") if raw is not None else None
    today=timezone.localdate(timezone=GHANA)
    selected=day(request.query_params.get("date",today.isoformat()),"date")
    if selected>today or selected<today-timedelta(days=366):raise ValidationError({"date":"Choose a day in the past year."})
    start,end=bounds(selected,selected)
    branches=list(scope(request.user,org,branch).values("id","name","status"))
    if not branches:return reply({"detail":"No authorized branch scope."},403)
    ids=[b["id"] for b in branches];names={b["id"]:b["name"] for b in branches}
    source=request.query_params.get("source","log")
    page=positive(request.query_params.get("page","1"),"page",100000)
    if source=="log":
        qs=AuditEvent.objects.filter(organisation_id=org,resource="ControlRoomDailyLog",action="control_room_daily_log",
            changes__branch_id__in=ids,occurred_at__gte=start,occurred_at__lt=end).select_related("actor").order_by("-occurred_at","-pk")
        total=qs.count()
        rows=[{"id":x.pk,"kind":x.changes.get("kind"),"note":x.changes.get("note"),
            "branch":names.get(x.changes.get("branch_id")),"actor":x.actor.get_username() if x.actor_id else "Former account",
            "recorded_at":x.occurred_at.isoformat(),"case":None} for x in qs[(page-1)*25:page*25]]
    elif source=="case":
        qs=ControlRoomEvent.objects.filter(case_id__in=cases_for(org,ids).values("pk"),
            recorded_at__gte=start,recorded_at__lt=end).select_related("actor","case__incident__branch").order_by("-recorded_at","-pk")
        total=qs.count()
        rows=[{"id":x.pk,"kind":x.action,"note":x.note,"branch":x.case.incident.branch.name,
            "actor":x.actor.get_username(),"recorded_at":x.recorded_at.isoformat(),"case":x.case_id} for x in qs[(page-1)*25:page*25]]
    else:raise ValidationError({"source":"Choose log or case."})
    return reply({"results":rows,"total":total,"page":page,"branches":branches,"date":selected.isoformat(),
        "notice":"Append-only internal chronology. Corrections are additional entries, not edits. No physical arrival certification."})


def metric(rows,field,due_field):
    values=[];invalid=missing=on_time=late=unmeasured=0
    as_of=timezone.now()
    for x in rows:
        stamp=x[field];opened=x["opened_at"];due=x[due_field]
        if stamp is None:
            missing+=1
            if due is None:unmeasured+=1
            elif as_of>due:late+=1
            continue
        if stamp<opened:
            invalid+=1;continue
        values.append((stamp-opened).total_seconds()/60)
        if due is None:unmeasured+=1
        elif stamp<=due:on_time+=1
        else:late+=1
    return {"median_minutes":round(median(values),2) if values else None,"recorded":len(values),"missing":missing,
            "invalid_timestamp":invalid,"on_time":on_time,"late_or_overdue":late,"no_target":unmeasured}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def response_report(request):
    org=positive(request.query_params.get("organisation"),"organisation")
    raw=request.query_params.get("branch");branch=positive(raw,"branch") if raw is not None else None
    today=timezone.localdate(timezone=GHANA)
    start=day(request.query_params.get("start",(today-timedelta(days=29)).isoformat()),"start")
    end=day(request.query_params.get("end",today.isoformat()),"end")
    if end<start or (end-start).days>90 or end>today or start<today-timedelta(days=366):
        raise ValidationError({"detail":"Select a date range of up to 91 days within the past year."})
    ids=list(scope(request.user,org,branch).values_list("pk",flat=True))
    if not ids:return reply({"detail":"No authorized branch scope."},403)
    lower,upper=bounds(start,end)
    qs=cases_for(org,ids).filter(opened_at__gte=lower,opened_at__lt=upper)
    rows=list(qs.order_by("pk").values("opened_at","acknowledged_at","responding_at","ack_due_at","response_due_at","state","incident__severity")[:10001])
    if len(rows)>10000:return reply({"detail":"More than 10,000 cases; narrow the period or select a branch."},400)
    def summary(items):
        return {"cases":len(items),"closed":sum(x["state"]=="closed" for x in items),
            "acknowledgment":metric(items,"acknowledged_at","ack_due_at"),"response_started":metric(items,"responding_at","response_due_at")}
    return reply({"start":start.isoformat(),"end":end.isoformat(),"summary":summary(rows),
        "severity":[{"severity":severity,**summary([x for x in rows if x["incident__severity"]==severity])}
            for severity in ("critical","high","medium","low")],
        "notice":"Measured from internal case opening to recorded acknowledgment/response start. Not physical arrival, dispatch, contractual SLA certification or proof of absence."})
