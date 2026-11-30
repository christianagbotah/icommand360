"""B07 manual payroll reconciliation register: independent HR and HQ finance review.

A reviewed proposal is NOT a posted payroll adjustment or statutory determination.
No payroll, attendance, journal, or payment values are changed by these endpoints.
"""
from datetime import timedelta
from decimal import Decimal
import uuid
from django.db import transaction
from django.db.models import F,Q,Exists,OuterRef,Sum
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import management_scopes,corporate_orgs
from .control_room_reporting_views import GHANA,positive,reply
from .customer_credit_math import parse_money
from .payroll_adjustment_math import validate_adjustment
from .ledger_views import text_field
from .models import (AttendanceCorrection,ShiftAssignment,PayrollRun,Payslip,
    PayrollAdjustmentProposal,AuditEvent)

HR={"hr","admin","executive"}
FINANCE={"finance","admin","executive"}


def corrections(user,roles=HR|FINANCE):
    orgs,branches=management_scopes(user,roles)
    return AttendanceCorrection.objects.filter(
        Q(assignment__shift__organisation_id__in=orgs)|Q(assignment__shift__branch_id__in=branches),
        assignment__shift__branch__isnull=False,
        assignment__shift__branch__organisation_id=F("assignment__shift__organisation_id"),
        assignment__shift__site__organisation_id=F("assignment__shift__organisation_id"),
        assignment__shift__site__branch_id=F("assignment__shift__branch_id"),
        assignment__employee__organisation_id=F("assignment__shift__organisation_id"),
        assignment__employee__branch_id=F("assignment__shift__branch_id"))


def proposals(user):
    return PayrollAdjustmentProposal.objects.filter(correction_id__in=corrections(user).values("pk"),
        organisation_id=F("correction__assignment__shift__organisation_id"),
        branch_id=F("correction__assignment__shift__branch_id"),
        payslip__employee_id=F("correction__assignment__employee_id"),
        payslip__payroll_run__organisation_id=F("organisation_id"),
        payslip__payroll_run__branch_id=F("branch_id"))


def scoped(qs,request,prefix=""):
    for field in ("organisation","branch"):
        raw=request.query_params.get(field)
        if raw is not None:qs=qs.filter(**{prefix+field+"_id":positive(raw,field)})
    return qs


def _independent(user,correction,assignment,*ids):
    return user.pk not in (correction.requested_by_id,correction.reviewed_by_id,assignment.employee.user_id,*ids)


def _iso(v):
    return v.isoformat() if v is not None else None


def _lock_source(visible):
    assignment=ShiftAssignment.objects.select_for_update().select_related("shift","employee").get(pk=visible.assignment_id)
    correction=AttendanceCorrection.objects.select_for_update().get(pk=visible.pk)
    return assignment,correction


def _snapshot(assignment,correction,expected_slip=None):
    shift=assignment.shift
    if correction.status!="approved" or not correction.reviewed_by_id or not correction.reviewed_at or shift.ends_at>timezone.now():
        raise ValueError("Only independently approved corrections for ended duties are eligible.")
    if (shift.branch_id is None or assignment.employee.organisation_id!=shift.organisation_id
            or assignment.employee.branch_id!=shift.branch_id or shift.branch.status!="active"):
        raise ValueError("Duty scope changed. Manual reconciliation required.")
    if (assignment.attendance,assignment.check_in,assignment.check_out)!=(correction.proposed_attendance,correction.proposed_check_in,correction.proposed_check_out):
        raise ValueError("Attendance changed since the correction.")
    if AttendanceCorrection.objects.filter(assignment=assignment,status="pending").exists() or AttendanceCorrection.objects.filter(
            assignment=assignment,status="approved").exclude(pk=correction.pk).filter(
            Q(reviewed_at__gt=correction.reviewed_at)|Q(reviewed_at=correction.reviewed_at,pk__gt=correction.pk)).exists():
        raise ValueError("A newer or pending correction requires review.")
    month=timezone.localtime(shift.starts_at,GHANA).date().replace(day=1)
    end_month=timezone.localtime(shift.ends_at-timedelta(microseconds=1),GHANA).date().replace(day=1)
    if month!=end_month:
        raise ValueError("Cross-month duty requires separate manual allocation.")
    run=PayrollRun.objects.select_for_update().filter(organisation_id=shift.organisation_id,
        branch_id=shift.branch_id,period_month=month,status="draft").first()
    if run is None:
        raise ValueError("A draft payroll for the duty month and branch is required.")
    slip=Payslip.objects.select_for_update().filter(payroll_run=run,employee=assignment.employee).first()
    if slip is None or (expected_slip is not None and slip.pk!=expected_slip):
        raise ValueError("Matching draft payslip missing or changed.")
    if any(v<0 for v in (slip.basic,slip.allowances,slip.deductions,slip.net_pay)) or slip.net_pay!=slip.basic+slip.allowances-slip.deductions:
        raise ValueError("Draft payslip does not balance.")
    snapshot={"correction":correction.pk,"assignment":assignment.pk,"employee":assignment.employee_id,
        "shift_start":_iso(shift.starts_at),"shift_end":_iso(shift.ends_at),
        "original":[correction.original_attendance,_iso(correction.original_check_in),_iso(correction.original_check_out)],
        "corrected":[assignment.attendance,_iso(assignment.check_in),_iso(assignment.check_out)],
        "correction_reviewed_at":_iso(correction.reviewed_at),"correction_reviewer":correction.reviewed_by_id,
        "period":month.isoformat(),"payroll_run":run.pk,"payslip":slip.pk,
        "basic":format(slip.basic,".2f"),"allowances":format(slip.allowances,".2f"),
        "deductions":format(slip.deductions,".2f"),"net_pay":format(slip.net_pay,".2f")}
    return slip,snapshot


def _amount_check(direction,amount,slip,exclude=None):
    # _snapshot holds the draft payslip lock before this aggregate. Include
    # every non-rejected proposal for the payslip, not just this correction.
    qs=PayrollAdjustmentProposal.objects.filter(payslip=slip).exclude(state="rejected")
    if exclude is not None:qs=qs.exclude(pk=exclude)
    totals=qs.aggregate(increases=Sum("amount",filter=Q(direction="increase")),
        decreases=Sum("amount",filter=Q(direction="decrease")))
    validate_adjustment(direction,amount,slip.net_pay,
        totals["increases"] or Decimal("0.00"),totals["decreases"] or Decimal("0.00"))

def _row(item,user,hr_orgs,hr_branches,finance_orgs):
    correction=item.correction
    assignment=correction.assignment
    independent=_independent(user,correction,assignment,item.requested_by_id,item.hr_by_id,item.finance_by_id)
    return {"id":item.pk,"correction":item.correction_id,"officer":assignment.employee.full_name,
        "branch":item.branch.name,"period":item.snapshot["period"],"direction":item.direction,
        "amount":format(item.amount,".2f"),"currency":"GHS","reason":item.reason,"state":item.state,
        "hr_note":item.hr_note,"finance_note":item.finance_note,
        "source_attendance":{"original":item.snapshot.get("original"),"corrected":item.snapshot.get("corrected")},
        "source_payroll":{"run":item.snapshot.get("payroll_run"),"payslip":item.snapshot.get("payslip"),"net_pay":item.snapshot.get("net_pay")},
        "requested_at":_iso(item.requested_at),"hr_at":_iso(item.hr_at),"finance_at":_iso(item.finance_at),
        "can_review":independent and (
            (item.state=="pending_hr" and (item.organisation_id in hr_orgs or item.branch_id in hr_branches))
            or (item.state=="pending_finance" and item.organisation_id in finance_orgs)),
        "posted":False}


def _response_row(item,user):
    orgs,branches=management_scopes(user,HR)
    return _row(item,user,orgs,branches,corporate_orgs(user,FINANCE))


def _audit(item,user,action):
    AuditEvent.objects.create(actor=user,organisation_id=item.organisation_id,
        resource="PayrollAdjustmentProposal",resource_id=str(item.pk),action=action,
        changes={"branch_id":item.branch_id,"correction_id":item.correction_id,
            "payslip_id":item.payslip_id,"state":item.state,"direction":item.direction,
            "amount":format(item.amount,".2f"),"currency":"GHS","posted":False})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def adjustment_proposals(request):
    user=request.user
    if request.method=="GET":
        page=positive(request.query_params.get("page","1"),"page",100000)
        candidate_page=positive(request.query_params.get("candidate_page","1"),"candidate_page",100000)
        qs=scoped(proposals(user),request).select_related("branch","correction__assignment__employee")
        active=PayrollAdjustmentProposal.objects.filter(correction__assignment_id=OuterRef("assignment_id")).exclude(state="rejected")
        eligible=scoped(corrections(user,HR),request,"assignment__shift__").filter(
            status="approved",assignment__shift__ends_at__lte=timezone.now(),assignment__shift__branch__status="active"
        ).annotate(has_proposal=Exists(active)).filter(has_proposal=False).exclude(
            Q(requested_by=user)|Q(reviewed_by=user)|Q(assignment__employee__user=user)).select_related("assignment__employee","assignment__shift__branch")
        orgs,branches=management_scopes(user,HR)
        finance=corporate_orgs(user,FINANCE)
        return reply({"results":[_row(r,user,orgs,branches,finance) for r in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"candidates":[{"id":c.pk,"officer":c.assignment.employee.full_name,
            "branch":c.assignment.shift.branch.name,"duty":_iso(c.assignment.shift.starts_at)}
            for c in eligible.order_by("-reviewed_at","-pk")[(candidate_page-1)*50:candidate_page*50]],
            "candidate_total":eligible.count(),"notice":"Manual review only. A matching draft payslip is required. Reviewed proposals do not alter pay, certify labour compliance or initiate a payout."})
    d=request.data
    if not isinstance(d,dict) or type(d.get("correction")) is not int or not 0<d["correction"]<2**63:
        raise ValidationError({"correction":"Choose an approved correction."})
    direction=d.get("direction")
    if direction not in ("increase","decrease","no_change"):
        raise ValidationError({"direction":"Choose increase, decrease or no change."})
    try:
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError("Use canonical UUID v4.")
        amount=parse_money(d.get("amount"))
    except (ValueError,TypeError,AttributeError) as exc:
        raise ValidationError({"detail":str(exc)})
    reason=text_field(d.get("reason"),"reason",10,700)
    with transaction.atomic():
        visible=corrections(user,HR).filter(pk=d["correction"]).first()
        if visible is None:return reply({"detail":"Correction not found."},404)
        assignment,correction=_lock_source(visible)
        if not corrections(user,HR).filter(pk=correction.pk).exists():
            return reply({"detail":"Correction not found."},404)
        if not _independent(user,correction,assignment):
            return reply({"detail":"Independent HR requester required."},403)
        existing=proposals(user).filter(correction=correction,submission_id=key).first()
        if existing:
            if (existing.requested_by_id,existing.direction,existing.amount,existing.reason)!=(user.pk,direction,amount,reason):
                return reply({"detail":"Submission ID already used."},409)
            return reply({**_response_row(existing,user),"replayed":True})
        if PayrollAdjustmentProposal.objects.filter(correction__assignment=assignment).exclude(state="rejected").exists():
            return reply({"detail":"A non-rejected proposal already exists for this duty. Resolve it before proposing another."},409)
        try:
            slip,snapshot=_snapshot(assignment,correction)
            _amount_check(direction,amount,slip)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        item=PayrollAdjustmentProposal.objects.create(correction=correction,payslip=slip,
            organisation_id=assignment.shift.organisation_id,branch_id=assignment.shift.branch_id,
            submission_id=key,snapshot=snapshot,direction=direction,amount=amount,reason=reason,requested_by=user)
        _audit(item,user,"payroll_adjustment_proposed")
        return reply({**_response_row(item,user),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,proposal_id):
    d=request.data;user=request.user
    if not isinstance(d,dict) or d.get("action") not in ("review","reject"):
        raise ValidationError({"action":"Choose review or reject."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        visible=proposals(user).filter(pk=proposal_id).first()
        if visible is None:return reply({"detail":"Proposal not found."},404)
        assignment,correction=_lock_source(visible.correction)
        item=proposals(user).select_for_update(of=("self",)).filter(pk=proposal_id).first()
        if item is None:return reply({"detail":"Proposal not found."},404)
        if item.state not in ("pending_hr","pending_finance"):
            return reply({"detail":"Proposal already reviewed."},409)
        hr=item.state=="pending_hr"
        if not _independent(user,correction,assignment,item.requested_by_id,item.hr_by_id,item.finance_by_id):
            return reply({"detail":"A separate independent reviewer is required."},403)
        if hr and not corrections(user,HR).filter(pk=correction.pk).exists() or not hr and item.organisation_id not in corporate_orgs(user,FINANCE):
            return reply({"detail":"Correct HR or HQ finance reviewer required."},403)
        if d["action"]=="review":
            if not corrections(item.requested_by,HR).filter(pk=correction.pk).exists() or (not hr and (not item.hr_by_id or not corrections(item.hr_by,HR).filter(pk=correction.pk).exists())):
                return reply({"detail":"Prior HR authorization changed. Reject and prepare a new proposal."},409)
            try:
                slip,snapshot=_snapshot(assignment,correction,item.payslip_id)
                if snapshot!=item.snapshot:raise ValueError("Source changed; reject and prepare a new proposal.")
                _amount_check(item.direction,item.amount,slip,exclude=item.pk)
            except ValueError as exc:return reply({"detail":str(exc)},409)
        item.state="rejected" if d["action"]=="reject" else "pending_finance" if hr else "reviewed"
        stage="hr" if hr else "finance"
        setattr(item,stage+"_by",user);setattr(item,stage+"_at",timezone.now());setattr(item,stage+"_note",note)
        item.save(update_fields=["state",stage+"_by",stage+"_at",stage+"_note"])
        _audit(item,user,"payroll_adjustment_"+stage+"_decision")
        return reply(_response_row(item,user))
