"""Scoped staffing plan and roster conflict monitor. No automatic reassignment."""
from datetime import timedelta
from django.db import transaction
from django.db.models import Exists,F,OuterRef,Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from .branch_access import management_scopes
from .models import AuditEvent, Contract, Deployment, Shift, ShiftAssignment, ShiftStaffingTarget

ROLES={"admin","executive","operations","supervisor"}
EDIT_ROLES={"admin","executive","operations"}


def reply(data,status=200):
    r=Response(data,status=status)
    r["Cache-Control"]="private, no-store"
    return r


def scoped(user,roles):
    orgs,branches=management_scopes(user,roles)
    return Shift.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        site__organisation_id=F("organisation_id"),site__client__organisation_id=F("organisation_id")).filter(
        Q(branch__isnull=True,site__branch__isnull=True,site__client__branch__isnull=True)|
        Q(branch__organisation_id=F("organisation_id"),site__branch_id=F("branch_id"),site__client__branch_id=F("branch_id")))


def contracts(shift):
    return Contract.objects.filter(organisation_id=shift.organisation_id,branch_id=shift.branch_id,
        client_id=shift.site.client_id,status="active",
        starts_on__lte=timezone.localtime(shift.starts_at).date(),ends_on__gte=timezone.localtime(shift.ends_at-timedelta(microseconds=1)).date())


def positive(raw,field,maximum=2**63-1):
    if not isinstance(raw,str) or not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not 1<=int(raw)<=maximum:
        raise ValidationError({field:"Invalid positive integer."})
    return int(raw)


def _assignments(shift,contract_id=None):
    # Count only active guards deployed at this site for the full scheduled date range.
    start=timezone.localtime(shift.starts_at).date()
    end=timezone.localtime(shift.ends_at-timedelta(microseconds=1)).date()
    deploy=Deployment.objects.filter(employee_id=OuterRef("employee_id"),organisation_id=shift.organisation_id,
        branch_id=shift.branch_id,site_id=shift.site_id,status__in=("active","scheduled"),starts_on__lte=start).filter(
        Q(ends_on__isnull=True)|Q(ends_on__gte=end))
    if contract_id is not None:deploy=deploy.filter(contract_id=contract_id)
    overlap=ShiftAssignment.objects.filter(employee_id=OuterRef("employee_id"),
        shift__starts_at__lt=shift.ends_at,shift__ends_at__gt=shift.starts_at).exclude(shift_id=shift.pk)
    return ShiftAssignment.objects.filter(shift=shift,employee__organisation_id=shift.organisation_id).select_related("employee").annotate(
        deployed=Exists(deploy),overlap=Exists(overlap))


def row(shift,editable):
    target=getattr(shift,"staffing_target",None)
    target_valid=target is not None and contracts(shift).filter(pk=target.contract_id).exists()
    required=target.required_guards if target_valid else None
    eligible=0;conflicts=[]
    # Malformed cross-company imported rows must not expose officer names/IDs.
    invalid_scope_count=ShiftAssignment.objects.filter(shift=shift).exclude(employee__organisation_id=shift.organisation_id).count()
    for a in _assignments(shift,target.contract_id if target_valid else None):
        reasons=[]
        if a.employee.branch_id!=shift.branch_id: reasons.append("branch_mismatch")
        if a.employee.role!="guard": reasons.append("not_guard")
        if a.employee.status!="active": reasons.append("not_active")
        if not a.deployed: reasons.append("no_matching_deployment")
        if a.overlap: reasons.append("overlapping_shift")
        if reasons: conflicts.append({"assignment_id":a.pk,"officer":a.employee.full_name,"reasons":reasons})
        else: eligible+=1
    return {"shift":shift.pk,"site":shift.site.name,"branch":shift.branch.name if shift.branch_id else "Head office",
        "starts_at":shift.starts_at.isoformat(),"ends_at":shift.ends_at.isoformat(),"required_guards":required,
        "site_planning_headcount":shift.site.required_headcount,"eligible_scheduled_guards":eligible,
        "vacancies":max(required-eligible,0) if required is not None else None,
        "target_status":"contract_linked" if target_valid else "invalid_contract" if target else "not_configured",
        "contract":target.contract_id if target else None,"revision":target.revision if target else 0,
        "conflict_count":len(conflicts)+invalid_scope_count,"invalid_scope_count":invalid_scope_count,"conflicts":conflicts[:50],
        "can_edit":editable and shift.starts_at>timezone.now() and (not shift.branch_id or shift.branch.status=="active"),
        "contract_options":[{"id":c.pk,"number":c.contract_number} for c in contracts(shift).order_by("contract_number")[:100]] if editable and shift.starts_at>timezone.now() else []}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def planner(request):
    orgs,branches=management_scopes(request.user,ROLES)
    if not orgs and not branches:return reply({"detail":"No authorized staffing scope."},403)
    now=timezone.now()
    qs=scoped(request.user,ROLES).filter(site__status="active",starts_at__gte=now-timedelta(days=1),starts_at__lt=now+timedelta(days=14))
    for field in ("organisation","branch","site"):
        raw=request.query_params.get(field)
        if raw is not None:qs=qs.filter(**{field+"_id":positive(raw,field)})
    page=positive(request.query_params.get("page","1"),"page",100000)
    total=qs.count()
    edit_orgs,edit_branches=management_scopes(request.user,EDIT_ROLES)
    rows=qs.select_related("site","branch","staffing_target").order_by("starts_at","pk")[(page-1)*25:page*25]
    return reply({"results":[row(s,s.organisation_id in edit_orgs or s.branch_id in edit_branches) for s in rows],
        "total":total,"page":page,"page_size":25,"notice":"Scheduled staffing only. Targets require an active matching contract; site planning headcount is not a contractual obligation. Conflict warnings do not prove absence or reassign staff."})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def set_target(request,shift_id):
    data=request.data
    if not isinstance(data,dict):raise ValidationError({"detail":"Submit JSON."})
    contract,required,revision,note=data.get("contract"),data.get("required_guards"),data.get("revision"),data.get("reason")
    if type(contract) is not int or not 1<=contract<2**63 or type(required) is not int or not 1<=required<=10000 or type(revision) is not int or revision<0 or not isinstance(note,str) or not 10<=len(note.strip())<=700:
        raise ValidationError({"detail":"Provide contract, 1–10,000 guards, current revision and 10–700 character rationale."})
    with transaction.atomic():
        shift=scoped(request.user,EDIT_ROLES).select_for_update(of=("self",)).filter(pk=shift_id).first()
        if shift is None:return reply({"detail":"Shift not found."},404)
        if shift.starts_at<=timezone.now() or shift.site.status!="active" or (shift.branch_id and shift.branch.status!="active"):
            return reply({"detail":"Only future shifts at active sites can change staffing targets."},409)
        contract_obj=contracts(shift).filter(pk=contract).first()
        if contract_obj is None:return reply({"detail":"Choose an active contract matching the client, branch and full shift dates."},400)
        target=ShiftStaffingTarget.objects.filter(shift=shift).first()
        if (target.revision if target else 0)!=revision:return reply({"detail":"Staffing target changed. Refresh before editing."},409)
        before={"required_guards":target.required_guards,"contract":target.contract_id,"revision":target.revision} if target else None
        target=target or ShiftStaffingTarget(shift=shift)
        target.contract=contract_obj;target.required_guards=required;target.updated_by=request.user
        target.updated_at=timezone.now();target.revision=revision+1;target.reason=note.strip();target.save()
        AuditEvent.objects.create(actor=request.user,organisation_id=shift.organisation_id,resource="ShiftStaffingTarget",resource_id=str(target.pk),
            action="shift_staffing_target_set",changes={"shift_id":shift.pk,"branch_id":shift.branch_id,"before":before,
                "after":{"required_guards":required,"contract":contract,"revision":target.revision},"reason":target.reason})
        return reply({"shift":shift.pk,"revision":target.revision,"required_guards":required,"contract":contract})
