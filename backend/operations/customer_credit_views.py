"""Scoped customer invoice credit proposals. No invoice, payment or ledger mutation."""
from decimal import Decimal
import hashlib
import json
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F,Sum
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import corporate_orgs
from .control_room_reporting_views import positive,reply
from .customer_credit_math import credit_capacity,parse_money
from .receivable_math import exact_money,recorded_balance
from .ledger_views import text_field
from .models import AuditEvent,CustomerCreditProposal,Payment
from .receivable_reminder_views import invoices,scoped

HQ={"admin","executive","finance"}
RESERVED=("reviewed","pending")


def proposals(user):
    return CustomerCreditProposal.objects.filter(invoice_id__in=invoices(user).values("pk"),
        organisation_id=F("invoice__organisation_id"),branch_id=F("invoice__branch_id"))


def snapshot(invoice):
    payments=Payment.objects.filter(invoice=invoice)
    if payments.exclude(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id).exists():
        raise ValueError("Inconsistent payment scope. Reconcile imported records first.")
    if payments.filter(reversed_at__isnull=False).exclude(receivable_action__invoice=invoice,
            receivable_action__kind="receipt",receivable_action__state="posted",
            receivable_action__reversal_actions__invoice=invoice,
            receivable_action__reversal_actions__kind="reverse_receipt",
            receivable_action__reversal_actions__state="posted").exists():
        raise ValueError("Reversed receipt lacks its independently posted correction.")
    records=list(payments.order_by("pk").values_list("pk","amount","received_on","reversed_at")[:10001])
    if len(records)>10000 or any(not exact_money(amount) or amount<=0 for _,amount,_,_ in records):
        raise ValueError("Payment history requires independent finance reconciliation.")
    paid=sum((amount for _,amount,_,reversed_at in records if reversed_at is None),Decimal("0.00"))
    recorded_balance(invoice.subtotal,invoice.tax,invoice.total,paid)
    data={"invoice_number":invoice.number,"subtotal":format(invoice.subtotal,".2f"),
        "tax":format(invoice.tax,".2f"),"total":format(invoice.total,".2f"),"currency":invoice.currency,
        "issued_on":invoice.issued_on.isoformat(),"due_on":invoice.due_on.isoformat(),"status":invoice.status,
        "client":invoice.client_id,"contract":invoice.contract_id,"paid":format(paid,".2f"),
        "payment_count":len(records)}
    data["payments_sha256"]=hashlib.sha256(json.dumps([[pk,format(amount,".2f"),day.isoformat(),reversed_at.isoformat() if reversed_at else None] for pk,amount,day,reversed_at in records],
        separators=(",",":")).encode()).hexdigest()
    return data


def capacity(invoice,snap,subtotal,tax,exclude=None):
    qs=CustomerCreditProposal.objects.filter(invoice=invoice,state__in=RESERVED)
    if exclude is not None:qs=qs.exclude(pk=exclude)
    if qs.exclude(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id).exists():
        raise ValueError("Credit reservation scope inconsistent. Independent finance reconciliation required.")
    totals=qs.aggregate(subtotal=Sum("subtotal"),tax=Sum("tax"))
    return credit_capacity(invoice.subtotal,invoice.tax,Decimal(snap["paid"]),
        totals["subtotal"] or Decimal("0.00"),totals["tax"] or Decimal("0.00"),subtotal,tax)


def row(item,user,hq_orgs=None):
    if hq_orgs is None:hq_orgs=corporate_orgs(user,HQ)
    withdrawal=None
    if item.state=="withdrawn":
        event=AuditEvent.objects.filter(organisation_id=item.organisation_id,resource="CustomerCreditProposal",
            resource_id=str(item.pk),action="customer_credit_withdrawn").first()
        if event:withdrawal={"note":event.changes.get("note"),"occurred_at":event.occurred_at.isoformat()}
    return {"id":item.pk,"invoice":item.invoice_id,"invoice_number":item.snapshot.get("invoice_number"),
        "client":item.invoice.client.name,"branch":item.branch.name,"currency":item.snapshot.get("currency"),
        "subtotal":format(item.subtotal,".2f"),"tax":format(item.tax,".2f"),"total":format(item.total,".2f"),
        "reason":item.reason,"state":item.state,"snapshot":item.snapshot,"review_note":item.review_note,
        "requested_at":item.requested_at.isoformat(),"reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review":item.state=="pending" and user.pk!=item.requested_by_id and item.organisation_id in hq_orgs,
        "can_withdraw":item.state=="reviewed" and user.pk not in (item.requested_by_id,item.reviewed_by_id) and item.organisation_id in hq_orgs,
        "withdrawal":withdrawal,"posted":False}


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def credit_proposals(request):
    if request.method=="GET":
        selected=scoped(invoices(request.user),request)
        qs=proposals(request.user).filter(invoice_id__in=selected.values("pk")).select_related("invoice__client","branch")
        page=positive(request.query_params.get("page","1"),"page",100000)
        raw=request.query_params.get("invoice")
        if raw is not None:qs=qs.filter(invoice_id=positive(raw,"invoice"))
        hq_orgs=corporate_orgs(request.user,HQ)
        return reply({"results":[row(x,request.user,hq_orgs) for x in qs.order_by("-requested_at","-pk")[(page-1)*25:page*25]],"total":qs.count(),
            "invoices":[{"id":i.pk,"number":i.number,"client":i.client.name,"branch":i.branch.name,
                "currency":i.currency,"total":format(i.total,".2f")} for i in selected.filter(status__in=("issued","part_paid"),
                    branch__status="active").select_related("client","branch").order_by("-issued_on","-pk")[:100]],
            "notice":"Internal credit proposals only. Reviewed is not issued or posted. Original invoices, payments and journal entries are unchanged."})
    d=request.data
    if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    pk=d.get("invoice")
    if type(pk) is not int or not 0<pk<2**63:raise ValidationError({"invoice":"Choose an invoice."})
    try:
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError("Use canonical UUID v4.")
        subtotal,tax=parse_money(d.get("subtotal")),parse_money(d.get("tax"))
    except (ValueError,TypeError,AttributeError) as exc:raise ValidationError({"detail":str(exc)})
    reason=text_field(d.get("reason"),"reason",10,700)
    with transaction.atomic():
        invoice=invoices(request.user).select_for_update(of=("self",)).filter(pk=pk).first()
        if invoice is None:return reply({"detail":"Invoice not found."},404)
        old=proposals(request.user).filter(invoice=invoice,submission_id=key).first()
        if old:
            if old.requested_by_id!=request.user.pk or old.subtotal!=subtotal or old.tax!=tax or old.reason!=reason:
                return reply({"detail":"Submission identifier already used."},409)
            return reply({**row(old,request.user),"replayed":True})
        if invoice.status not in ("issued","part_paid") or invoice.branch.status!="active":
            return reply({"detail":"Only issued unpaid or part-paid invoices are eligible."},409)
        if CustomerCreditProposal.objects.filter(invoice=invoice,state="pending").exists():
            return reply({"detail":"An independent review is already pending."},409)
        try:
            snap=snapshot(invoice)
            total=capacity(invoice,snap,subtotal,tax)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        item=CustomerCreditProposal.objects.create(invoice=invoice,organisation_id=invoice.organisation_id,branch_id=invoice.branch_id,
            submission_id=key,snapshot=snap,subtotal=subtotal,tax=tax,total=total,reason=reason,requested_by=request.user)
        AuditEvent.objects.create(actor=request.user,organisation_id=invoice.organisation_id,resource="CustomerCreditProposal",
            resource_id=str(item.pk),action="customer_credit_proposed",changes={"branch_id":invoice.branch_id,"invoice_id":invoice.pk,
                "total":format(total,".2f"),"currency":invoice.currency,"posted":False})
        return reply({**row(item,request.user),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,proposal_id):
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("review","reject","withdraw"):
        raise ValidationError({"action":"Choose review, reject or withdraw."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        invoice_id=proposals(request.user).filter(pk=proposal_id).values_list("invoice_id",flat=True).first()
        invoice=invoices(request.user).select_for_update(of=("self",)).filter(pk=invoice_id).first()
        if invoice is None:return reply({"detail":"Proposal not found."},404)
        item=proposals(request.user).select_for_update(of=("self",)).filter(pk=proposal_id,invoice=invoice).first()
        if item is None:return reply({"detail":"Proposal not found."},404)
        if request.user.pk==item.requested_by_id or invoice.organisation_id not in corporate_orgs(request.user,HQ):
            return reply({"detail":"Independent head-office finance reviewer required."},403)
        if d["action"]=="withdraw":
            if request.user.pk==item.reviewed_by_id:
                return reply({"detail":"A different head-office finance reviewer must release a reviewed reservation."},403)
            if item.state=="withdrawn":
                prior=AuditEvent.objects.filter(organisation_id=item.organisation_id,resource="CustomerCreditProposal",
                    resource_id=str(item.pk),action="customer_credit_withdrawn",actor=request.user).first()
                if prior and prior.changes.get("note")==note:return reply({**row(item,request.user),"replayed":True})
                return reply({"detail":"Reservation already released."},409)
            if item.state!="reviewed":
                return reply({"detail":"Only a reviewed, unposted credit reservation can be withdrawn."},409)
            # The proposal remains immutable apart from its terminal state.
            # Preserve the original reviewer, timestamp, note and snapshot.
            item.state="withdrawn"
            item.save(update_fields=["state"])
            AuditEvent.objects.create(actor=request.user,organisation_id=invoice.organisation_id,
                resource="CustomerCreditProposal",resource_id=str(item.pk),action="customer_credit_withdrawn",
                changes={"branch_id":invoice.branch_id,"invoice_id":invoice.pk,"note":note,
                    "total":format(item.total,".2f"),"posted":False})
            return reply({**row(item,request.user),"replayed":False})
        if item.state!="pending":return reply({"detail":"Proposal already reviewed."},409)
        if d["action"]=="review":
            author=get_user_model().objects.filter(pk=item.requested_by_id,is_active=True).first()
            if author is None or not invoices(author).filter(pk=invoice.pk).exists():
                return reply({"detail":"Original requester no longer has finance authority. Reject and prepare a fresh proposal."},409)
            try:
                current=snapshot(invoice)
                if current!=item.snapshot or invoice.status not in ("issued","part_paid") or invoice.branch.status!="active":
                    raise ValueError("Invoice or recorded payments changed. Reject and create a fresh proposal.")
                if capacity(invoice,current,item.subtotal,item.tax,exclude=item.pk)!=item.total:
                    raise ValueError("Proposal arithmetic changed.")
            except ValueError as exc:return reply({"detail":str(exc)},409)
            item.state="reviewed"
        else:item.state="rejected"
        item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_note=note
        item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        AuditEvent.objects.create(actor=request.user,organisation_id=invoice.organisation_id,resource="CustomerCreditProposal",
            resource_id=str(item.pk),action="customer_credit_reviewed",changes={"branch_id":invoice.branch_id,"invoice_id":invoice.pk,
                "state":item.state,"note":note,"posted":False})
        return reply(row(item,request.user))
