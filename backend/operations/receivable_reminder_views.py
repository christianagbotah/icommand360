"""Internal receivable and contract renewal review; never issue invoices or send reminders."""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Count,Exists,F,OuterRef,Q,Subquery,Sum,Value,DecimalField
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import management_scopes
from .control_room_reporting_views import positive,reply,GHANA
from .models import AuditEvent,Contract,Invoice,Payment,ReceivableAction
from .receivable_math import MAX,parse_outstanding,recorded_balance

ROLES={"admin","executive","finance"}
MONEY=DecimalField(max_digits=19,decimal_places=2)


def consistent_invoice_scope(qs):
    return qs.filter(branch__isnull=False,branch__organisation_id=F("organisation_id"),
        client__organisation_id=F("organisation_id"),client__branch_id=F("branch_id")
    ).filter(Q(contract__isnull=True)|Q(contract__organisation_id=F("organisation_id"),
        contract__branch_id=F("branch_id"),contract__client_id=F("client_id")))


def invoices(user):
    orgs,branches=management_scopes(user,ROLES)
    return consistent_invoice_scope(Invoice.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches)))


def scoped(qs,request):
    for field in ("organisation","branch"):
        raw=request.query_params.get(field)
        if raw is not None:qs=qs.filter(**{field+"_id":positive(raw,field)})
    return qs


def with_reversal_provenance(qs):
    # Start at the reversal action so every predicate refers to the same
    # single-valued source and reversal journals, not different reverse joins.
    correction=ReceivableAction.objects.filter(
        invoice_id=OuterRef("invoice_id"),kind="reverse_receipt",state="posted",payment__isnull=True,
        reversal_of__payment_id=OuterRef("pk"),reversal_of__invoice_id=OuterRef("invoice_id"),
        reversal_of__kind="receipt",reversal_of__state="posted",
        reversal_of__journal__status="reversed",reversal_of__journal__reversal_of__isnull=True,
        journal__status="posted",journal__reversal_of_id=F("reversal_of__journal_id"),
        journal__organisation_id=OuterRef("organisation_id"),journal__branch_id=OuterRef("branch_id"),
        reversal_of__journal__organisation_id=OuterRef("organisation_id"),
        reversal_of__journal__branch_id=OuterRef("branch_id"),
        journal__period__organisation_id=OuterRef("organisation_id"),
        reversal_of__journal__period__organisation_id=OuterRef("organisation_id"),
        journal__created_by_id=F("requested_by_id"),journal__posted_by_id=F("reviewed_by_id"),
        reversal_of__journal__created_by_id=F("reversal_of__requested_by_id"),
        reversal_of__journal__posted_by_id=F("reversal_of__reviewed_by_id"),
        reviewed_at__isnull=False,reversal_of__reviewed_at__isnull=False,
        reversal_of__journal__posted_at__lte=F("reversal_of__reviewed_at"),
        reversal_of__reviewed_at__lte=F("journal__posted_at"),
        journal__posted_at__lte=OuterRef("reversed_at"),reviewed_at__gte=OuterRef("reversed_at"),
    ).exclude(Q(reviewed_by_id=F("requested_by_id")) |
        Q(reversal_of__reviewed_by_id=F("reversal_of__requested_by_id")) |
        Q(reviewed_by_id=F("reversal_of__reviewed_by_id")))
    # A removed timestamp is also suspicious if a source journal or linked
    # posted correction still records reversal. Never count it as a receipt.
    marker=ReceivableAction.objects.filter(payment_id=OuterRef("pk")).filter(
        Q(journal__status="reversed")|Q(reversal_actions__state="posted"))
    return qs.annotate(has_receipt_reversal=Exists(correction),has_reversal_marker=Exists(marker))


def invalid_payment_provenance():
    return (Q(amount__lte=0)|Q(amount__gt=MAX)|
        Q(reversed_at__isnull=False,has_receipt_reversal=False)|
        Q(reversed_at__isnull=True,has_reversal_marker=True))


def invalid_amounts_or_reversals(qs):
    return with_reversal_provenance(qs).filter(invalid_payment_provenance())


def balances(qs):
    return qs.annotate(paid=Coalesce(Sum("payments__amount",filter=Q(
        payments__organisation_id=F("organisation_id"),payments__branch_id=F("branch_id"),payments__reversed_at__isnull=True)),
        Value(Decimal("0.00")),output_field=MONEY)).annotate(balance=F("total")-F("paid"))


def invoice_payment_problems():
    return with_reversal_provenance(Payment.objects.filter(invoice_id=OuterRef("pk"))).filter(
        invalid_payment_provenance()|Q(branch__isnull=True)|
        ~Q(organisation_id=OuterRef("organisation_id"))|~Q(branch_id=OuterRef("branch_id")))


def valid_recorded_amounts():
    return Q(subtotal__gte=0,subtotal__lte=MAX,tax__gte=0,tax__lte=MAX,
        total__gt=0,total__lte=MAX,total=F("subtotal")+F("tax"),
        paid__gte=0,paid__lte=F("total"),bad_payment=False)


def recorded_summary(qs):
    """No partial or mixed-currency headline balance presented as an exact GHS total."""
    # Use a single SQL statement: separate count and sum queries can see
    # different committed versions of an invoice under READ COMMITTED.
    scoped_row=consistent_invoice_scope(Invoice.objects.filter(pk=OuterRef("pk")))
    receipts=Payment.objects.filter(invoice_id=OuterRef("pk"),organisation_id=OuterRef("organisation_id"),
        branch_id=OuterRef("branch_id"),reversed_at__isnull=True).order_by().values("invoice_id").annotate(
        amount_sum=Sum("amount")).values("amount_sum")
    rows=qs.order_by().annotate(scope_ok=Exists(scoped_row),
        paid=Coalesce(Subquery(receipts,output_field=MONEY),Value(Decimal("0.00")),output_field=MONEY),
        bad_payment=Exists(invoice_payment_problems())).annotate(balance=F("total")-F("paid"))
    valid=valid_recorded_amounts() & Q(scope_ok=True,currency="GHS") & (
        Q(status="issued",paid=0)|Q(status="part_paid",paid__gt=0,paid__lt=F("total"))|
        Q(status="paid",paid=F("total")))
    totals=rows.aggregate(invoiced=Sum("total"),recorded=Sum("paid"),outstanding=Sum("balance"),
        raw_count=Count("pk"),valid_count=Count("pk",filter=valid))
    if totals["valid_count"]!=totals["raw_count"]:
        return {"invoiced":None,"recorded":None,"outstanding":None,
            "reconciliation_required":max(1,totals["raw_count"]-totals["valid_count"])}
    return {**{key:format(totals[key] if totals[key] is not None else Decimal("0.00"),".2f")
        for key in ("invoiced","recorded","outstanding")},"reconciliation_required":0}


def review_key(invoice,today,balance):
    return f"{invoice.pk}:{today.isoformat()}:{balance:.2f}:{invoice.due_on.isoformat()}"


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def reminders(request):
    today=timezone.localdate(timezone=GHANA)
    page=positive(request.query_params.get("page","1"),"page",100000)
    status=request.query_params.get("status","all")
    if status not in ("all","overdue","upcoming"):raise ValidationError({"status":"Invalid filter."})
    eligible=balances(scoped(invoices(request.user),request).filter(status__in=("issued","part_paid"),
        due_on__lte=today+timedelta(days=7))).annotate(bad_payment=Exists(invoice_payment_problems()))
    valid=valid_recorded_amounts()
    reconciliation_required=eligible.exclude(valid).count()
    qs=eligible.filter(valid,balance__gt=0)
    summary={"overdue":qs.filter(due_on__lt=today).count(),"upcoming":qs.filter(due_on__gte=today).count()}
    if status=="overdue":qs=qs.filter(due_on__lt=today)
    if status=="upcoming":qs=qs.filter(due_on__gte=today)
    total=qs.count()
    rows=list(qs.select_related("client","branch").order_by("due_on","pk")[(page-1)*25:page*25])
    keys=[review_key(x,today,x.balance) for x in rows]
    reviewed={(x.organisation_id,x.resource_id) for x in AuditEvent.objects.filter(resource="ReceivableReminder",
        action="receivable_followup_reviewed",resource_id__in=keys,organisation_id__in={r.organisation_id for r in rows})}
    orgs,branches=management_scopes(request.user,ROLES)
    contracts=scoped(Contract.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__isnull=False,branch__organisation_id=F("organisation_id"),client__organisation_id=F("organisation_id"),
        client__branch_id=F("branch_id"),status="active",ends_on__gte=today,ends_on__lte=today+timedelta(days=30)),request)
    renewal_total=contracts.count()
    renewals=[{"id":c.pk,"number":c.contract_number,"client":c.client.name,"branch":c.branch.name,"ends_on":c.ends_on.isoformat()} for c in contracts.select_related("client","branch").order_by("ends_on","pk")[:25]]
    return reply({"results":[{"id":x.pk,"number":x.number,"client":x.client.name,"branch":x.branch.name,
        "currency":x.currency,"total":format(x.total,".2f"),"recorded_paid":format(x.paid,".2f"),
        "outstanding":format(x.balance,".2f"),"due_on":x.due_on.isoformat(),"days_overdue":max((today-x.due_on).days,0),
        "reviewed_today":(x.organisation_id,review_key(x,today,x.balance)) in reviewed} for x in rows],
        "summary":summary,"reconciliation_required":reconciliation_required,"total":total,"page":page,"page_size":25,"as_of":today.isoformat(),
        "renewals":renewals,"renewal_total":renewal_total,
        "notice":"Internal review of recorded invoices and payments; not bank reconciliation. No customer messages, scheduled invoices or payment transactions are created."})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review(request,invoice_id):
    d=request.data
    if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    note=d.get("note");raw=d.get("outstanding")
    if not isinstance(note,str) or not 10<=len(note.strip())<=700 or not isinstance(raw,str) or len(raw)>22:
        raise ValidationError({"detail":"Provide recorded balance and a 10–700 character rationale."})
    try:
        expected=parse_outstanding(raw)
    except ValueError:
        raise ValidationError({"outstanding":"Invalid decimal balance."})
    today=timezone.localdate(timezone=GHANA)
    with transaction.atomic():
        invoice=invoices(request.user).select_for_update(of=("self",)).filter(pk=invoice_id).first()
        if invoice is None:return reply({"detail":"Invoice not found."},404)
        if invoice.status not in ("issued","part_paid") or invoice.due_on>today+timedelta(days=7):
            return reply({"detail":"Invoice no longer requires review."},409)
        payments=Payment.objects.filter(invoice=invoice)
        if payments.exclude(organisation_id=invoice.organisation_id,branch_id=invoice.branch_id).exists():
            return reply({"detail":"Payment scope inconsistent. Finance reconciliation required."},409)
        if invalid_amounts_or_reversals(payments).exists():
            return reply({"detail":"Invalid recorded payment amount. Finance reconciliation required."},409)
        paid=payments.filter(reversed_at__isnull=True).aggregate(total=Sum("amount"))["total"]
        try:
            balance=recorded_balance(invoice.subtotal,invoice.tax,invoice.total,
                paid if paid is not None else Decimal("0.00"))
        except ValueError as exc:return reply({"detail":str(exc)},409)
        if balance!=expected or balance<=0 or d.get("due_on")!=invoice.due_on.isoformat():
            return reply({"detail":"Recorded balance or deadline changed. Refresh before review."},409)
        key=review_key(invoice,today,balance)
        old=AuditEvent.objects.filter(organisation_id=invoice.organisation_id,resource="ReceivableReminder",
            resource_id=key,action="receivable_followup_reviewed").first()
        if old:return reply({"id":old.pk,"replayed":True})
        entry=AuditEvent.objects.create(actor=request.user,organisation_id=invoice.organisation_id,
            resource="ReceivableReminder",resource_id=key,action="receivable_followup_reviewed",
            changes={"branch_id":invoice.branch_id,"invoice_id":invoice.pk,"currency":invoice.currency,
                "outstanding":format(balance,".2f"),"due_on":invoice.due_on.isoformat(),"review_day":today.isoformat(),
                "note":note.strip(),"customer_message_sent":False,"payment_changed":False})
        return reply({"id":entry.pk,"replayed":False},201)
