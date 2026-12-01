"""HR-only personnel case referral and independent review; no allegations or sanctions recorded."""
from datetime import timedelta
import re
import uuid
from django.db import IntegrityError,transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied,ValidationError
from . import models
from .branch_access import management_scopes,corporate_orgs
from .control_room_reporting_views import GHANA,day,positive,reply
from .recruitment_views import current_user
from .workforce_review_views import _scope

# Deliberately narrower than general workforce management.
ROLES={"hr","admin"}
CATEGORIES={"conduct","attendance","grievance","other"}
RETURNS={"scope_changed","incomplete","duplicate","withdrawn"}
NOTICE="Restricted personnel referral metadata only. Do not enter allegations, evidence, identity numbers, medical information or findings. Acknowledgment only routes an opaque referral to a separate authorized HR process. No change to employment, access, pay, roster or disciplinary status."


def employees(user):
    orgs,branches=management_scopes(user,ROLES)
    return models.Employee.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__organisation_id=F("organisation_id"),branch__status="active",status__in=("active","leave","suspended")).exclude(user_id=user.pk)


def visible(user):
    orgs,branches=management_scopes(user,ROLES)
    return models.PersonnelCaseReview.objects.filter(employee__organisation_id=F("organisation_id"),
        branch__organisation_id=F("organisation_id")).filter(Q(organisation_id__in=orgs)|
        Q(branch_id__in=branches,employee__branch_id=F("branch_id")))


def author_valid(item):
    author=current_user(item.requested_by)
    return author is not None and employees(author).filter(pk=item.employee_id,branch_id=item.branch_id).exists()


def row(item,user,hq):
    independent=hq and user.pk not in (item.requested_by_id,item.employee.user_id)
    current=item.employee.branch_id==item.branch_id and item.branch.status=="active"
    return {"id":item.pk,"employee":item.employee_id,"employee_name":item.employee.full_name,
        "branch":item.branch.name,"reference":item.reference,"category":item.category,
        "referred_on":item.referred_on.isoformat(),"state":item.state,"disposition":item.disposition,
        "requested_at":item.requested_at.isoformat(),"reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review":independent and item.state=="pending","can_acknowledge":independent and current and item.state=="pending"}


def audit(item,user,action):
    models.AuditEvent.objects.create(actor=user,organisation_id=item.organisation_id,resource="PersonnelCaseReview",
        resource_id=str(item.pk),action=action,changes={"branch_id":item.branch_id,"employee_id":item.employee_id,
            "state":item.state,"employment_changed":False,"payroll_changed":False,"access_changed":False})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def cases(request):
    user=current_user(request.user)
    if user is None:raise PermissionDenied("Active HR account required.")
    if request.method=="GET":
        qs=_scope(request,visible(user)).select_related("branch","employee")
        staff=_scope(request,employees(user))
        term=request.query_params.get("search","").strip()
        staff_term=request.query_params.get("staff_search","").strip()
        if len(term)>100 or len(staff_term)>100:raise ValidationError({"search":"Search too long."})
        if term:qs=qs.filter(reference__icontains=term)
        if staff_term:staff=staff.filter(Q(first_name__icontains=staff_term)|Q(last_name__icontains=staff_term)|Q(employee_number__icontains=staff_term))
        state=request.query_params.get("state","all")
        if state not in ("all","pending","acknowledged","returned"):raise ValidationError({"state":"Invalid referral state."})
        if state!="all":qs=qs.filter(state=state)
        page=positive(request.query_params.get("page","1"),"page",100000)
        hq=corporate_orgs(user,ROLES)
        return reply({"results":[row(x,user,x.organisation_id in hq) for x in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"staff":[{"id":e.pk,"name":e.full_name,"branch":e.branch.name}
                for e in staff.select_related("branch").order_by("first_name","last_name","pk")[:100]],"notice":NOTICE})
    d=request.data
    if not isinstance(d,dict) or type(d.get("employee")) is not int or not 0<d["employee"]<2**63:
        raise ValidationError({"employee":"Choose an eligible employee."})
    if set(d)!={"employee","reference","category","referred_on","submission_id"}:
        raise ValidationError({"detail":"Only minimal referral metadata is accepted."})
    ref=d.get("reference")
    if not isinstance(ref,str) or not re.fullmatch(r"HR-[A-Z0-9][A-Z0-9.-]{2,59}",ref.strip().upper()):
        raise ValidationError({"reference":"Use an opaque HR-prefixed reference, not personal identifiers."})
    ref=ref.strip().upper()
    category=d.get("category")
    if not isinstance(category,str) or category not in CATEGORIES:raise ValidationError({"category":"Choose a referral category."})
    referred=day(d.get("referred_on"),"referred_on")
    try:
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError()
    except (ValueError,TypeError,AttributeError):raise ValidationError({"submission_id":"Use a canonical UUID v4."})
    try:
        with transaction.atomic():
            e=employees(user).select_for_update(of=("self",)).filter(pk=d["employee"]).first()
            if e is None:return reply({"detail":"Employee not found."},404)
            user=current_user(user)
            if user is None or not employees(user).filter(pk=e.pk,branch_id=e.branch_id).exists():
                raise PermissionDenied("Current HR authority required.")
            old=models.PersonnelCaseReview.objects.filter(organisation_id=e.organisation_id,submission_id=key).first()
            if old:
                if (old.requested_by_id!=user.pk or old.employee_id!=e.pk or old.branch_id!=e.branch_id or
                        old.reference!=ref or old.category!=category or old.referred_on!=referred):
                    return reply({"detail":"Submission identity already used."},409)
                return reply(row(old,user,e.organisation_id in corporate_orgs(user,ROLES)))
            today=timezone.localdate(timezone=GHANA)
            if not today-timedelta(days=365)<=referred<=today:
                raise ValidationError({"referred_on":"Use a referral date within the past year."})
            item=models.PersonnelCaseReview.objects.create(organisation_id=e.organisation_id,branch_id=e.branch_id,
                employee=e,reference=ref,category=category,referred_on=referred,submission_id=key,requested_by=user)
            audit(item,user,"personnel_referral_recorded")
            return reply(row(item,user,e.organisation_id in corporate_orgs(user,ROLES)),201)
    except IntegrityError:
        return reply({"detail":"Reference or submission already recorded. Reconcile before retrying."},409)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review(request,case_id):
    d=request.data
    if not isinstance(d,dict) or set(d)!={"action","disposition"} or d.get("action") not in ("acknowledge","return"):
        raise ValidationError({"action":"Choose acknowledge or return with an administrative disposition."})
    action=d["action"];disposition=d["disposition"]
    if not isinstance(disposition,str) or (action=="acknowledge" and disposition!="independent_process_required") or (action=="return" and disposition not in RETURNS):
        raise ValidationError({"disposition":"Invalid administrative disposition."})
    user=current_user(request.user)
    if user is None:raise PermissionDenied("Active HR account required.")
    found=visible(user).filter(pk=case_id).values("employee_id","organisation_id").first()
    if found is None:return reply({"detail":"Referral not found."},404)
    if found["organisation_id"] not in corporate_orgs(user,ROLES):raise PermissionDenied("Independent HQ HR review required.")
    with transaction.atomic():
        e=models.Employee.objects.select_for_update(of=("self",)).filter(pk=found["employee_id"],organisation_id=found["organisation_id"]).first()
        user=current_user(user)
        if user is None or e is None or e.organisation_id not in corporate_orgs(user,ROLES):
            raise PermissionDenied("Current HQ HR authority required.")
        item=visible(user).select_for_update(of=("self",)).select_related("branch","employee","requested_by").filter(pk=case_id,employee=e).first()
        if item is None:return reply({"detail":"Referral not found."},404)
        if user.pk in (item.requested_by_id,e.user_id):raise PermissionDenied("An independent reviewer is required.")
        target="acknowledged" if action=="acknowledge" else "returned"
        if item.state==target and item.reviewed_by_id==user.pk and item.disposition==disposition:
            return reply(row(item,user,True))
        if item.state!="pending":return reply({"detail":"Referral already reviewed."},409)
        if action=="acknowledge" and (not author_valid(item) or e.branch_id!=item.branch_id or item.branch.status!="active"):
            return reply({"detail":"Referral authority or employee scope changed; return for reconciliation."},409)
        item.state=target;item.disposition=disposition;item.reviewed_by=user;item.reviewed_at=timezone.now()
        item.save(update_fields=["state","disposition","reviewed_by","reviewed_at"])
        audit(item,user,"personnel_referral_"+target)
        return reply(row(item,user,True))
