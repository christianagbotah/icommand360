"""Independent monthly billing draft preparation, never issuance or GL posting.

The existing append-only finance audit records store proposal/decision provenance.
Contract row locks serialize decisions; Invoice's unique company/number constraint
protects the deterministic draft number even if a competing import occurs.
"""
from datetime import date,timedelta
from decimal import Decimal
import re
import uuid
from django.contrib.auth import get_user_model
from django.db import IntegrityError,transaction
from django.db.models import CharField,Exists,F,OuterRef,Q,Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast,Concat
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import corporate_orgs,management_scopes
from .contract_billing_math import billing_month,draft_number,quote
from .contract_proration import service_subtotal
from .control_room_reporting_views import GHANA,day,positive,reply
from .customer_credit_math import parse_money
from .ledger_views import text_field,validate
from .models import AuditEvent,Contract,Invoice

ROLES={"admin","executive","finance"}
RESOURCE="ContractInvoiceDraft"
PROPOSE="contract_invoice_draft_proposed"
CREATED="contract_invoice_draft_created"
REJECTED="contract_invoice_draft_rejected"
DECISIONS=(CREATED,REJECTED)


def contracts(user):
    orgs,branches=management_scopes(user,ROLES)
    return Contract.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__isnull=False,branch__organisation_id=F("organisation_id"),
        client__organisation_id=F("organisation_id"),client__branch_id=F("branch_id"))


def event_scope(contract,start):
    prefix=f"{contract.pk}:{start:%Y-%m}:"
    return AuditEvent.objects.filter(organisation_id=contract.organisation_id,resource=RESOURCE,
        resource_id__startswith=prefix,changes__contract_id=contract.pk,changes__branch_id=contract.branch_id)


def make_snapshot(contract,start,last,today,tax_text,due,basis="full_month"):
    if contract.status not in ("active","expired") or contract.branch.status!="active":
        raise ValueError("Only signed active or expired contracts in active branches are eligible.")
    begin,finish,days,month_days,service_value=service_subtotal(contract.monthly_value,start,last,contract.starts_on,contract.ends_on,contract.signed_on,basis)
    if not today<=due<=today+timedelta(days=365):
        raise ValueError("Choose a due date from today through the next 365 days.")
    subtotal,tax,total=quote(service_value,tax_text,contract.currency)
    return {"contract_id":contract.pk,"branch_id":contract.branch_id,"client_id":contract.client_id,
        "contract_number":contract.contract_number,"contract_status":contract.status,
        "signed_on":contract.signed_on.isoformat(),"starts_on":contract.starts_on.isoformat(),
        "ends_on":contract.ends_on.isoformat(),"billing_month":start.strftime("%Y-%m"),
        "currency":contract.currency,"billing_basis":basis,"service_start":begin.isoformat(),"service_end":finish.isoformat(),
        "service_days":days,"month_days":month_days,"monthly_value":format(contract.monthly_value,".2f"),
        "subtotal":format(subtotal,".2f"),"tax":format(tax,".2f"),
        "total":format(total,".2f"),"number":draft_number(contract.pk,start),
        "issued_on":today.isoformat(),"due_on":due.isoformat()}


def reviewed_invoice_origin(contract,invoice,exclude_month=None):
    """Return the unique intact independent draft-creation event, or None."""
    if (contract is None or invoice.contract_id!=contract.pk or
        invoice.organisation_id!=contract.organisation_id or invoice.branch_id!=contract.branch_id or
        invoice.client_id!=contract.client_id or not invoice.branch_id):return None
    scope=AuditEvent.objects.filter(organisation_id=contract.organisation_id,resource=RESOURCE,
        changes__contract_id=contract.pk,changes__branch_id=contract.branch_id)
    decisions=list(scope.filter(action=CREATED,changes__invoice_id=invoice.pk)[:2])
    if len(decisions)!=1:return None
    decision=decisions[0]
    if (not isinstance(decision.changes,dict) or
        type(decision.changes.get("invoice_id")) is not int or
        decision.changes["invoice_id"]!=invoice.pk or
        decision.changes.get("issued") is not False or decision.changes.get("posted") is not False):return None
    proposal_id=decision.changes.get("proposal_id")
    if type(proposal_id) is not int or not 0<proposal_id<2**63:return None
    proposals=list(scope.filter(action=PROPOSE,resource_id=decision.resource_id)[:2])
    if len(proposals)!=1:return None
    proposal=proposals[0]
    if (not isinstance(proposal.changes,dict) or proposal.pk!=proposal_id or not proposal.actor_id or not decision.actor_id or
        proposal.actor_id==decision.actor_id or proposal.occurred_at>decision.occurred_at or
        scope.filter(action__in=DECISIONS,resource_id=decision.resource_id).count()!=1 or
        proposal.changes.get("coverage_confirmed") is not True or
        decision.changes.get("coverage_confirmed") is not True):return None
    snap=proposal.changes.get("snapshot")
    if not isinstance(snap,dict):return None
    month=snap.get("billing_month")
    if not isinstance(month,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}",month):return None
    try:
        other=date.fromisoformat(month+"-01")
        if other==exclude_month or other>=date.fromisoformat(snap["issued_on"]).replace(day=1):return None
        if not decision.resource_id.startswith(f"{contract.pk}:{month}:"):return None
        suffix=decision.resource_id.split(":")[-1]
        key=uuid.UUID(suffix)
        if key.version!=4 or str(key)!=suffix:return None
        if decision.resource_id!=f"{contract.pk}:{month}:{suffix}":return None
        expected=draft_number(contract.pk,other)
        if invoice.number!=expected or snap.get("number")!=expected:return None
        if invoice.status not in ("draft","issued","part_paid","paid","void"):return None
        subtotal,tax,total=quote(invoice.subtotal,snap.get("tax"),invoice.currency)
        if (invoice.tax,invoice.total)!=(tax,total):return None
        if snap.get("subtotal")!=format(subtotal,".2f") or snap.get("total")!=format(total,".2f"):return None
        if snap.get("currency")!=invoice.currency or snap.get("due_on")!=invoice.due_on.isoformat():return None
        if invoice.status=="draft" and snap.get("issued_on")!=invoice.issued_on.isoformat():return None
        if any(type(snap.get(k)) is not int or snap[k]!=v for k,v in (
                ("contract_id",contract.pk),("branch_id",contract.branch_id),("client_id",contract.client_id))):return None
    except (ValueError,TypeError,KeyError,AttributeError):
        return None
    return decision


def check_duplicate(contract,start,last,number):
    existing=Invoice.objects.filter(contract=contract)
    if existing.exclude(organisation_id=contract.organisation_id,branch_id=contract.branch_id,
            client_id=contract.client_id).exists():
        raise ValueError("Imported invoice scope is inconsistent; reconcile it first.")
    if Invoice.objects.filter(organisation_id=contract.organisation_id,number=number).exists():
        raise ValueError("This deterministic contract-month invoice number already exists.")
    # Bound the number of historical records actually needing reconciliation.
    # A forged or conflicting audit event cannot exempt a legacy invoice.
    overlapping=list(existing.filter(Q(issued_on__range=(start,last))|Q(due_on__range=(start,last))).order_by("pk")[:101])
    if len(overlapping)>100:
        raise ValueError("Overlapping invoice history exceeds the review limit; independently reconcile it.")
    if any(not reviewed_invoice_origin(contract,invoice,exclude_month=start) for invoice in overlapping):
        raise ValueError("Existing invoice dates overlap the billing month. Review the legacy billing records separately.")


def row(event,decision,user,can_hq):
    return {"id":event.pk,"snapshot":event.changes["snapshot"],"reason":event.changes["reason"],
        "requested_at":event.occurred_at.isoformat(),
        "state":"draft_created" if decision and decision.action==CREATED else "rejected" if decision else "pending",
        "decision_note":decision.changes.get("note") if decision else None,
        "invoice":decision.changes.get("invoice_id") if decision else None,
        "can_review":decision is None and can_hq and event.actor_id!=user.pk}


def current_day():
    return timezone.localdate(timezone=GHANA)


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def draft_reviews(request):
    today=current_day()
    d=request.query_params if request.method=="GET" else request.data
    if request.method=="POST" and not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    try:start,last=billing_month(d.get("month"),today)
    except ValueError as exc:raise ValidationError({"month":str(exc)})
    if request.method=="GET":
        qs=contracts(request.user)
        for field in ("organisation","branch"):
            if d.get(field) is not None:qs=qs.filter(**{field+"_id":positive(d.get(field),field)})
        search=d.get("q","").strip()
        if len(search)>100:raise ValidationError({"q":"Search must not exceed 100 characters."})
        if search:qs=qs.filter(Q(contract_number__icontains=search)|Q(title__icontains=search)|Q(client__name__icontains=search))
        marker=AuditEvent.objects.filter(organisation_id=OuterRef("organisation_id"),resource=RESOURCE,
            action="contract_billing_due",resource_id=Concat(Cast(OuterRef("pk"),CharField()),Value(f":{start:%Y-%m}:scheduled"))
        ).annotate(marker_branch=KeyTextTransform("branch_id","changes")).filter(
            marker_branch=Cast(OuterRef("branch_id"),CharField()))
        existing_draft=Invoice.objects.filter(organisation_id=OuterRef("organisation_id"),contract_id=OuterRef("pk"),
            number=Concat(Value("SYS-CI-"),Cast(OuterRef("pk"),CharField()),Value(f"-{start:%Y%m}")))
        qs=qs.annotate(billing_scheduled=Exists(marker),billing_created=Exists(existing_draft))
        scheduled_count=qs.filter(billing_scheduled=True,billing_created=False).count()
        scheduled_only=d.get("scheduled_only","0")
        if scheduled_only not in ("0","1"):raise ValidationError({"scheduled_only":"Choose 0 or 1."})
        choice_qs=qs.filter(billing_scheduled=True,billing_created=False) if scheduled_only=="1" else qs
        choices=list(choice_qs.select_related("client","branch").order_by("contract_number","pk")[:100])
        selected=d.get("contract")
        contract=qs.filter(pk=positive(selected,"contract")).first() if selected is not None else None
        if selected is not None and contract is None:return reply({"detail":"Contract not found."},404)
        results=[];total=0;eligible=None
        if contract:
            events=event_scope(contract,start)
            proposals=events.filter(action=PROPOSE).order_by("-occurred_at","-pk")
            total=proposals.count()
            page=positive(d.get("page","1"),"page",100000)
            items=list(proposals[(page-1)*25:page*25])
            decision_map={}
            for decision in events.filter(action__in=DECISIONS,resource_id__in=[e.resource_id for e in items]):
                if decision.resource_id in decision_map:
                    return reply({"detail":"Conflicting billing decision history; independent reconciliation required."},409)
                decision_map[decision.resource_id]=decision
            try:
                results=[row(e,decision_map.get(e.resource_id),request.user,
                    contract.organisation_id in corporate_orgs(request.user,ROLES)) for e in items]
            except (KeyError,TypeError):
                return reply({"detail":"Malformed billing review history; independent reconciliation required."},409)
            try:
                snap=make_snapshot(contract,start,last,today,"0.00",today,"calendar_days")
                check_duplicate(contract,start,last,snap["number"])
                eligible={"allowed":True,"reason":None,"preview":snap,
                    "scheduled":events.filter(action="contract_billing_due").exists()}
            except ValueError as exc:eligible={"allowed":False,"reason":str(exc)}
        return reply({"contracts":[{"id":x.pk,"number":x.contract_number,"title":x.title,
            "client":x.client.name,"branch":x.branch.name,"monthly_value":format(x.monthly_value,".2f"),
            "currency":x.currency,"scheduled":x.billing_scheduled and not x.billing_created} for x in choices],
            "contract_count":choice_qs.count(),"scheduled_count":scheduled_count,"results":results,
            "total":total,"eligible":eligible,"today":today.isoformat(),
            "notice":"Completed months; partial periods use explicitly approved calendar-day proration. Independently confirm tax-exclusive contract value, tax and legacy coverage. No automatic issuance, email, payment or journal."})
    pk=d.get("contract")
    if type(pk) is not int or not 0<pk<2**63:raise ValidationError({"contract":"Choose a contract."})
    if d.get("coverage_confirmed") is not True:
        raise ValidationError({"coverage_confirmed":"Confirm independent review of legacy billing coverage and tax-exclusive terms."})
    basis=d.get("billing_basis","full_month")
    if not isinstance(basis,str) or basis not in ("full_month","calendar_days"):
        raise ValidationError({"billing_basis":"Choose the reviewed billing basis."})
    reason=text_field(d.get("reason"),"reason",10,700)
    due=day(d.get("due_on"),"due_on")
    try:
        tax=format(parse_money(d.get("tax")),".2f")
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError("Use a canonical UUID v4.")
    except (ValueError,TypeError,AttributeError) as exc:raise ValidationError({"detail":str(exc)})
    with transaction.atomic():
        contract=contracts(request.user).select_for_update(of=("self",)).filter(pk=pk).first()
        if contract is None:return reply({"detail":"Contract not found."},404)
        events=event_scope(contract,start)
        identifier=f"{contract.pk}:{start:%Y-%m}:{key}"
        existing=events.filter(action=PROPOSE,resource_id=identifier).first()
        if existing:
            old=existing.changes.get("snapshot",{})
            if (existing.actor_id!=request.user.pk or old.get("tax")!=tax or
                    old.get("due_on")!=due.isoformat() or old.get("billing_basis","full_month")!=basis or existing.changes.get("reason")!=reason):
                return reply({"detail":"Submission identifier already used."},409)
            decision=events.filter(action__in=DECISIONS,resource_id=identifier).first()
            return reply({**row(existing,decision,request.user,
                contract.organisation_id in corporate_orgs(request.user,ROLES)),"replayed":True})
        prior=list(events.filter(action=PROPOSE).values_list("resource_id",flat=True)[:51])
        if len(prior)>=50:return reply({"detail":"Billing review history requires independent reconciliation."},409)
        decided=set(events.filter(action__in=DECISIONS,resource_id__in=prior).values_list("resource_id",flat=True))
        if set(prior)-decided:return reply({"detail":"An independent billing review is already pending."},409)
        if events.filter(action=CREATED).exists():
            return reply({"detail":"A draft was already created for this billing month."},409)
        try:
            snap=make_snapshot(contract,start,last,today,tax,due,basis)
            check_duplicate(contract,start,last,snap["number"])
        except ValueError as exc:return reply({"detail":str(exc)},409)
        event=AuditEvent.objects.create(organisation_id=contract.organisation_id,actor=request.user,
            resource=RESOURCE,resource_id=identifier,action=PROPOSE,
            changes={"contract_id":contract.pk,"branch_id":contract.branch_id,
                "snapshot":snap,"reason":reason,"coverage_confirmed":True})
        return reply({**row(event,None,request.user,False),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,proposal_id):
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("create_draft","reject"):
        raise ValidationError({"action":"Choose create draft or reject."})
    note=text_field(d.get("note"),"note",10,700)
    if d["action"]=="create_draft" and d.get("coverage_confirmed") is not True:
        raise ValidationError({"coverage_confirmed":"Independently confirm the tax basis and that this billing month was not previously invoiced."})
    hq=corporate_orgs(request.user,ROLES)
    with transaction.atomic():
        event=AuditEvent.objects.filter(pk=proposal_id,resource=RESOURCE,action=PROPOSE,organisation_id__in=hq).first()
        if event is None:return reply({"detail":"Billing proposal not found."},404)
        original=event.changes.get("snapshot")
        pk=event.changes.get("contract_id")
        if not isinstance(original,dict) or type(pk) is not int or not 0<pk<2**63:
            return reply({"detail":"Malformed billing proposal; independent reconciliation required."},409)
        contract=contracts(request.user).select_for_update(of=("self",)).filter(pk=pk,organisation_id=event.organisation_id,
            branch_id=event.changes.get("branch_id")).first()
        if contract is None:return reply({"detail":"Billing proposal scope changed."},404)
        if contract.organisation_id not in corporate_orgs(request.user,ROLES) or event.actor_id==request.user.pk:
            return reply({"detail":"A different head-office finance reviewer is required."},403)
        # Reject stale proposals even if their billing month is no longer in the current 12-month window.
        events=AuditEvent.objects.filter(organisation_id=contract.organisation_id,resource=RESOURCE,
            resource_id=event.resource_id,changes__contract_id=contract.pk,changes__branch_id=contract.branch_id)
        previous=list(events.filter(action__in=DECISIONS)[:2])
        target=CREATED if d["action"]=="create_draft" else REJECTED
        if previous:
            if len(previous)==1 and previous[0].action==target and previous[0].actor_id==request.user.pk and previous[0].changes.get("note")==note:
                return reply({**row(event,previous[0],request.user,True),"replayed":True})
            return reply({"detail":"Billing proposal already decided or inconsistent."},409)
        invoice=None
        if target==CREATED:
            author=get_user_model().objects.filter(pk=event.actor_id,is_active=True).first()
            if author is None or not contracts(author).filter(pk=contract.pk).exists():
                return reply({"detail":"Original requester no longer has finance authority."},409)
            try:
                today=current_day();start,last=billing_month(original.get("billing_month"),today)
                due=day(original.get("due_on"),"due_on")
                snap=make_snapshot(contract,start,last,today,original.get("tax"),due,original.get("billing_basis","full_month"))
                if snap!=original:raise ValueError("Billing terms or proposed issue day changed. Reject and prepare a fresh proposal.")
                if not event.resource_id.startswith(f"{contract.pk}:{start:%Y-%m}:"):
                    raise ValueError("Billing proposal identity is inconsistent.")
                if event_scope(contract,start).filter(action=CREATED).exists():
                    raise ValueError("A draft already exists in the reviewed billing history.")
                check_duplicate(contract,start,last,snap["number"])
            except ValueError as exc:return reply({"detail":str(exc)},409)
            invoice=Invoice(organisation_id=contract.organisation_id,branch_id=contract.branch_id,
                client_id=contract.client_id,contract=contract,number=snap["number"],issued_on=today,
                due_on=due,currency=snap["currency"],subtotal=Decimal(snap["subtotal"]),
                tax=Decimal(snap["tax"]),total=Decimal(snap["total"]),status="draft")
            try:
                with transaction.atomic():
                    validate(invoice);invoice.save()
            except IntegrityError:return reply({"detail":"Conflicting invoice creation; refresh and reconcile."},409)
        decision=AuditEvent.objects.create(organisation_id=contract.organisation_id,actor=request.user,
            resource=RESOURCE,resource_id=event.resource_id,action=target,
            changes={"contract_id":contract.pk,"branch_id":contract.branch_id,"proposal_id":event.pk,
                "note":note,"invoice_id":invoice.pk if invoice else None,"issued":False,"posted":False,
                "coverage_confirmed":target==CREATED})
        return reply({**row(event,decision,request.user,True),"replayed":False},201 if invoice else 200)
