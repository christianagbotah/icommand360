"""Internal exit readiness review: no employment, access or payroll mutation."""
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from . import models
from .branch_access import corporate_orgs
from .control_room_reporting_views import GHANA,positive,reply
from .workforce_review_views import _employees,_scope,_author_still_authorized,ROLES
from .transfer_views import clearance_problems

RESOURCE="StaffExitReadiness"
REQUEST="exit_readiness_requested"
APPROVED="exit_readiness_reviewed"
REJECTED="exit_readiness_rejected"
NOTICE="Internal operational readiness only. Independent employment, final pay, statutory, and account revocation approval remain required. No termination or access change is performed."


def snapshot(employee):
    problems=list(clearance_problems(employee))
    if models.PatrolRound.objects.filter(officer=employee,status__in=("scheduled","in_progress")).exists():
        problems.append("Resolve outstanding scheduled or active patrol rounds")
    if models.StaffTransfer.objects.filter(employee=employee,status="pending").exists():
        problems.append("Resolve pending staff transfers")
    if models.AttendanceCorrection.objects.filter(assignment__employee=employee,status="pending").exists():
        problems.append("Resolve pending attendance corrections")
    if models.Payslip.objects.filter(employee=employee).exclude(payroll_run__status="paid").exists():
        problems.append("Reconcile recorded unsettled payroll with finance")
    if employee.user_id and models.AccessGrant.objects.filter(user_id=employee.user_id,organisation_id=employee.organisation_id).exists():
        problems.append("Independently reconcile company access grants")
    if employee.branch.status!="active":
        problems.append("Independent review of inactive operating branch required")
    if employee.status not in ("active","leave","suspended"):
        problems.append("Employee is not in an eligible employment state")
    return {"employee_id":employee.pk,"branch_id":employee.branch_id,"user_id":employee.user_id,
        "employment_status":employee.status,"employee_revision":employee.updated_at.isoformat(),
        "day":timezone.localdate(timezone=GHANA).isoformat(),"problems":problems}


def prefix(e):
    return f"{e.branch_id}:{e.pk}:"


def history(e):
    rows=list(models.AuditEvent.objects.filter(organisation_id=e.organisation_id,
        resource=RESOURCE,resource_id__startswith=prefix(e)).order_by("occurred_at","pk")[:101])
    if len(rows)>100:raise ValueError("Exit review history requires reconciliation.")
    requests={};decisions={}
    for event in rows:
        c=event.changes
        try:
            token=uuid.UUID(event.resource_id.split(":")[-1])
            if token.version!=4 or event.resource_id!=prefix(e)+str(token):raise ValueError()
        except (ValueError,AttributeError,TypeError):
            raise ValueError("Malformed exit review identity.")
        if (not event.actor_id or not isinstance(c,dict) or c.get("employee_id")!=e.pk or
                c.get("branch_id")!=e.branch_id or not isinstance(c.get("note"),str) or
                not 10<=len(c["note"].strip())<=700 or c.get("employment_changed") is not False or
                c.get("payroll_changed") is not False or c.get("access_changed") is not False):
            raise ValueError("Malformed exit review history.")
        if event.action==REQUEST:
            snap=c.get("snapshot")
            if (event.resource_id in requests or not isinstance(snap,dict) or snap.get("employee_id")!=e.pk or
                    snap.get("branch_id")!=e.branch_id or snap.get("problems")!=[]):
                raise ValueError("Malformed readiness request.")
            requests[event.resource_id]=event
        elif event.action in (APPROVED,REJECTED):
            origin=requests.get(event.resource_id)
            if (not origin or event.resource_id in decisions or event.actor_id==origin.actor_id or
                    c.get("request_id")!=origin.pk or c.get("snapshot")!=origin.changes["snapshot"]):
                raise ValueError("Conflicting exit review decisions.")
            decisions[event.resource_id]=event
        else:raise ValueError("Unknown exit review event.")
    pending=[r for key,r in requests.items() if key not in decisions]
    if len(pending)>1:raise ValueError("Conflicting pending exit reviews.")
    return requests,decisions,pending


def record(e,user,key,action,note,snap,request_id=None):
    return models.AuditEvent.objects.create(organisation_id=e.organisation_id,actor=user,resource=RESOURCE,
        resource_id=key,action=action,changes={"employee_id":e.pk,"branch_id":e.branch_id,
        "note":note,"snapshot":snap,"request_id":request_id,
        "employment_changed":False,"payroll_changed":False,"access_changed":False})


def detail(e,user):
    snap=snapshot(e)
    output={"employee":e.pk,"name":e.full_name,"branch":e.branch.name,"snapshot":snap,
        "notice":NOTICE,"can_request":False,"can_review":False,"can_approve":False,"pending_id":None,
        "external_approval_required":True,"state":"blocked" if snap["problems"] else "ready_for_review","history":[]}
    try:requests,decisions,pending=history(e)
    except ValueError:
        output["state"]="reconcile"
        return output
    independent=user.pk!=e.user_id
    for key,origin in list(requests.items())[::-1]:
        decision=decisions.get(key)
        output["history"].append({"id":origin.pk,"requested_at":origin.occurred_at.isoformat(),
            "note":origin.changes["note"],"state":decision.action if decision else "pending",
            "review_note":decision.changes["note"] if decision else "",
            "reviewed_at":decision.occurred_at.isoformat() if decision else None})
    if pending:
        origin=pending[0]
        current=origin.changes["snapshot"]==snap and not snap["problems"]
        output.update(state="pending" if current else "stale",pending_id=origin.pk,
            can_review=independent and user.pk!=origin.actor_id and e.organisation_id in corporate_orgs(user,ROLES),
            can_approve=current and independent and user.pk!=origin.actor_id and e.organisation_id in corporate_orgs(user,ROLES))
    else:
        latest=next(reversed(requests.values()),None) if requests else None
        approved=latest and decisions[latest.resource_id].action==APPROVED and latest.changes["snapshot"]==snap
        if approved and not snap["problems"]:output["state"]="reviewed_today"
        output["can_request"]=independent and not snap["problems"] and not approved and len(requests)<49
    return output


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def staff_options(request):
    qs=_scope(request,_employees(request.user))
    term=request.query_params.get("search","").strip()
    if len(term)>100:raise ValidationError({"search":"Search is too long."})
    if term:qs=qs.filter(Q(first_name__icontains=term)|Q(last_name__icontains=term)|Q(employee_number__icontains=term))
    page=positive(request.query_params.get("page","1"),"page",100000)
    return reply({"results":[{"id":e.pk,"name":e.full_name,"number":e.employee_number,"branch":e.branch.name}
        for e in qs.select_related("branch").order_by("first_name","last_name","pk")[(page-1)*25:page*25]],
        "total":qs.count(),"page":page})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def exit_readiness(request,employee_id):
    if request.method=="GET":
        e=_scope(request,_employees(request.user)).select_related("branch").filter(pk=employee_id).first()
        return reply(detail(e,request.user)) if e else reply({"detail":"Employee not found."},404)
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("request","approve","reject"):
        raise ValidationError({"action":"Choose request, approve or reject."})
    action=d["action"];note=d.get("note")
    if not isinstance(note,str) or not 10<=len(note.strip())<=700:
        raise ValidationError({"note":"Provide 10–700 characters of operational rationale, without sensitive employment details."})
    note=note.strip()
    with transaction.atomic():
        e=_employees(request.user).select_for_update(of=("self",)).select_related("branch").filter(pk=employee_id).first()
        if e is None:return reply({"detail":"Employee not found."},404)
        if e.user_id==request.user.pk:return reply({"detail":"Independent HR action required."},403)
        try:requests,decisions,pending=history(e)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        if action=="request":
            try:
                key=uuid.UUID(str(d.get("submission_id")))
                if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError()
            except (ValueError,TypeError,AttributeError):
                raise ValidationError({"submission_id":"Use a canonical UUID v4."})
            identifier=prefix(e)+str(key)
            previous=requests.get(identifier)
            if previous:
                if previous.actor_id!=request.user.pk or previous.changes["note"]!=note:
                    return reply({"detail":"Submission identifier already used."},409)
                return reply(detail(e,request.user))
            snap=snapshot(e)
            if pending or snap["problems"] or len(requests)>=49 or not detail(e,request.user)["can_request"]:
                return reply({"detail":"Reconcile blockers or the previous review before requesting a new assessment."},409)
            record(e,request.user,identifier,REQUEST,note,snap)
            return reply(detail(e,request.user),201)
        if e.organisation_id not in corporate_orgs(request.user,ROLES):
            return reply({"detail":"Independent head-office HR review required."},403)
        if type(d.get("request_id")) is not int or not 0<d["request_id"]<2**63:
            raise ValidationError({"request_id":"Select a valid readiness request."})
        origin=next((r for r in requests.values() if r.pk==d["request_id"]),None)
        if origin is None:return reply({"detail":"Readiness request not found."},404)
        if origin.actor_id==request.user.pk:return reply({"detail":"A different reviewer is required."},403)
        target=APPROVED if action=="approve" else REJECTED
        previous=decisions.get(origin.resource_id)
        if previous:
            if previous.actor_id==request.user.pk and previous.action==target and previous.changes["note"]==note:
                return reply(detail(e,request.user))
            return reply({"detail":"Already decided."},409)
        if action=="approve":
            if not _author_still_authorized(origin.actor_id,e.pk) or snapshot(e)!=origin.changes["snapshot"]:
                return reply({"detail":"Employee, authority or readiness changed. Reject and submit a fresh review."},409)
        record(e,request.user,origin.resource_id,target,note,origin.changes["snapshot"],origin.pk)
        return reply(detail(e,request.user))
