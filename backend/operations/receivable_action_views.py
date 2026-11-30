"""Customer invoice accruals and externally evidenced receipts, with separate approval.

Only source-linked invoices can use these workflows. No bank API calls or tax
rate assumptions. Every posting/reversal is an atomic period+invoice operation.
"""
from decimal import Decimal
import uuid
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction,IntegrityError
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import corporate_orgs
from .control_room_reporting_views import day,positive,reply
from .contract_invoice_draft_views import current_day,RESOURCE,PROPOSE,CREATED
from .customer_credit_views import snapshot,RESERVED
from .customer_credit_math import parse_money
from .ledger_views import text_field,validate,audit
from .receivable_posting_math import issue_lines,receipt_lines,reverse_lines,money,ZERO
from .receivable_reminder_views import invoices,scoped,ROLES
from . import models

KINDS=("issue","receipt","reverse_receipt","reverse_issue")


def ident(value):
    if type(value) is not int or not 0<value<2**63:raise ValueError("Select a valid identifier.")
    return value


def normalized(data):
    kind=data.get("kind")
    if not isinstance(kind,str) or kind not in KINDS:raise ValueError("Choose a receivable operation.")
    payload={"kind":kind,"reference":text_field(data.get("reference"),"reference",6,100),
             "reason":text_field(data.get("reason"),"reason",10,700)}
    if kind=="issue":
        payload.update(ar=ident(data.get("ar")),revenue=ident(data.get("revenue")),
                       tax_account=ident(data["tax_account"]) if data.get("tax_account") is not None else None)
    elif kind=="receipt":
        payload.update(cash=ident(data.get("cash")),amount=format(parse_money(data.get("amount")),".2f"),
                       received_on=day(data.get("received_on"),"received_on").isoformat())
    else:payload["source"]=ident(data.get("source"))
    return payload


def verified_draft(invoice):
    events=list(models.AuditEvent.objects.filter(organisation_id=invoice.organisation_id,resource=RESOURCE,
        action=CREATED,changes__invoice_id=invoice.pk,changes__contract_id=invoice.contract_id,
        changes__branch_id=invoice.branch_id)[:2])
    if len(events)!=1:raise ValueError("Only a reviewed contract invoice draft may enter this posting workflow.")
    event=events[0]
    proposal=models.AuditEvent.objects.filter(pk=event.changes.get("proposal_id"),organisation_id=invoice.organisation_id,
        resource=RESOURCE,action=PROPOSE,resource_id=event.resource_id).first()
    snap=proposal.changes.get("snapshot") if proposal else None
    if not isinstance(snap,dict) or any(snap.get(k)!=v for k,v in {
        "contract_id":invoice.contract_id,"branch_id":invoice.branch_id,"client_id":invoice.client_id,
        "number":invoice.number,"currency":invoice.currency,"subtotal":format(invoice.subtotal,".2f"),
        "tax":format(invoice.tax,".2f"),"total":format(invoice.total,".2f"),
        "issued_on":invoice.issued_on.isoformat(),"due_on":invoice.due_on.isoformat()}.items()):
        raise ValueError("Invoice no longer matches its approved draft; finance reconciliation required.")
    return event


def source_lines(source,invoice,kind):
    if (source.invoice_id!=invoice.pk or source.kind!=kind or source.state!="posted" or
        source.journal_id is None or source.journal.status!="posted" or
        source.journal.organisation_id!=invoice.organisation_id or source.journal.branch_id!=invoice.branch_id or
        source.journal.reference!=f"SYS-AR-{source.pk}" or
        source.journal.period.organisation_id!=invoice.organisation_id or source.journal.period.month!=source.journal.entry_date.replace(day=1) or
        source.journal.posted_by_id!=source.reviewed_by_id or not source.journal.posted_at or
        source.reversal_actions.filter(state="posted").exists()):
        raise ValueError("Source is not an unreversed posted movement for this invoice.")
    actual=list(source.journal.lines.order_by("line_number").values_list("account_id","debit","credit"))
    if [[pk,format(d,".2f"),format(c,".2f")] for pk,d,c in actual]!=source.snapshot.get("lines"):
        raise ValueError("Source journal differs from its reviewed accounting lines.")
    reverse_lines(actual)
    return actual


def check_accounts(invoice,lines,types=None):
    qs=models.LedgerAccount.objects.filter(organisation_id=invoice.organisation_id,pk__in=[pk for pk,_,_ in lines])
    found={a.pk:a for a in qs}
    if any(pk not in found or not found[pk].active or not found[pk].posting_allowed for pk,_,_ in lines):
        raise ValueError("Select active posting accounts belonging to this company.")
    if types and any(found[pk].type!=kind for pk,kind in types.items()):
        raise ValueError("Ledger account type is inconsistent with the selected accounting role.")


def build_plan(invoice,payload):
    today=current_day();kind=payload["kind"]
    if invoice.currency!="GHS" or invoice.branch.status!="active":
        raise ValueError("Only Ghana cedi invoices in active branches are supported.")
    snap=snapshot(invoice)
    paid=Decimal(snap["paid"]);outstanding=invoice.total-paid
    issue=models.ReceivableAction.objects.filter(invoice=invoice,kind="issue",state="posted").select_related("journal").first()
    reserves=models.CustomerCreditProposal.objects.filter(invoice=invoice,state__in=RESERVED)
    reserved=reserves.aggregate(total=Sum("total"))["total"] or ZERO
    money(reserved)
    if reserves.exclude(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id).exists() or reserved>outstanding:
        raise ValueError("Credit reservations require finance reconciliation.")
    source=None
    if kind=="issue":
        if invoice.status!="draft" or issue or invoice.payments.exists() or reserves.exists():
            raise ValueError("Only an unpaid, unposted reviewed draft can be issued.")
        verified_draft(invoice)
        if invoice.due_on<today:raise ValueError("Draft due date has passed; prepare a fresh approved draft.")
        lines=issue_lines(payload["ar"],payload["revenue"],payload["tax_account"],invoice.subtotal,invoice.tax)
        types={payload["ar"]:"asset",payload["revenue"]:"revenue"}
        if invoice.tax:types[payload["tax_account"]]="liability"
        check_accounts(invoice,lines,types)
    else:
        if issue is None or invoice.status not in ("issued","part_paid","paid"):
            raise ValueError("Invoice must have an independently posted source accrual.")
        issue_rows=source_lines(issue,invoice,"issue")
        if issue_rows!=issue_lines(issue.payload["ar"],issue.payload["revenue"],issue.payload["tax_account"],invoice.subtotal,invoice.tax):
            raise ValueError("Issued invoice amounts no longer match the source accrual.")
        expected_status="issued" if paid==ZERO else "paid" if paid==invoice.total else "part_paid"
        if invoice.status!=expected_status:
            raise ValueError("Invoice status does not match its recorded receipt balance.")
        # Imported legacy receipts must never be silently mixed with source GL.
        if invoice.payments.exclude(receivable_action__invoice=invoice,receivable_action__kind="receipt",
                receivable_action__state="posted").exists():
            raise ValueError("Receipt history contains an unlinked payment; reconcile before posting.")
        ar=issue_rows[0][0]
        if kind=="receipt":
            if invoice.status=="paid":raise ValueError("Invoice is fully paid.")
            amount=Decimal(payload["amount"]);received=day(payload["received_on"],"received_on")
            if not invoice.issued_on<=received<=today:raise ValueError("Receipt date must be within the issued invoice history.")
            if models.Payment.objects.filter(organisation_id=invoice.organisation_id,reference=payload["reference"]).exists():
                raise ValueError("Receipt reference already exists; reconcile before posting.")
            lines=receipt_lines(ar,payload["cash"],amount,outstanding-reserved)
            check_accounts(invoice,lines,{ar:"asset",payload["cash"]:"asset"})
        else:
            source=models.ReceivableAction.objects.filter(pk=payload["source"],invoice=invoice).select_related("journal","payment").first()
            expected="receipt" if kind=="reverse_receipt" else "issue"
            if source is None:raise ValueError("Source movement not found.")
            lines=reverse_lines(source_lines(source,invoice,expected))
            if kind=="reverse_receipt":
                if (source.payment is None or source.payment.invoice_id!=invoice.pk or source.payment.reversed_at is not None or
                        source.payment.organisation_id!=invoice.organisation_id or source.payment.branch_id!=invoice.branch_id or
                        source.payment.amount!=Decimal(source.payload["amount"]) or source.payment.amount>paid):
                    raise ValueError("Source payment is missing, inconsistent or already reversed.")
            elif paid or reserves.exists():
                raise ValueError("Reverse every outstanding receipt and resolve credit reservations before voiding the invoice.")
            check_accounts(invoice,lines)
    return {**snap,"posting_date":today.isoformat(),"reserved":format(reserved,".2f"),
            "lines":[[pk,format(d,".2f"),format(c,".2f")] for pk,d,c in lines],
            "source":source.pk if source else None},lines,source


def row(action,user,hq):
    return {"id":action.pk,"invoice":action.invoice_id,"kind":action.kind,"state":action.state,
        "payload":action.payload,"snapshot":action.snapshot,"journal":action.journal_id,
        "payment":action.payment_id,"review_note":action.review_note,
        "can_review":action.state=="pending" and action.requested_by_id!=user.pk and action.invoice.organisation_id in hq}


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def actions(request):
    hq=corporate_orgs(request.user,ROLES)
    if request.method=="GET":
        visible=scoped(invoices(request.user),request)
        selected=request.query_params.get("invoice")
        if selected is not None:visible=visible.filter(pk=positive(selected,"invoice"))
        choices=list(visible.filter(status__in=("draft","issued","part_paid","paid","void")).order_by("-issued_on","-pk")[:100])
        qs=models.ReceivableAction.objects.filter(invoice_id__in=visible.values("pk")).select_related("invoice")
        page=positive(request.query_params.get("page","1"),"page",100000)
        org=request.query_params.get("organisation")
        accounts=[]
        if org is not None and invoices(request.user).filter(organisation_id=positive(org,"organisation")).exists():
            accounts=list(models.LedgerAccount.objects.filter(organisation_id=int(org),active=True,posting_allowed=True,
                type__in=("asset","revenue","liability")).order_by("code").values("id","code","name","type")[:400])
        return reply({"enabled":settings.IC_RECEIVABLE_POSTING_ENABLED,"total":qs.count(),
            "results":[row(x,request.user,hq) for x in qs.order_by("-pk")[(page-1)*25:page*25]],
            "invoices":[{"id":x.pk,"number":x.number,"status":x.status,"total":format(x.total,".2f"),"tax":format(x.tax,".2f")} for x in choices],
            "accounts":accounts})
    if not settings.IC_RECEIVABLE_POSTING_ENABLED:return reply({"detail":"Receivable posting is not yet enabled."},409)
    d=request.data
    if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    try:
        pk=ident(d.get("invoice"));payload=normalized(d)
        key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d.get("submission_id"):raise ValueError("Use canonical UUID v4.")
        if d.get("evidence_confirmed") is not True:raise ValueError("Confirm external billing or receipt evidence.")
    except (ValueError,TypeError) as exc:raise ValidationError({"detail":str(exc)})
    with transaction.atomic():
        invoice=invoices(request.user).select_for_update(of=("self",)).filter(pk=pk).first()
        if invoice is None:return reply({"detail":"Invoice not found."},404)
        old=models.ReceivableAction.objects.filter(invoice=invoice,submission_id=key).first()
        if old:
            if old.requested_by_id!=request.user.pk or old.payload!=payload:return reply({"detail":"Submission identifier already used."},409)
            return reply({**row(old,request.user,hq),"replayed":True})
        if models.ReceivableAction.objects.filter(invoice=invoice,state="pending").exists():
            return reply({"detail":"An independent posting review is already pending."},409)
        try:plan,_,source=build_plan(invoice,payload)
        except ValueError as exc:return reply({"detail":str(exc)},409)
        action=models.ReceivableAction.objects.create(invoice=invoice,kind=payload["kind"],submission_id=key,
            payload=payload,snapshot=plan,requested_by=request.user,reversal_of=source)
        audit(invoice.organisation_id,request.user,"propose","ReceivableAction",action.pk,
            {"invoice_id":invoice.pk,"kind":action.kind,"branch_id":invoice.branch_id})
        return reply({**row(action,request.user,hq),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,pk):
    if not settings.IC_RECEIVABLE_POSTING_ENABLED:return reply({"detail":"Receivable posting is not yet enabled."},409)
    d=request.data
    if not isinstance(d,dict) or d.get("action") not in ("post","reject"):
        raise ValidationError({"action":"Choose post or reject."})
    note=text_field(d.get("note"),"note",10,700)
    if d["action"]=="post" and d.get("evidence_confirmed") is not True:
        raise ValidationError({"evidence_confirmed":"Independently confirm evidence and ledger accounts."})
    hq=corporate_orgs(request.user,ROLES)
    with transaction.atomic():
        candidate=models.ReceivableAction.objects.filter(pk=pk,invoice__organisation_id__in=hq).select_related("invoice").first()
        if candidate is None:return reply({"detail":"Posting request not found."},404)
        # Period -> invoice -> action. Period locking coordinates with GL closing.
        period=None
        today=current_day()
        if d["action"]=="post":
            period=models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=candidate.invoice.organisation_id,month=today.replace(day=1)).first()
        invoice=invoices(request.user).select_for_update(of=("self",)).filter(pk=candidate.invoice_id).first()
        if invoice is None:return reply({"detail":"Invoice not found."},404)
        item=models.ReceivableAction.objects.select_for_update(of=("self",)).filter(pk=pk,invoice=invoice).first()
        if item is None:return reply({"detail":"Posting request not found."},404)
        if item.requested_by_id==request.user.pk or invoice.organisation_id not in corporate_orgs(request.user,ROLES):
            return reply({"detail":"Independent head-office finance reviewer required."},403)
        target="posted" if d["action"]=="post" else "rejected"
        if item.state!="pending":
            if item.state==target and item.reviewed_by_id==request.user.pk and item.review_note==note:
                return reply({**row(item,request.user,hq),"replayed":True})
            return reply({"detail":"Posting request already decided."},409)
        if target=="posted":
            if not period or period.locked_at:return reply({"detail":"Current accounting period is not open."},409)
            author=get_user_model().objects.filter(pk=item.requested_by_id,is_active=True).first()
            if author is None or not invoices(author).filter(pk=invoice.pk).exists():
                return reply({"detail":"Requester finance authority changed."},409)
            try:
                plan,lines,source=build_plan(invoice,item.payload)
                if plan!=item.snapshot or item.reversal_of_id!=(source.pk if source else None):
                    raise ValueError("Invoice, posting date or accounting plan changed; reject and re-propose.")
                if source and source.reviewed_by_id==request.user.pk:
                    raise ValueError("The original posting officer cannot approve its reversal.")
            except ValueError as exc:return reply({"detail":str(exc)},409)
            try:
                with transaction.atomic():
                    journal=models.JournalEntry(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id,
                        period=period,entry_date=today,reference=f"SYS-AR-{item.pk}",
                        description=f"{item.kind} / {invoice.number}",status="posted",created_by_id=item.requested_by_id,
                        posted_by=request.user,posted_at=timezone.now(),reversal_of=source.journal if source else None)
                    validate(journal);journal.save()
                    for index,(account,debit,credit) in enumerate(lines,1):
                        line=models.JournalLine(journal=journal,account_id=account,line_number=index,
                            debit=debit,credit=credit,memo=item.kind)
                        validate(line);line.save()
                    paid=Decimal(plan["paid"])
                    if item.kind=="issue":
                        invoice.status="issued";invoice.issued_on=today
                    elif item.kind=="receipt":
                        payment=models.Payment(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id,
                            invoice=invoice,reference=item.payload["reference"],received_on=day(item.payload["received_on"],"received_on"),
                            amount=Decimal(item.payload["amount"]))
                        validate(payment);payment.save();item.payment=payment;paid+=payment.amount
                        invoice.status="paid" if paid==invoice.total else "part_paid"
                    else:
                        original=source.journal
                        original.status="reversed";original.save(update_fields=["status"])
                        if item.kind=="reverse_receipt":
                            payment=source.payment
                            payment.reversed_at=timezone.now();payment.save(update_fields=["reversed_at"])
                            paid-=payment.amount
                            invoice.status="issued" if paid==ZERO else "part_paid"
                        else:invoice.status="void"
                    invoice.save(update_fields=["status","issued_on","updated_at"])
                    item.journal=journal
                    item.state=target;item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_note=note
                    item.save(update_fields=["journal","payment","state","reviewed_by","reviewed_at","review_note"])
            except IntegrityError:return reply({"detail":"Conflicting source posting; refresh and reconcile."},409)
        else:
            item.state=target;item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_note=note
            item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        audit(invoice.organisation_id,request.user,target,"ReceivableAction",item.pk,
            {"invoice_id":invoice.pk,"kind":item.kind,"journal_id":item.journal_id,"branch_id":invoice.branch_id})
        return reply({**row(item,request.user,hq),"replayed":False})
