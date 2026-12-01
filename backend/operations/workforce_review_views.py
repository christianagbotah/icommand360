"""Scoped HR credential review and leave planning, with no sensitive evidence uploads."""
from datetime import timedelta
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction,IntegrityError
from django.db.models import F,Q,Exists,OuterRef,Count
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import management_scopes
from .control_room_reporting_views import day,bounds,positive,reply,GHANA
from .models import AuditEvent,Employee,ShiftAssignment,StaffCredential,StaffLeaveReview

ROLES={"admin","executive","hr"}
CATEGORIES={"training","licence","first_aid","other"}


def _employees(user):
    orgs,branches=management_scopes(user,ROLES)
    return Employee.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__isnull=False,branch__organisation_id=F("organisation_id"))


def _scope(request,qs,prefix=""):
    for field in ("organisation","branch"):
        raw=request.query_params.get(field)
        if raw is not None:qs=qs.filter(**{prefix+field+"_id":positive(raw,field)})
    return qs


def _audit(user,employee,resource,pk,action,changes):
    AuditEvent.objects.create(actor=user,organisation_id=employee.organisation_id,resource=resource,
        resource_id=str(pk),action=action,changes={"employee_id":employee.pk,"branch_id":employee.branch_id,**changes})


def _renewal_source_valid(source):
    return bool(source and source.state=="acknowledged" and source.expires_on is not None and
        source.reviewed_by_id is not None and source.reviewed_at is not None and source.requested_by_id!=source.reviewed_by_id)


def _renewal_valid(source,item):
    return (_renewal_source_valid(source) and source.pk!=item.pk and source.employee_id==item.employee_id and
        all(getattr(source,field)==getattr(item,field) for field in ("category","title","issuer")) and
        item.issued_on>source.issued_on and item.expires_on is not None and item.expires_on>source.expires_on and
        item.issued_on<=timezone.localdate(timezone=GHANA)<=item.expires_on)


def _credential(row,user=None):
    pending=getattr(row,"has_pending_renewal",None)
    acknowledged=getattr(row,"has_acknowledged_renewal",None)
    if pending is None or acknowledged is None:
        pending=row.renewals.filter(state__in=("pending","acknowledged")).exists()
        acknowledged=bool(_renewal_source_valid(row) and row.renewals.filter(state="acknowledged",employee_id=row.employee_id,
            category=row.category,title=row.title,issuer=row.issuer,issued_on__gt=row.issued_on,
            expires_on__gt=row.expires_on,issued_on__lte=timezone.localdate(timezone=GHANA),expires_on__gte=F("issued_on"),
            reviewed_by__isnull=False,reviewed_at__isnull=False).exclude(reviewed_by_id=F("requested_by_id")).exists())
    today=timezone.localdate(timezone=GHANA)
    expiry="not_recorded" if row.expires_on is None else "expired" if row.expires_on<today else "due_soon" if row.expires_on<=today+timedelta(days=30) else "current"
    return {"id":row.pk,"employee":row.employee_id,"employee_name":row.employee.full_name,
        "branch":row.employee.branch.name,"category":row.category,"title":row.title,"issuer":row.issuer,
        "issued_on":row.issued_on.isoformat(),"expires_on":row.expires_on.isoformat() if row.expires_on else None,
        "expiry":expiry,"state":row.state,"review_note":row.review_note,"renewal_of":row.renewal_of_id,
        "renewal_state":"acknowledged" if acknowledged else "pending" if pending else "none",
        "can_renew":bool(user and user.pk!=row.employee.user_id and _renewal_source_valid(row) and not pending and not acknowledged
            and row.employee.status=="active" and row.employee.branch.status=="active")}


def _review_data(request):
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("acknowledge","reject"):
        raise ValidationError({"action":"Choose acknowledge or reject."})
    note=d.get("note")
    if not isinstance(note,str) or not 10<=len(note.strip())<=700:
        raise ValidationError({"note":"Provide a 10–700 character rationale; do not include private document or medical details."})
    return d["action"],note.strip()


def _author_still_authorized(user_id, employee_id):
    author=get_user_model().objects.filter(pk=user_id,is_active=True).first()
    return author is not None and _employees(author).filter(pk=employee_id).exists()


def _active_employee(user,pk):
    return _employees(user).select_for_update(of=("self",)).filter(pk=pk,status="active",branch__status="active").first()


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def credentials(request):
    if request.method=="GET":
        staff=_scope(request,_employees(request.user))
        successors=StaffCredential.objects.filter(renewal_of_id=OuterRef("pk"))
        reviewed_successors=successors.filter(employee_id=OuterRef("employee_id"),category=OuterRef("category"),
            title=OuterRef("title"),issuer=OuterRef("issuer"),issued_on__gt=OuterRef("issued_on"),
            expires_on__gt=OuterRef("expires_on"),issued_on__lte=timezone.localdate(timezone=GHANA),
            expires_on__gte=F("issued_on"),reviewed_by__isnull=False,reviewed_at__isnull=False,
            renewal_of__state="acknowledged",renewal_of__reviewed_by__isnull=False,renewal_of__reviewed_at__isnull=False
        ).exclude(reviewed_by_id=F("requested_by_id")).exclude(renewal_of__reviewed_by_id=F("renewal_of__requested_by_id"))
        qs=StaffCredential.objects.filter(employee_id__in=staff.values("pk")).select_related("employee__branch").annotate(
            has_pending_renewal=Exists(successors.filter(state__in=("pending","acknowledged"))),
            has_acknowledged_renewal=Exists(reviewed_successors.filter(state="acknowledged")))
        term=request.query_params.get("search","").strip()
        staff_term=request.query_params.get("staff_search","").strip()
        if len(term)>100 or len(staff_term)>100:raise ValidationError({"search":"Search is too long."})
        if term:qs=qs.filter(Q(employee__first_name__icontains=term)|Q(employee__last_name__icontains=term)|
            Q(employee__employee_number__icontains=term)|Q(title__icontains=term)|Q(issuer__icontains=term))
        if staff_term:staff=staff.filter(Q(first_name__icontains=staff_term)|Q(last_name__icontains=staff_term)|Q(employee_number__icontains=staff_term))
        today=timezone.localdate(timezone=GHANA);limit=today+timedelta(days=30)
        current=Q(state="acknowledged",has_acknowledged_renewal=False)
        filters={"pending":Q(state="pending"),"acknowledged":Q(state="acknowledged"),"rejected":Q(state="rejected"),
            "expiring":current&Q(expires_on__lte=limit),"expired":current&Q(expires_on__lt=today),
            "due_soon":current&Q(expires_on__gte=today,expires_on__lte=limit),"current":current&Q(expires_on__gt=limit),
            "not_recorded":current&Q(expires_on__isnull=True),"superseded":Q(has_acknowledged_renewal=True)}
        summary=qs.aggregate(**{key:Count("pk",filter=where) for key,where in filters.items()},all=Count("pk"))
        state=request.query_params.get("state","all")
        if state!="all" and state not in filters:raise ValidationError({"state":"Invalid status."})
        if state!="all":qs=qs.filter(filters[state])
        page=positive(request.query_params.get("page","1"),"page",100000)
        return reply({"results":[{**_credential(r,request.user),"can_review":r.state=="pending" and request.user.pk not in (r.requested_by_id,r.employee.user_id)} for r in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"summary":summary,"page":page,"staff":[{"id":e.pk,"name":e.full_name,"branch":e.branch.name}
                for e in staff.filter(status="active",branch__status="active").select_related("branch").order_by("first_name","last_name","pk")[:200]],
            "notice":"HR metadata only; no identity scans or evidence documents. Acknowledgment records review, not independently certified licensing."})
    d=request.data
    if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    pk,category,title,issuer=d.get("employee"),d.get("category"),d.get("title"),d.get("issuer")
    if type(pk) is not int or not 0<pk<2**63 or not isinstance(category,str) or category not in CATEGORIES or not isinstance(title,str) or not 2<=len(title.strip())<=160 or not isinstance(issuer,str) or not 2<=len(issuer.strip())<=160:
        raise ValidationError({"detail":"Choose employee, category, credential title and issuer."})
    issued=day(d.get("issued_on"),"issued_on")
    expires=day(d["expires_on"],"expires_on") if d.get("expires_on") else None
    if issued>timezone.localdate(timezone=GHANA) or (expires is not None and expires<issued):
        raise ValidationError({"detail":"Invalid issue or expiry dates."})
    with transaction.atomic():
        e=_active_employee(request.user,pk)
        if e is None:return reply({"detail":"Employee not found."},404)
        if StaffCredential.objects.filter(employee=e,category=category,title=title.strip(),issuer=issuer.strip(),
            issued_on=issued,expires_on=expires,state__in=("pending","acknowledged")).exists():
            return reply({"detail":"Matching credential metadata already exists."},409)
        item=StaffCredential.objects.create(employee=e,category=category,title=title.strip(),issuer=issuer.strip(),
            issued_on=issued,expires_on=expires,requested_by=request.user)
        _audit(request.user,e,"StaffCredential",item.pk,"staff_credential_recorded",{"category":category,"metadata_only":True})
        return reply(_credential(item),201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def credential_review(request,credential_id):
    action,note=_review_data(request)
    with transaction.atomic():
        employee_id=StaffCredential.objects.filter(pk=credential_id,employee_id__in=_employees(request.user).values("pk")).values_list("employee_id",flat=True).first()
        if employee_id is None:return reply({"detail":"Credential not found."},404)
        e=_active_employee(request.user,employee_id)
        if e is None:return reply({"detail":"Employee scope changed."},409)
        item=StaffCredential.objects.select_for_update(of=("self",)).filter(pk=credential_id,employee=e).first()
        if item is None:return reply({"detail":"Credential not found."},404)
        if request.user.pk in (item.requested_by_id,e.user_id):return reply({"detail":"Independent HR reviewer required."},403)
        if item.state!="pending":return reply({"detail":"Already reviewed."},409)
        if action=="acknowledge" and not _author_still_authorized(item.requested_by_id,e.pk):
            return reply({"detail":"Request author no longer has current HR authority. Reject and submit a fresh record."},409)
        if action=="acknowledge" and item.renewal_of_id is not None:
            source=StaffCredential.objects.select_for_update(of=("self",)).filter(pk=item.renewal_of_id,employee=e).first()
            if not _renewal_valid(source,item):
                return reply({"detail":"Renewal source or validity changed. Reject and reconcile the credential history."},409)
        item.state="acknowledged" if action=="acknowledge" else "rejected"
        item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_note=note
        item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        _audit(request.user,e,"StaffCredential",item.pk,"staff_credential_reviewed",{"state":item.state,"note":note,"licence_independently_certified":False})
        return reply(_credential(item))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def credential_renewal(request,credential_id):
    d=request.data
    if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    issued=day(d.get("issued_on"),"issued_on")
    expires=day(d.get("expires_on"),"expires_on")
    try:
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError()
    except (ValueError,TypeError,AttributeError):
        raise ValidationError({"submission_id":"Use a canonical UUID v4."})
    with transaction.atomic():
        employee_id=StaffCredential.objects.filter(pk=credential_id,employee_id__in=_employees(request.user).values("pk")).values_list("employee_id",flat=True).first()
        if employee_id is None:return reply({"detail":"Credential not found."},404)
        e=_active_employee(request.user,employee_id)
        if e is None:return reply({"detail":"Employee scope changed."},409)
        if e.user_id==request.user.pk:return reply({"detail":"Independent HR recording required."},403)
        source=StaffCredential.objects.select_for_update(of=("self",)).filter(pk=credential_id,employee=e).first()
        if source is None:return reply({"detail":"Credential not found."},404)
        prior=StaffCredential.objects.filter(employee=e,renewal_submission_id=key).first()
        if prior:
            if prior.requested_by_id!=request.user.pk or prior.renewal_of_id!=source.pk or prior.issued_on!=issued or prior.expires_on!=expires:
                return reply({"detail":"Submission identifier already used."},409)
            return reply({**_credential(prior,request.user),"replayed":True})
        if StaffCredential.objects.filter(renewal_of=source,state__in=("pending","acknowledged")).exists():
            return reply({"detail":"Credential already has a pending or acknowledged renewal."},409)
        item=StaffCredential(employee=e,category=source.category,title=source.title,issuer=source.issuer,
            issued_on=issued,expires_on=expires,requested_by=request.user,renewal_of=source,renewal_submission_id=key)
        if not _renewal_valid(source,item):
            return reply({"detail":"Renew a reviewed expiring credential with a later issue date and extended, current expiry."},409)
        if StaffCredential.objects.filter(employee=e,category=item.category,title=item.title,issuer=item.issuer,
            issued_on=issued,expires_on=expires,state__in=("pending","acknowledged")).exists():
            return reply({"detail":"Matching credential metadata already exists."},409)
        try:
            with transaction.atomic():item.save()
        except IntegrityError:
            return reply({"detail":"Renewal or retry identity already exists."},409)
        _audit(request.user,e,"StaffCredential",item.pk,"staff_credential_renewal_requested",
            {"renewal_of":source.pk,"metadata_only":True})
        return reply({**_credential(item,request.user),"replayed":False},201)


def _leave(row):
    return {"id":row.pk,"employee":row.employee_id,"employee_name":row.employee.full_name,
        "branch":row.branch.name,"starts_on":row.starts_on.isoformat(),"ends_on":row.ends_on.isoformat(),
        "state":row.state,"review_note":row.review_note}


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def leave_reviews(request):
    if request.method=="GET":
        staff=_scope(request,_employees(request.user))
        qs=_scope(request,StaffLeaveReview.objects.filter(employee_id__in=staff.values("pk"),
            employee__organisation_id=F("organisation_id"),branch__organisation_id=F("organisation_id"),
            employee__branch_id=F("branch_id"))).select_related("employee","branch")
        page=positive(request.query_params.get("page","1"),"page",100000)
        return reply({"results":[{**_leave(r),"can_review":r.state=="pending" and request.user.pk not in (r.requested_by_id,r.employee.user_id),
            "cancellation":_cancellation_info(r,request.user)} for r in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"page":page,"staff":[{"id":e.pk,"name":e.full_name,"branch":e.branch.name} for e in staff.filter(status="active",branch__status="active").select_related("branch").order_by("first_name","last_name","pk")[:200]],
            "notice":"Future leave planning only. No medical details, statutory entitlement calculation, payroll or automatic roster changes."})
    d=request.data
    if not isinstance(d,dict) or type(d.get("employee")) is not int or not 0<d["employee"]<2**63:
        raise ValidationError({"employee":"Choose an employee."})
    start,end=day(d.get("starts_on"),"starts_on"),day(d.get("ends_on"),"ends_on")
    today=timezone.localdate(timezone=GHANA)
    if start<today or end<start or (end-start).days>365 or end>today+timedelta(days=730):
        raise ValidationError({"detail":"Choose a future leave period of at most 366 days."})
    with transaction.atomic():
        e=_active_employee(request.user,d["employee"])
        if e is None:return reply({"detail":"Employee not found."},404)
        if StaffLeaveReview.objects.filter(employee=e,state__in=("pending","acknowledged"),
                starts_on__lte=end,ends_on__gte=start).exists():
            return reply({"detail":"An overlapping leave request exists."},409)
        row=StaffLeaveReview.objects.create(employee=e,organisation_id=e.organisation_id,branch_id=e.branch_id,
            starts_on=start,ends_on=end,requested_by=request.user)
        _audit(request.user,e,"StaffLeaveReview",row.pk,"staff_leave_requested",{"starts_on":start.isoformat(),"ends_on":end.isoformat()})
        return reply(_leave(row),201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def leave_decision(request,leave_id):
    action,note=_review_data(request)
    with transaction.atomic():
        scoped=StaffLeaveReview.objects.filter(pk=leave_id,
            employee_id__in=_employees(request.user).values("pk"),employee__organisation_id=F("organisation_id"),
            employee__branch_id=F("branch_id"),branch__organisation_id=F("organisation_id"))
        employee_id=scoped.values_list("employee_id",flat=True).first()
        if employee_id is None:return reply({"detail":"Leave review not found."},404)
        e=_active_employee(request.user,employee_id)
        if e is None:return reply({"detail":"Employee scope changed."},409)
        row=scoped.select_for_update(of=("self",)).filter(employee=e,branch_id=e.branch_id).first()
        if row is None:return reply({"detail":"Employee scope changed."},409)
        if request.user.pk in (row.requested_by_id,e.user_id):return reply({"detail":"Independent HR reviewer required."},403)
        if row.state!="pending":return reply({"detail":"Already reviewed."},409)
        if action=="acknowledge":
            if not _author_still_authorized(row.requested_by_id,e.pk):
                return reply({"detail":"Request author no longer has current HR authority. Reject and submit a fresh record."},409)
            if row.starts_on<timezone.localdate(timezone=GHANA):
                return reply({"detail":"Leave period has already started. Use a reviewed historical process."},409)
            start,end=bounds(row.starts_on,row.ends_on)
            if ShiftAssignment.objects.filter(employee=e,shift__starts_at__lt=end,shift__ends_at__gt=start).exists():
                return reply({"detail":"Overlapping scheduled duties require independent roster reconciliation before leave review."},409)
        row.state="acknowledged" if action=="acknowledge" else "rejected"
        row.reviewed_by=request.user;row.reviewed_at=timezone.now();row.review_note=note
        row.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        _audit(request.user,e,"StaffLeaveReview",row.pk,"staff_leave_reviewed",{"state":row.state,"note":note,"payroll_changed":False,"roster_changed":False})
        return reply(_leave(row))


CANCEL_RESOURCE="StaffLeaveCancellation"
CANCEL_REQUEST="staff_leave_cancellation_requested"
CANCEL_APPROVED="staff_leave_cancellation_approved"
CANCEL_REJECTED="staff_leave_cancellation_rejected"


def _cancellation_scope(row):
    return AuditEvent.objects.filter(organisation_id=row.organisation_id,resource=CANCEL_RESOURCE,
        resource_id__startswith=f"{row.pk}:")


def _cancellation_snapshot(row):
    return {"leave_id":row.pk,"employee_id":row.employee_id,"branch_id":row.branch_id,
        "starts_on":row.starts_on.isoformat(),"ends_on":row.ends_on.isoformat(),
        "original_reviewed_by":row.reviewed_by_id,
        "original_reviewed_at":row.reviewed_at.isoformat() if row.reviewed_at else None}


def _cancellation_history(row):
    events=list(_cancellation_scope(row).order_by("occurred_at","pk")[:101])
    if len(events)>100:raise ValueError("Cancellation history requires independent reconciliation.")
    requests={};decisions={}
    for event in events:
        changes=event.changes
        if not isinstance(changes,dict) or not event.actor_id:
            raise ValueError("Malformed cancellation history.")
        note=changes.get("note")
        if not isinstance(note,str) or not 10<=len(note.strip())<=700:
            raise ValueError("Malformed cancellation rationale.")
        expected_scope={"leave_id":row.pk,"employee_id":row.employee_id,"branch_id":row.branch_id}
        if any(type(changes.get(k)) is not int or changes[k]!=v for k,v in expected_scope.items()):
            raise ValueError("Malformed cancellation scope.")
        try:
            suffix=event.resource_id.split(":")[-1]
            key=uuid.UUID(suffix)
            if key.version!=4 or event.resource_id!=f"{row.pk}:{key}":raise ValueError()
        except (ValueError,TypeError,AttributeError):
            raise ValueError("Malformed cancellation identifier.")
        if changes.get("snapshot")!=_cancellation_snapshot(row):
            raise ValueError("Leave terms changed; reconcile the cancellation history.")
        if event.action==CANCEL_REQUEST:
            if event.resource_id in requests:raise ValueError("Conflicting cancellation requests.")
            requests[event.resource_id]=event
        elif event.action in (CANCEL_APPROVED,CANCEL_REJECTED):
            origin=requests.get(event.resource_id)
            if (origin is None or event.resource_id in decisions or
                type(changes.get("request_id")) is not int or changes["request_id"]!=origin.pk or
                origin.actor_id==event.actor_id or changes.get("roster_changed") is not False or
                changes.get("payroll_changed") is not False):
                raise ValueError("Conflicting cancellation decisions.")
            decisions[event.resource_id]=event
        else:raise ValueError("Unexpected cancellation event.")
    pending=[e for key,e in requests.items() if key not in decisions]
    approved=[e for e in decisions.values() if e.action==CANCEL_APPROVED]
    if len(pending)>1 or len(approved)>1 or (approved and pending) or bool(approved)!=(row.state=="cancelled"):
        raise ValueError("Inconsistent leave cancellation history.")
    return requests,decisions,pending


def _cancellation_info(row,user):
    try:requests,decisions,pending=_cancellation_history(row)
    except ValueError:
        return {"state":"reconcile","can_request":False,"can_review":False,"request_id":None}
    future=(row.state=="acknowledged" and row.starts_on>timezone.localdate(timezone=GHANA) and
            row.employee.status=="active" and row.branch.status=="active" and
            row.reviewed_by_id is not None and row.reviewed_at is not None and
            row.reviewed_by_id!=row.requested_by_id)
    eligible=future and user.pk!=row.employee.user_id
    last=next(reversed(decisions.values()),None) if decisions else None
    return {"state":"pending" if pending else "cancelled" if row.state=="cancelled" else
        "rejected" if last else "none","can_request":eligible and not pending and len(requests)<49,
        "can_review":eligible and bool(pending) and pending[0].actor_id!=user.pk,
        "request_id":pending[0].pk if pending else None,
        "note":pending[0].changes["note"] if pending else last.changes["note"] if last else ""}


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def leave_cancellation(request,leave_id):
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("request","approve","reject"):
        raise ValidationError({"action":"Choose request, approve or reject."})
    action=d["action"];note=d.get("note")
    if not isinstance(note,str) or not 10<=len(note.strip())<=700:
        raise ValidationError({"note":"Provide a 10–700 character rationale without private medical details."})
    note=note.strip()
    if action=="request":
        try:
            key=uuid.UUID(str(d.get("submission_id")))
            if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError()
        except (ValueError,TypeError,AttributeError):
            raise ValidationError({"submission_id":"Use a canonical UUID v4."})
    elif type(d.get("request_id")) is not int or not 0<d["request_id"]<2**63:
        raise ValidationError({"request_id":"Select a valid cancellation request."})
    with transaction.atomic():
        scoped=StaffLeaveReview.objects.filter(pk=leave_id,
            employee_id__in=_employees(request.user).values("pk"),
            employee__organisation_id=F("organisation_id"),
            employee__branch_id=F("branch_id"),branch__organisation_id=F("organisation_id"))
        employee_id=scoped.values_list("employee_id",flat=True).first()
        if employee_id is None:return reply({"detail":"Leave review not found."},404)
        e=_active_employee(request.user,employee_id)
        if e is None:return reply({"detail":"Employee scope changed."},409)
        row=scoped.select_for_update(of=("self",)).select_related("employee","branch").filter(employee=e,branch_id=e.branch_id).first()
        if row is None:return reply({"detail":"Employee scope changed."},409)
        if request.user.pk==e.user_id:return reply({"detail":"Independent HR action required."},403)
        try:requests,decisions,pending=_cancellation_history(row)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        snap=_cancellation_snapshot(row)
        if action=="request":
            identifier=f"{row.pk}:{key}"
            existing=requests.get(identifier)
            if existing:
                if existing.actor_id!=request.user.pk or existing.changes.get("note")!=note:
                    return reply({"detail":"Submission identifier already used."},409)
                return reply({"id":existing.pk,"cancellation":_cancellation_info(row,request.user),"replayed":True})
            if not _cancellation_info(row,request.user)["can_request"]:
                return reply({"detail":"Only an acknowledged future leave with no pending cancellation is eligible."},409)
            event=AuditEvent.objects.create(actor=request.user,organisation_id=row.organisation_id,
                resource=CANCEL_RESOURCE,resource_id=identifier,action=CANCEL_REQUEST,
                changes={"leave_id":row.pk,"employee_id":e.pk,"branch_id":e.branch_id,
                         "snapshot":snap,"note":note})
            return reply({"id":event.pk,"cancellation":_cancellation_info(row,request.user),"replayed":False},201)
        origin=next((event for event in requests.values() if event.pk==d["request_id"]),None)
        if origin is None:return reply({"detail":"Cancellation request not found."},404)
        if origin.actor_id==request.user.pk:return reply({"detail":"A different HR reviewer is required."},403)
        target=CANCEL_APPROVED if action=="approve" else CANCEL_REJECTED
        existing=decisions.get(origin.resource_id)
        if existing:
            if existing.action==target and existing.actor_id==request.user.pk and existing.changes.get("note")==note:
                return reply({"cancellation":_cancellation_info(row,request.user),"replayed":True})
            return reply({"detail":"Cancellation request already decided."},409)
        if (row.state!="acknowledged" or row.starts_on<=timezone.localdate(timezone=GHANA) or
                row.reviewed_by_id is None or row.reviewed_at is None or row.reviewed_by_id==row.requested_by_id):
            return reply({"detail":"Leave has started or is no longer acknowledged; use historical reconciliation."},409)
        if action=="approve" and not _author_still_authorized(origin.actor_id,e.pk):
            return reply({"detail":"Requester no longer has current HR authority. Reject and submit a fresh request."},409)
        AuditEvent.objects.create(actor=request.user,organisation_id=row.organisation_id,resource=CANCEL_RESOURCE,
            resource_id=origin.resource_id,action=target,changes={"leave_id":row.pk,"employee_id":e.pk,
                "branch_id":e.branch_id,"snapshot":snap,"request_id":origin.pk,"note":note,
                "roster_changed":False,"payroll_changed":False})
        if action=="approve":
            row.state="cancelled"
            row.save(update_fields=["state"])
        return reply({"cancellation":_cancellation_info(row,request.user),"replayed":False})
