"""Platform-reviewed tenant plan terms, not invoicing or a license cutoff."""
from datetime import timedelta
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied,ValidationError
from .branch_access import corporate_orgs
from .control_room_reporting_views import GHANA,positive,reply
from .ledger_views import text_field
from .models import AccessGrant,AuditEvent,Branch,Client,Contract,Employee,LedgerAccount,Organisation,Site,TenantPlanProposal
from .tenant_plan_terms import validate_terms,limit_indicator
from . import tenant_provisioning as admission


def platform(user):
    return bool(user.is_authenticated and user.is_active and user.is_superuser and
        get_user_model().objects.filter(pk=user.pk,is_active=True,is_superuser=True).exists())


def current_plan(org):
    return TenantPlanProposal.objects.filter(organisation=org,state="approved").order_by("-reviewed_at","-pk").first()


def _org(user,pk,write=False):
    if user.is_superuser and not platform(user):
        raise PermissionDenied("Platform authorization changed.")
    if write and not platform(user):
        raise PermissionDenied("Platform administrator required.")
    if not platform(user) and pk not in corporate_orgs(user,{"admin","executive"}):
        raise PermissionDenied("Head-office administrator or executive required.")
    return Organisation.objects.filter(pk=pk).first()


def _row(item,user,is_platform=None):
    if is_platform is None:is_platform=platform(user)
    return {"id":item.pk,"previous":item.previous_id,"plan_code":item.plan_code,"mode":item.mode,
        "interval":item.interval,"amount":format(item.amount,".2f"),"currency":"GHS","duration_days":item.duration_days,
        "branch_limit":item.branch_limit,"employee_limit":item.employee_limit,"account_limit":item.account_limit,
        "state":item.state,"effective_on":item.effective_on.isoformat() if item.effective_on else None,
        "expires_on":item.expires_on.isoformat() if item.expires_on else None,
        "requested_at":item.requested_at.isoformat(),"reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review":is_platform and item.state=="pending" and item.requested_by_id!=user.pk,
        **({"reason":item.reason,"review_note":item.review_note} if is_platform else {}),
        "billed":False,"access_enforced":False}


def _usage(org,plan):
    grants=AccessGrant.objects.filter(organisation=org,user__is_active=True)
    for scope in ("branch","region","client","site"):
        grants=grants.filter(Q(**{scope+"__isnull":True})|Q(**{scope+"__organisation_id":F("organisation_id")}))
    counts={"branches":Branch.objects.filter(organisation=org,status="active").count(),
        "employees":Employee.objects.filter(organisation=org,status="active").count(),
        "accounts":grants.values("user_id").distinct().count()}
    if admission.enabled():
        counts=admission.usage_counts(org.pk)
    if plan is None:return {key:{"used":value,"limit":None,"state":"not_configured"} for key,value in counts.items()}
    return {key:limit_indicator(value,getattr(plan,field)) for key,value,field in
        ((k,v,{"branches":"branch_limit","employees":"employee_limit","accounts":"account_limit"}[k]) for k,v in counts.items())}


def onboarding_checklist(org,plan):
    """Read-only configuration signals; never certify legal/physical readiness."""
    today=timezone.localdate(timezone=GHANA)
    branches=Branch.objects.filter(organisation=org,status="active")
    staff=Employee.objects.filter(organisation=org,branch_id__in=branches.values("pk"),status="active")
    # Only actual, active named tenant accounts count, never platform operators.
    grants=AccessGrant.objects.filter(organisation=org,user__is_active=True,user__is_superuser=False,
        region__isnull=True,site__isnull=True,client__isnull=True).filter(
        Q(branch__isnull=True)|Q(branch_id__in=branches.values("pk")))
    hq=grants.filter(branch__isnull=True)
    admin=hq.filter(role="admin").values("user_id").distinct().count()
    finance=hq.filter(role__in=("admin","executive","finance")).values("user_id").distinct().count()
    clients=Client.objects.filter(organisation=org,branch_id__in=branches.values("pk"),status="active")
    sites=Site.objects.filter(organisation=org,branch_id__in=branches.values("pk"),status="active",
        client_id__in=clients.values("pk"),client__branch_id=F("branch_id"),region__organisation_id=org.pk)
    contracts=Contract.objects.filter(organisation=org,branch_id__in=branches.values("pk"),status="active",
        client_id__in=clients.values("pk"),client__branch_id=F("branch_id"),signed_on__isnull=False,
        signed_on__lte=F("starts_on"),starts_on__lte=today,ends_on__gte=today,currency="GHS")
    accounts=LedgerAccount.objects.filter(organisation=org,active=True,posting_allowed=True)
    role_count=lambda role:grants.filter(role=role).values("user_id").distinct().count()
    items=[]
    def item(code,label,configured,detail):
        items.append({"code":code,"label":label,"state":"configured" if configured else "missing","detail":detail})
    item("identity","Company identity recorded",bool(org.registration_number.strip()),"Registration number metadata only; verify company identity independently.")
    item("hq","Active head office",branches.filter(is_head_office=True).count()==1,"Exactly one active head office is required.")
    item("admin","Named tenant administrator",admin>0,f"{admin} active corporate administrator accounts; platform operators excluded.")
    item("terms","Current reviewed plan",bool(plan and admission.plan_status(plan)=="current" and
         plan.reviewed_by_id and plan.requested_by_id!=plan.reviewed_by_id and org.slug!="icommand360-demo"),
         "Commercial terms only; no collection or existing-service restriction.")
    item("operations","Operations access",role_count("operations")>0,"Assign a named operations manager to the company or an active branch.")
    item("hr","HR access",role_count("hr")>0,"Assign a named HR manager with the approved scope.")
    item("staff","Active workforce records",staff.exists(),"At least one active employee in an active operating branch.")
    item("sites","Active client sites",sites.exists(),"At least one correctly linked active site and client.")
    item("contracts","Current signed contracts",contracts.exists(),"At least one in-scope current signed Ghana cedi service contract; terms still need review.")
    item("finance","Independent finance review capacity",finance>=2,"At least two distinct active corporate finance-capable accounts.")
    item("ledger","Basic ledger account roles",all(accounts.filter(type=k).exists() for k in ("asset","liability","revenue","expense")),
         "Active posting accounts for core account classes; opening balances and tax remain subject to review.")
    for code,label,detail in (
        ("privacy","Privacy and client consent","Independent approved retention, sharing and location policies are required."),
        ("recovery","Independent recovery","Encrypted offsite backup, separate key custody and independent restore evidence required."),
        ("statutory","Accounting and employment approval","Authorized advisor validates Ghana statutory treatment, opening balances and payroll."),
        ("providers","External delivery and payment providers","Provider approval, delivery evidence and reconciliation required before enablement."),
        ("uat","Customer pilot acceptance","Named client approvers and synthetic isolation/role tests must be witnessed.")):
        items.append({"code":code,"label":label,"state":"external_review","detail":detail})
    return {"synthetic":org.slug=="icommand360-demo","items":items,"production_approved":False,
        "notice":"Configuration signals only. No account, billing, roster, feature flag or go-live approval is changed."}


def _audit(item,user,action):
    AuditEvent.objects.create(organisation=item.organisation,actor=user,resource="TenantPlanProposal",
        resource_id=str(item.pk),action=action,changes={"state":item.state,"mode":item.mode,
        "plan_code":item.plan_code,"previous":item.previous_id,"billed":False,"access_enforced":False})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def plans(request):
    user=request.user
    if request.method=="GET":
        pk=positive(request.query_params.get("organisation"),"organisation")
        org=_org(user,pk)
        if org is None:return reply({"detail":"Company not found."},404)
        page=positive(request.query_params.get("page","1"),"page",100000)
        plan=current_plan(org)
        qs=TenantPlanProposal.objects.filter(organisation=org)
        is_platform=platform(user)
        if not is_platform:qs=qs.filter(state="approved")
        return reply({"organisation":org.pk,"current":_row(plan,user,is_platform) if plan else None,
            "term_status":admission.plan_status(plan),
            "provisioning_limits_enabled":admission.enabled(),
            "usage":_usage(org,plan),"onboarding":onboarding_checklist(org,plan),"results":[_row(item,user,is_platform) for item in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"can_manage":is_platform and org.slug!="icommand360-demo",
            "notice":"No invoice, payment, renewal charge or automatic account restriction is created. "+("New provisioning limits apply to reviewed admission routes; account seats include dormant grants." if admission.enabled() else "Approved terms and usage are advisory.")})
    d=request.data
    if not isinstance(d,dict) or type(d.get("organisation")) is not int or not 0<d["organisation"]<2**63:
        raise ValidationError({"organisation":"Choose a company."})
    org=_org(user,d["organisation"],write=True)
    if org is None:return reply({"detail":"Company not found."},404)
    if org.slug=="icommand360-demo":return reply({"detail":"Synthetic demonstration tenant cannot receive commercial terms."},409)
    try:
        terms=validate_terms(d)
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError("Use canonical UUID v4.")
    except (ValueError,TypeError,AttributeError) as exc:raise ValidationError({"detail":str(exc)})
    reason=text_field(d.get("reason"),"reason",10,700)
    expected=d.get("expected_previous")
    if expected is not None and (type(expected) is not int or not 0<expected<2**63):
        raise ValidationError({"expected_previous":"Invalid prior plan."})
    with transaction.atomic():
        org=Organisation.objects.select_for_update().get(pk=org.pk)
        if not platform(user):raise PermissionDenied("Platform permission changed.")
        old=TenantPlanProposal.objects.filter(organisation=org,submission_id=key).first()
        if old:
            if old.requested_by_id!=user.pk or old.reason!=reason or old.previous_id!=expected or any(getattr(old,k)!=v for k,v in terms.items()):
                return reply({"detail":"Submission identifier already used."},409)
            return reply({**_row(old,user),"replayed":True})
        current=current_plan(org)
        if expected!=(current.pk if current else None):
            return reply({"detail":"Terms changed. Refresh before proposing."},409)
        if TenantPlanProposal.objects.filter(organisation=org,state="pending").exists():
            return reply({"detail":"Independent plan review already pending."},409)
        item=TenantPlanProposal.objects.create(organisation=org,previous=current,submission_id=key,
            reason=reason,requested_by=user,**terms)
        _audit(item,user,"tenant_plan_proposed")
        return reply({**_row(item,user),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,proposal_id):
    user=request.user
    if not platform(user):raise PermissionDenied("Platform reviewer required.")
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("approve","reject"):
        raise ValidationError({"action":"Choose approve or reject."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        org_id=TenantPlanProposal.objects.filter(pk=proposal_id).values_list("organisation_id",flat=True).first()
        if org_id is None:return reply({"detail":"Plan proposal not found."},404)
        org=Organisation.objects.select_for_update().get(pk=org_id)
        item=TenantPlanProposal.objects.select_for_update(of=("self",)).select_related("requested_by").get(pk=proposal_id)
        if not platform(user) or item.requested_by_id==user.pk:
            return reply({"detail":"A different platform administrator must review."},403)
        if item.state!="pending":return reply({"detail":"Proposal already decided."},409)
        if d["action"]=="approve":
            current=current_plan(org)
            if (not platform(item.requested_by) or org.slug=="icommand360-demo" or
                item.previous_id!=(current.pk if current else None)):
                return reply({"detail":"Plan authorization or previous terms changed. Reject and prepare a fresh proposal."},409)
            today=timezone.localdate(timezone=GHANA)
            item.effective_on=today;item.expires_on=today+timedelta(days=item.duration_days)
            item.state="approved"
        else:item.state="rejected"
        item.reviewed_by=user;item.reviewed_at=timezone.now();item.review_note=note
        item.save(update_fields=["state","reviewed_by","reviewed_at","review_note","effective_on","expires_on"])
        _audit(item,user,"tenant_plan_decided")
        return reply(_row(item,user))
