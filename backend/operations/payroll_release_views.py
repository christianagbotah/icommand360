"""Internal readiness register for provider and advisor-authorized review only."""
from decimal import Decimal
import re
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F,Q
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied,ValidationError
from .branch_access import corporate_orgs
from .control_room_reporting_views import positive,reply
from .ledger_views import text_field
from .models import AuditEvent,PayrollRun,Payslip,PayrollAdjustmentProposal,PayrollReleaseReview
from .payroll_release_snapshot import summarize_rows

FINANCE={"finance","admin","executive"}
REVIEW={"finance","admin","executive"}
REF=re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}")


def runs(user):
    if not user.is_authenticated or not get_user_model().objects.filter(pk=user.pk,is_active=True).exists():
        return PayrollRun.objects.none()
    if user.is_superuser and not get_user_model().objects.filter(pk=user.pk,is_superuser=True).exists():
        return PayrollRun.objects.none()
    return PayrollRun.objects.filter(organisation_id__in=corporate_orgs(user,FINANCE),
        branch__status="active",branch__organisation_id=F("organisation_id")
    ).exclude(organisation__slug="icommand360-demo")


def _snapshot(run,kind):
    if run.period_month.day!=1 or run.status not in (("approved",) if kind=="payout" else ("approved","paid")):
        raise ValueError("The selected payroll is not in the required recorded status.")
    unresolved=PayrollAdjustmentProposal.objects.filter(payslip__payroll_run=run).exclude(
        Q(state="rejected")|Q(state="reviewed",direction="no_change"))
    if unresolved.exists():
        raise ValueError("Unresolved or unposted attendance adjustments require separate reconciliation.")
    slips=Payslip.objects.filter(payroll_run=run)
    if slips.exclude(employee__organisation_id=run.organisation_id,employee__branch_id=run.branch_id).exists():
        raise ValueError("Payroll contains inconsistent current employee scope; manual reconciliation required.")
    # Lock source rows, but no employee financial destination data is read.
    rows=list(slips.select_for_update(of=("self",)).order_by("pk").values_list(
        "pk","employee_id","basic","allowances","deductions","net_pay")[:10001])
    data=summarize_rows(rows)
    if kind=="payout" and Decimal(data["net_pay"])<=0:
        raise ValueError("No positive recorded payout total.")
    return {"run":run.pk,"organisation":run.organisation_id,"branch":run.branch_id,
        "period":run.period_month.isoformat(),"source_status":run.status,**data}


def _scoped(qs,request,prefix=""):
    for field in ("organisation","branch"):
        raw=request.query_params.get(field)
        if raw is not None:qs=qs.filter(**{prefix+field+"_id":positive(raw,field)})
    return qs


def _row(item,user):
    return {"id":item.pk,"kind":item.kind,"channel":item.channel,"state":item.state,
        "snapshot":item.snapshot,"approval_reference":item.approval_reference,"policy_version":item.policy_version,
        "reason":item.reason,"review_note":item.review_note,
        "requested_at":item.requested_at.isoformat(),"reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review":item.state=="pending" and item.requested_by_id!=user.pk,
        "external_payment_sent":False,"statutory_return_filed":False}


def _audit(item,user,action,note=None):
    AuditEvent.objects.create(organisation_id=item.payroll_run.organisation_id,actor=user,
        resource="PayrollReleaseReview",resource_id=str(item.pk),action=action,changes={
            "branch_id":item.payroll_run.branch_id,"run_id":item.payroll_run_id,"kind":item.kind,
            "state":item.state,"rows_sha256":item.snapshot["rows_sha256"],
            "external_payment_sent":False,"statutory_return_filed":False,
            **({"decision_note":note} if note else {})})


def _eligible_user(user,run):
    return user.is_active and run.organisation_id in corporate_orgs(user,FINANCE)


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def reviews(request):
    user=request.user
    if not corporate_orgs(user,FINANCE):
        raise PermissionDenied("Head-office finance authorization required.")
    if request.method=="GET":
        scope=_scoped(runs(user),request)
        qs=PayrollReleaseReview.objects.filter(payroll_run_id__in=scope.values("pk"))
        page=positive(request.query_params.get("page","1"),"page",100000)
        return reply({"results":[_row(r,user) for r in qs.order_by("-pk")[(page-1)*25:page*25]],"total":qs.count(),
            "runs":[{"id":r.pk,"period":r.period_month.isoformat(),"status":r.status,"branch":r.branch.name}
                for r in scope.filter(status__in=["approved","paid"]).select_related("branch").order_by("-period_month","-pk")[:100]],
            "notice":"Internal readiness only. Provider onboarding and destination verification, independent reconciliation, Ghana statutory rules and authorized advisor sign-off remain separate. No transfer or filing."})
    d=request.data
    if not isinstance(d,dict) or type(d.get("run")) is not int or not 0<d["run"]<2**63:
        raise ValidationError({"run":"Choose an eligible payroll run."})
    kind,channel=d.get("kind"),d.get("channel")
    if (kind=="payout" and channel not in ("bank","momo","mixed")) or (kind=="statutory" and channel!="none") or kind not in ("payout","statutory"):
        raise ValidationError({"detail":"Choose readiness kind and matching channel."})
    reference,version=d.get("approval_reference"),d.get("policy_version")
    if any(not isinstance(v,str) or not REF.fullmatch(v) for v in (reference,version)):
        raise ValidationError({"detail":"Use opaque externally verified provider/advisor approval and policy-version references."})
    reason=text_field(d.get("reason"),"reason",10,700)
    try:
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError()
    except (ValueError,TypeError,AttributeError):raise ValidationError({"submission_id":"Use canonical UUID v4."})
    with transaction.atomic():
        run=runs(user).select_for_update(of=("self",)).filter(pk=d["run"]).first()
        if run is None:return reply({"detail":"Payroll run not found."},404)
        if not _eligible_user(user,run):raise PermissionDenied("Finance authorization changed.")
        existing=PayrollReleaseReview.objects.filter(payroll_run=run,kind=kind,submission_id=key).first()
        if existing:
            if (existing.requested_by_id,existing.channel,existing.approval_reference,existing.policy_version,existing.reason)!=(user.pk,channel,reference,version,reason):
                return reply({"detail":"Submission identifier already used."},409)
            return reply({**_row(existing,user),"replayed":True})
        if PayrollReleaseReview.objects.filter(payroll_run=run,kind=kind,state__in=["pending","reviewed"]).exists():
            return reply({"detail":"A current readiness review already exists."},409)
        try:snapshot=_snapshot(run,kind)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        item=PayrollReleaseReview.objects.create(payroll_run=run,kind=kind,channel=channel,submission_id=key,
            snapshot=snapshot,approval_reference=reference,policy_version=version,reason=reason,requested_by=user)
        _audit(item,user,"payroll_release_review_requested")
        return reply({**_row(item,user),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,review_id):
    user=request.user;d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("review","reject","revoke"):
        raise ValidationError({"action":"Choose review, reject or revoke."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        candidate=PayrollReleaseReview.objects.filter(pk=review_id,payroll_run_id__in=runs(user).values("pk")).first()
        if candidate is None:return reply({"detail":"Readiness review not found."},404)
        run=runs(user).select_for_update(of=("self",)).filter(pk=candidate.payroll_run_id).first()
        if run is None:return reply({"detail":"Payroll scope changed."},404)
        item=PayrollReleaseReview.objects.select_for_update(of=("self",)).select_related("requested_by","payroll_run").get(pk=review_id)
        if d["action"]=="revoke":
            if item.state!="reviewed":return reply({"detail":"Only reviewed readiness may be revoked."},409)
            item.state="revoked";item.revoked_by=user
            from django.utils import timezone
            item.revoked_at=timezone.now();item.save(update_fields=["state","revoked_by","revoked_at"])
        else:
            if item.state!="pending":return reply({"detail":"Already decided."},409)
            if item.requested_by_id==user.pk or run.organisation_id not in corporate_orgs(user,REVIEW):
                return reply({"detail":"Independent HQ finance reviewer required."},403)
            if d["action"]=="review":
                if not _eligible_user(item.requested_by,run):
                    return reply({"detail":"Requester's authorization changed."},409)
                try:
                    if _snapshot(run,item.kind)!=item.snapshot:raise ValueError("Payroll source changed; reject and create a fresh review.")
                except ValueError as exc:return reply({"detail":str(exc)},409)
            from django.utils import timezone
            item.state="reviewed" if d["action"]=="review" else "rejected"
            item.reviewed_by=user;item.reviewed_at=timezone.now();item.review_note=note
            item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        _audit(item,user,"payroll_release_review_decided",note)
        return reply(_row(item,user))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def readiness_summary(request,review_id):
    """Current internal aggregate only; no individual destinations or statutory fields."""
    user=request.user
    with transaction.atomic():
        item=PayrollReleaseReview.objects.filter(pk=review_id,state="reviewed",
            payroll_run_id__in=runs(user).values("pk")).first()
        if item is None:return reply({"detail":"Reviewed readiness not found."},404)
        run=runs(user).select_for_update(of=("self",)).filter(pk=item.payroll_run_id).first()
        if run is None:return reply({"detail":"Payroll scope changed."},404)
        item=PayrollReleaseReview.objects.select_for_update(of=("self",)).get(pk=item.pk)
        if item.state!="reviewed" or item.reviewed_by_id is None or item.reviewed_by_id==item.requested_by_id:
            return reply({"detail":"Readiness review withdrawn or invalid."},409)
        try:
            if _snapshot(run,item.kind)!=item.snapshot:raise ValueError("Payroll source changed; new independent review required.")
        except ValueError as exc:return reply({"detail":str(exc)},409)
        return reply({"kind":item.kind,"channel":item.channel,"snapshot":item.snapshot,
            "external_payment_sent":False,"statutory_return_filed":False,"certified":False,
            "notice":"INTERNAL DRAFT ONLY — recorded gross components, deductions and net, not PAYE/SSNIT or any statutory return. No provider batch or payment destination."})
