"""Scoped customer invoice credit proposals. No invoice, payment or ledger mutation."""
from decimal import Decimal
import hashlib
import json
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F,Q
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
from .receivable_reminder_views import invoices,scoped,invalid_amounts_or_reversals

HQ={"admin","executive","finance"}
RESERVED=("reviewed","pending")
HISTORY_LIMIT=1000
RESOURCE="CustomerCreditProposal"
PROPOSED="customer_credit_proposed"
REVIEWED="customer_credit_reviewed"
WITHDRAWN="customer_credit_withdrawn"
SOURCE_KEYS=("invoice_number","subtotal","tax","total","currency","issued_on","due_on","client","contract")


def proposals(user):
    return CustomerCreditProposal.objects.filter(invoice_id__in=invoices(user).values("pk"),
        organisation_id=F("invoice__organisation_id"),branch_id=F("invoice__branch_id"))


def snapshot(invoice):
    payments=Payment.objects.filter(invoice=invoice)
    if payments.exclude(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id).exists():
        raise ValueError("Inconsistent payment scope. Reconcile imported records first.")
    if invalid_amounts_or_reversals(payments).exists():
        raise ValueError("Receipt history requires finance reconciliation, including independently posted reversals.")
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


def proposal_digest(item):
    """Bind immutable proposal fields to the historical audit events."""
    payload={"id":item.pk,"organisation":item.organisation_id,"branch":item.branch_id,
        "invoice":item.invoice_id,"submission_id":str(item.submission_id),"requested_by":item.requested_by_id,
        "requested_at":item.requested_at.isoformat(),"subtotal":format(item.subtotal,".2f"),
        "tax":format(item.tax,".2f"),"total":format(item.total,".2f"),
        "reason":item.reason,"snapshot":item.snapshot}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False,
        allow_nan=False).encode()).hexdigest()


def event_data(item):
    return {"branch_id":item.branch_id,"invoice_id":item.invoice_id,"posted":False,
        "proposal_sha256":proposal_digest(item)}


def history(item,events):
    """Validate origin and all decisions, including terminal released rows.

    Audit digests detect inconsistent records, not privileged database forgery.
    Older unbound histories require explicit finance reconciliation.
    """
    error="Credit proposal or decision history requires independent finance reconciliation."
    try:
        snap=item.snapshot
        if (not isinstance(snap,dict) or not item.requested_by_id or item.submission_id.version!=4 or
                not isinstance(item.reason,str) or not 10<=len(item.reason.strip())<=700 or
                item.state not in ("pending","reviewed","rejected","withdrawn") or
                type(snap.get("payment_count")) is not int or not 0<=snap["payment_count"]<=10000 or
                not isinstance(snap.get("payments_sha256"),str) or len(snap["payments_sha256"])!=64 or
                any(c not in "0123456789abcdef" for c in snap["payments_sha256"])):
            raise ValueError(error)
        subtotal,tax,total,paid=(parse_money(snap[key]) for key in ("subtotal","tax","total","paid"))
        recorded_balance(subtotal,tax,total,paid)
        if credit_capacity(subtotal,tax,paid,Decimal("0"),Decimal("0"),item.subtotal,item.tax)!=item.total:
            raise ValueError(error)
        if any(key not in snap for key in SOURCE_KEYS):raise ValueError(error)
        expected=event_data(item);by_action={}
        for event in events:
            c=event.changes
            if (event.organisation_id!=item.organisation_id or event.resource!=RESOURCE or
                    event.resource_id!=str(item.pk) or event.action not in (PROPOSED,REVIEWED,WITHDRAWN) or
                    event.action in by_action or not isinstance(c,dict) or not event.actor_id or
                    type(c.get("invoice_id")) is not int or type(c.get("branch_id")) is not int or
                    c.get("invoice_id")!=expected["invoice_id"] or c.get("branch_id")!=expected["branch_id"] or
                    c.get("posted") is not False or c.get("proposal_sha256")!=expected["proposal_sha256"]):
                raise ValueError(error)
            by_action[event.action]=event
        origin=by_action.get(PROPOSED)
        if (origin is None or origin.actor_id!=item.requested_by_id or origin.occurred_at<item.requested_at or
                origin.changes.get("total")!=format(item.total,".2f") or origin.changes.get("currency")!=snap["currency"]):
            raise ValueError(error)
        review=by_action.get(REVIEWED);withdrawal=by_action.get(WITHDRAWN)
        if item.state=="pending":
            if review or withdrawal or item.reviewed_by_id or item.reviewed_at or item.review_note:
                raise ValueError(error)
        else:
            if (review is None or not item.reviewed_by_id or not item.reviewed_at or
                    item.reviewed_by_id==item.requested_by_id or review.actor_id!=item.reviewed_by_id or
                    not isinstance(item.review_note,str) or not 10<=len(item.review_note.strip())<=700 or
                    review.changes.get("note")!=item.review_note or
                    review.changes.get("state")!=("rejected" if item.state=="rejected" else "reviewed") or
                    item.reviewed_at<item.requested_at or review.occurred_at<item.reviewed_at or
                    review.occurred_at<origin.occurred_at):
                raise ValueError(error)
            if item.state=="withdrawn":
                if (withdrawal is None or withdrawal.actor_id in (item.requested_by_id,item.reviewed_by_id) or
                        withdrawal.occurred_at<review.occurred_at or
                        not isinstance(withdrawal.changes.get("note"),str) or
                        not 10<=len(withdrawal.changes["note"].strip())<=700 or
                        withdrawal.changes.get("total")!=format(item.total,".2f")):
                    raise ValueError(error)
            elif withdrawal:raise ValueError(error)
        return withdrawal
    except (ValueError,TypeError,AttributeError,KeyError,ArithmeticError):
        raise ValueError(error) from None


def item_history(item):
    events=list(AuditEvent.objects.filter(resource=RESOURCE,resource_id=str(item.pk)).order_by("occurred_at","pk")[:4])
    return history(item,events)


def reservation_totals(invoice,snap,exclude=None):
    """One authoritative reservation check for credit, receipt and statement paths."""
    items=list(CustomerCreditProposal.objects.filter(invoice=invoice).order_by("pk")[:HISTORY_LIMIT+1])
    if len(items)>HISTORY_LIMIT:
        raise ValueError("Credit history exceeds the reconciliation limit.")
    keys={str(item.pk) for item in items}
    events=list(AuditEvent.objects.filter(resource=RESOURCE).filter(
        Q(resource_id__in=keys)|Q(changes__invoice_id=invoice.pk)).order_by("occurred_at","pk")[:3*HISTORY_LIMIT+1])
    if len(events)>3*HISTORY_LIMIT:
        raise ValueError("Credit audit history exceeds the reconciliation limit.")
    grouped={key:[] for key in keys}
    for event in events:
        if event.resource_id not in grouped:
            raise ValueError("Orphan credit audit record requires reconciliation.")
        grouped[event.resource_id].append(event)
    subtotal=Decimal("0.00");tax=Decimal("0.00");count=0
    for item in items:
        if item.organisation_id!=invoice.organisation_id or item.branch_id!=invoice.branch_id:
            raise ValueError("Credit reservation scope inconsistent. Independent finance reconciliation required.")
        history(item,grouped[str(item.pk)])
        if item.state not in RESERVED:continue
        if any(item.snapshot.get(key)!=snap.get(key) for key in SOURCE_KEYS):
            raise ValueError("Original invoice facts changed. Reconcile reserved credit before posting.")
        if exclude==item.pk:continue
        credit_capacity(invoice.subtotal,invoice.tax,Decimal(snap["paid"]),subtotal,tax,item.subtotal,item.tax)
        subtotal+=item.subtotal;tax+=item.tax;count+=1
    return subtotal,tax,count


def capacity(invoice,snap,subtotal,tax,exclude=None):
    reserved_subtotal,reserved_tax,_=reservation_totals(invoice,snap,exclude)
    return credit_capacity(invoice.subtotal,invoice.tax,Decimal(snap["paid"]),
        reserved_subtotal,reserved_tax,subtotal,tax)


def row(item,user,hq_orgs=None):
    if hq_orgs is None:hq_orgs=corporate_orgs(user,HQ)
    withdrawal=None;valid=True
    try:
        event=item_history(item)
        if event:withdrawal={"note":event.changes["note"],"occurred_at":event.occurred_at.isoformat()}
    except ValueError:valid=False
    snap=item.snapshot if isinstance(item.snapshot,dict) else {}
    return {"id":item.pk,"invoice":item.invoice_id,"invoice_number":snap.get("invoice_number"),
        "client":item.invoice.client.name,"branch":item.branch.name,"currency":snap.get("currency"),
        "subtotal":format(item.subtotal,".2f"),"tax":format(item.tax,".2f"),"total":format(item.total,".2f"),
        "reason":item.reason,"state":item.state if valid else "reconcile","snapshot":snap,"review_note":item.review_note,
        "requested_at":item.requested_at.isoformat(),"reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review":valid and item.state=="pending" and user.pk!=item.requested_by_id and item.organisation_id in hq_orgs,
        "can_withdraw":valid and item.state=="reviewed" and user.pk not in (item.requested_by_id,item.reviewed_by_id) and item.organisation_id in hq_orgs,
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
            try:item_history(old)
            except ValueError as exc:return reply({"detail":str(exc)},409)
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
            resource_id=str(item.pk),action=PROPOSED,changes={**event_data(item),
                "total":format(total,".2f"),"currency":invoice.currency})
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
        try:validated_withdrawal=item_history(item)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        if d["action"]=="withdraw":
            if request.user.pk==item.reviewed_by_id:
                return reply({"detail":"A different head-office finance reviewer must release a reviewed reservation."},403)
            if item.state=="withdrawn":
                prior=validated_withdrawal
                if prior and prior.actor_id==request.user.pk and prior.changes.get("note")==note:return reply({**row(item,request.user),"replayed":True})
                return reply({"detail":"Reservation already released."},409)
            if item.state!="reviewed":
                return reply({"detail":"Only a reviewed, unposted credit reservation can be withdrawn."},409)
            # The proposal remains immutable apart from its terminal state.
            # Preserve the original reviewer, timestamp, note and snapshot.
            item.state="withdrawn"
            item.save(update_fields=["state"])
            AuditEvent.objects.create(actor=request.user,organisation_id=invoice.organisation_id,
                resource="CustomerCreditProposal",resource_id=str(item.pk),action=WITHDRAWN,
                changes={**event_data(item),"note":note,"total":format(item.total,".2f")})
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
            resource_id=str(item.pk),action=REVIEWED,changes={**event_data(item),
                "state":item.state,"note":note})
        return reply(row(item,request.user))
