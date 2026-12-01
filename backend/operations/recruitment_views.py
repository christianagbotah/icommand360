"""Tenant-scoped candidate review and explicit, controlled employee onboarding."""
from datetime import timedelta
import re
import uuid
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError,transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied,ValidationError
from . import models,tenant_provisioning as admission
from .branch_access import management_scopes,corporate_orgs
from .control_room_reporting_views import GHANA,day,positive,reply
from .workforce_review_views import ROLES,_scope

REF=re.compile(r"[A-Z0-9][A-Z0-9._-]{3,63}")
NUMBER=re.compile(r"[A-Z0-9][A-Z0-9._-]{0,39}")
NOTICE="Internal recruitment only. Do not record identity document numbers, private medical details or confidential documents. Conversion creates an employee profile only; no user account, duty, payroll or legal employment certification."


def current_user(user):
    return get_user_model().objects.filter(pk=user.pk,is_active=True).first()


def permitted(user,branch):
    orgs,branches=management_scopes(user,ROLES)
    return branch.status=="active" and (branch.organisation_id in orgs or branch.pk in branches)


def scoped(user):
    orgs,branches=management_scopes(user,ROLES)
    return models.RecruitmentCase.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__organisation_id=F("organisation_id")).filter(Q(employee__isnull=True)|Q(employee__organisation_id=F("organisation_id")))


def named(d,key,low,high):
    value=d.get(key)
    if not isinstance(value,str) or not low<=len(value.strip())<=high or any(ord(c)<32 or ord(c)==127 for c in value.strip()):
        raise ValidationError({key:"Enter valid text without control characters."})
    return value.strip()


def opaque(d,key,pattern):
    value=d.get(key)
    if not isinstance(value,str) or not pattern.fullmatch(value.strip().upper()):
        raise ValidationError({key:"Use an opaque letter/number reference (not a personal identity number)."})
    return value.strip().upper()


def author_valid(item):
    user=current_user(item.requested_by)
    return user is not None and permitted(user,item.branch)


def row(item,user,hq):
    independent=hq and user.pk!=item.requested_by_id and item.branch.status=="active"
    today=timezone.localdate(timezone=GHANA)
    return {"id":item.pk,"branch":item.branch_id,"branch_name":item.branch.name,"reference":item.reference,
        "employee_number":item.employee_number,"first_name":item.first_name,"last_name":item.last_name,
        "role":item.role,"starts_on":item.starts_on.isoformat(),"reason":item.reason,"state":item.state,
        "review_note":item.review_note,"completion_note":item.completion_note,"employee":item.employee_id,
        "onboarding_reference":item.onboarding_reference,"can_review":independent and item.state=="pending",
        "can_withdraw":independent and item.state=="approved",
        "can_convert":independent and item.state=="approved" and settings.IC_RECRUITMENT_ACTIVATION_ENABLED and
            today-timedelta(days=30)<=item.starts_on<=today}


def audit(item,user,action):
    models.AuditEvent.objects.create(organisation_id=item.organisation_id,actor=user,resource="RecruitmentCase",
        resource_id=str(item.pk),action=action,changes={"branch_id":item.branch_id,"state":item.state,
            "employee_id":item.employee_id,"account_created":False,"payroll_changed":False})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def cases(request):
    user=current_user(request.user)
    if user is None:raise PermissionDenied("Active HR account required.")
    if request.method=="GET":
        qs=_scope(request,scoped(user)).select_related("branch")
        orgs,branches=management_scopes(user,ROLES)
        available=models.Branch.objects.filter(Q(organisation_id__in=orgs)|Q(pk__in=branches),status="active")
        for field in ("organisation","branch"):
            raw=request.query_params.get(field)
            if raw is not None:available=available.filter(**{("organisation_id" if field=="organisation" else "pk"):positive(raw,field)})
        state=request.query_params.get("state","all")
        if state not in ("all","pending","approved","rejected","converted","withdrawn"):
            raise ValidationError({"state":"Invalid recruitment status."})
        if state!="all":qs=qs.filter(state=state)
        term=request.query_params.get("search","").strip()
        if len(term)>100:raise ValidationError({"search":"Search too long."})
        if term:qs=qs.filter(Q(reference__icontains=term)|Q(employee_number__icontains=term)|Q(first_name__icontains=term)|Q(last_name__icontains=term))
        page=positive(request.query_params.get("page","1"),"page",100000)
        return reply({"results":[row(x,user,x.organisation_id in orgs) for x in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"branches":[{"id":b.pk,"name":b.name} for b in available.order_by("name","pk")[:200]],
            "roles":[{"value":k,"label":v} for k,v in models.Employee.Role.choices],"notice":NOTICE,
            "conversion_enabled":settings.IC_RECRUITMENT_ACTIVATION_ENABLED})
    d=request.data
    if not isinstance(d,dict) or type(d.get("branch")) is not int or not 0<d["branch"]<2**63:
        raise ValidationError({"branch":"Choose an operating branch."})
    first=named(d,"first_name",1,100);last=named(d,"last_name",1,100);reason=named(d,"reason",10,700)
    ref=opaque(d,"reference",REF);number=opaque(d,"employee_number",NUMBER)
    role=d.get("role")
    if not isinstance(role,str) or role not in models.Employee.Role.values:raise ValidationError({"role":"Choose a valid employee role."})
    starts=day(d.get("starts_on"),"starts_on")
    try:
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError()
    except (ValueError,TypeError,AttributeError):raise ValidationError({"submission_id":"Use a canonical UUID v4."})
    branch=models.Branch.objects.filter(pk=d["branch"]).first()
    if branch is None or not permitted(user,branch):return reply({"detail":"Branch not found."},404)
    data={"branch_id":branch.pk,"reference":ref,"employee_number":number,"first_name":first,"last_name":last,
        "role":role,"starts_on":starts,"reason":reason}
    try:
        with transaction.atomic():
            org=models.Organisation.objects.select_for_update(no_key=True).get(pk=branch.organisation_id)
            branch=models.Branch.objects.select_for_update(of=("self",)).get(pk=branch.pk,organisation=org)
            user=current_user(user)
            if user is None or not permitted(user,branch):raise PermissionDenied("Branch authority changed.")
            old=models.RecruitmentCase.objects.filter(organisation=org,submission_id=key).first()
            if old:
                if old.requested_by_id!=user.pk or any(getattr(old,k)!=v for k,v in data.items()):
                    return reply({"detail":"Submission identifier already used."},409)
                return reply(row(old,user,org.pk in corporate_orgs(user,ROLES)))
            today=timezone.localdate(timezone=GHANA)
            if not today<=starts<=today+timedelta(days=365):raise ValidationError({"starts_on":"Choose a start date within the next year."})
            if models.Employee.objects.filter(organisation=org,employee_number__iexact=number).exists():
                return reply({"detail":"Employee number is already in use."},409)
            item=models.RecruitmentCase.objects.create(organisation=org,submission_id=key,requested_by=user,**data)
            audit(item,user,"recruitment_requested")
            return reply(row(item,user,org.pk in corporate_orgs(user,ROLES)),201)
    except IntegrityError:
        return reply({"detail":"Candidate reference or employee number is already reserved. Refresh the register."},409)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,case_id):
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("approve","reject","convert","withdraw"):
        raise ValidationError({"action":"Choose approve, reject, convert or withdraw."})
    action=d["action"];note=named(d,"note",10,700)
    reference=opaque(d,"onboarding_reference",REF) if action=="convert" else ""
    user=current_user(request.user)
    if user is None:raise PermissionDenied("Active HR account required.")
    found=scoped(user).filter(pk=case_id).values("organisation_id","branch_id").first()
    if found is None:return reply({"detail":"Recruitment case not found."},404)
    if found["organisation_id"] not in corporate_orgs(user,ROLES):raise PermissionDenied("Head-office HR authority required.")
    try:
        with transaction.atomic():
            org=models.Organisation.objects.select_for_update(no_key=True).get(pk=found["organisation_id"])
            branch=models.Branch.objects.select_for_update(of=("self",)).get(pk=found["branch_id"],organisation=org)
            user=current_user(user)
            if user is None or org.pk not in corporate_orgs(user,ROLES):raise PermissionDenied("Head-office authority changed.")
            item=scoped(user).select_for_update(of=("self",)).select_related("branch","requested_by").filter(pk=case_id,organisation=org,branch=branch).first()
            if item is None:return reply({"detail":"Recruitment case not found."},404)
            if item.requested_by_id==user.pk:raise PermissionDenied("A different head-office reviewer is required.")
            target={"approve":"approved","reject":"rejected","convert":"converted","withdraw":"withdrawn"}[action]
            if item.state==target:
                same=(item.reviewed_by_id==user.pk and item.review_note==note if action in ("approve","reject") else
                    item.completed_by_id==user.pk and item.completion_note==note and item.onboarding_reference==reference)
                return reply(row(item,user,True)) if same else reply({"detail":"Already decided."},409)
            if action in ("approve","reject"):
                if item.state!="pending":return reply({"detail":"Only pending applications can be reviewed."},409)
                if action=="approve" and (not author_valid(item) or branch.status!="active"):
                    return reply({"detail":"Request authority or branch changed. Reject and submit a fresh application."},409)
                item.reviewed_by=user;item.reviewed_at=timezone.now();item.review_note=note
                item.state=target
                item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
            else:
                if item.state!="approved":return reply({"detail":"Only approved applications can be converted or withdrawn."},409)
                if action=="convert":
                    if not settings.IC_RECRUITMENT_ACTIVATION_ENABLED:
                        return reply({"detail":"Recruitment conversion awaits organizational HR approval."},409)
                    reviewer=get_user_model().objects.filter(pk=item.reviewed_by_id,is_active=True).first()
                    today=timezone.localdate(timezone=GHANA)
                    if (not author_valid(item) or reviewer is None or org.pk not in corporate_orgs(reviewer,ROLES)
                            or branch.status!="active" or not today-timedelta(days=30)<=item.starts_on<=today):
                        return reply({"detail":"Reconcile current authorization, start date and branch before onboarding."},409)
                    if models.Employee.objects.filter(organisation=org,employee_number__iexact=item.employee_number).exists():
                        return reply({"detail":"Employee number is already in use."},409)
                    admission.require_capacity(org.pk,"employees")
                    employee=models.Employee(organisation=org,branch=branch,region=branch.region,
                        employee_number=item.employee_number,first_name=item.first_name,last_name=item.last_name,
                        role=item.role,employed_on=item.starts_on,status="active")
                    employee.full_clean()
                    employee.save()
                    item.employee=employee
                    item.onboarding_reference=reference
                item.completed_by=user;item.completed_at=timezone.now();item.completion_note=note
                item.state=target
                item.save(update_fields=["state","completed_by","completed_at","completion_note","employee","onboarding_reference"])
            audit(item,user,"recruitment_"+target)
            return reply(row(item,user,True))
    except (IntegrityError,DjangoValidationError):
        return reply({"detail":"Recruitment data changed or conflicts with the workforce register. Reconcile before retrying."},409)
