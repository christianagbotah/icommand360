"""Read-only internal statement from independently posted accruals and receipts."""
from decimal import Decimal
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.template import engines
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from . import models
from .control_room_reporting_views import reply
from .contract_invoice_draft_views import current_day,reviewed_invoice_origin
from .customer_credit_views import snapshot,reservation_totals
from .customer_credit_math import parse_money
from .receivable_posting_math import issue_lines,receipt_lines,reverse_lines,money,ZERO
from .receivable_reminder_views import invoices

LIMIT=1000
NOTICE="Internal finance statement only — not a statutory tax invoice, credit note, bank reconciliation or proof of payment. No customer delivery or accounting change."

HTML="""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Internal statement {{ number }}</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f5f7;color:#182230;font:15px/1.5 system-ui,sans-serif}
main{max-width:900px;margin:32px auto;background:white;padding:36px;border:1px solid #e2e6eb}
h1{font-size:24px;margin:0 0 8px}h2{font-size:18px;margin:28px 0 10px}p{margin:5px 0}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:24px 0}
.meta div{border-bottom:1px solid #ddd;padding:8px 0;overflow-wrap:anywhere}
dt{color:#4b5563;font-size:12px}dd{margin:4px 0;font-weight:600}
table{border-collapse:collapse;width:100%;margin:12px 0;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:9px;border-bottom:1px solid #ddd;overflow-wrap:anywhere}
.amount{text-align:right;white-space:nowrap}.total{font-weight:bold;border-top:2px solid #374151}
.notice{background:#f1f4f8;border:1px solid #cbd5e1;padding:12px;margin:18px 0}
small{color:#4b5563}.scroll{overflow-x:auto}@media(max-width:600px){main{margin:0;padding:16px}}
@media print{body{background:white;font-size:10pt}main{margin:0;border:0;padding:0;max-width:none}.screen{display:none}.scroll{overflow:visible}
thead{display:table-header-group}tr{break-inside:avoid}h2{break-after:avoid} .notice{background:white}}
@page{margin:15mm}
</style></head><body><main>
<h1>{{ company }}</h1><p>Internal invoice statement · {{ number }}</p>
<p class="screen"><small>Use your browser’s Print command to print or save this statement as PDF.</small></p>
<div class="notice">{{ notice }}</div>
<dl class="meta"><div><dt>Operating branch</dt><dd>{{ branch }}</dd></div>
<div><dt>Client</dt><dd>{{ client }}</dd></div><div><dt>Contract reference</dt><dd>{{ contract }}</dd></div>
<div><dt>Billing month</dt><dd>{{ billing_month }}</dd></div><div><dt>Issued on</dt><dd>{{ issued_on }}</dd></div>
<div><dt>Due on</dt><dd>{{ due_on }}</dd></div><div><dt>Statement date (Ghana)</dt><dd>{{ as_of }}</dd></div>
<div><dt>Recorded status</dt><dd>{{ status }}</dd></div><div><dt>Source accrual</dt><dd>Journal #{{ journal }}</dd></div></dl>
<h2>Original recorded amounts</h2><table><tbody>
<tr><th>Service subtotal</th><td class="amount">{{ subtotal }}</td></tr>
<tr><th>Recorded tax</th><td class="amount">{{ tax }}</td></tr>
<tr class="total"><th>Original invoice total</th><td class="amount">{{ total }}</td></tr>
<tr><th>Recorded receipts, net of posted reversals</th><td class="amount">{{ paid }}</td></tr>
<tr class="total"><th>Recorded outstanding balance</th><td class="amount">{{ outstanding }}</td></tr>
<tr><th>Pending or reviewed, unposted credit reservations</th><td class="amount">{{ reserved }}</td></tr>
</tbody></table><p><small>Unposted credit reservations do not reduce the recorded outstanding balance. Actual tax treatment and external receipt evidence require independent verification.</small></p>
<h2>Receipt and reversal history</h2>
{% if receipts %}<div class="scroll"><table><thead><tr><th>Date / reference</th><th>Journal</th><th>Status</th><th class="amount">Recorded amount</th></tr></thead><tbody>
{% for receipt in receipts %}<tr><td>{{ receipt.date }}<br>{{ receipt.reference }}</td><td>#{{ receipt.journal }}{% if receipt.reversal %}<br>Reversal #{{ receipt.reversal }}{% endif %}</td><td>{{ receipt.state }}</td><td class="amount">{{ receipt.amount }}</td></tr>{% endfor %}
</tbody></table></div>{% else %}<p>No recorded receipts.</p>{% endif %}
<p><small>Generated from scoped accounting records. Not signed, not customer-facing and not a new financial transaction.</small></p></main></body></html>"""


def money_label(value):
    return "₵"+format(money(value),",.2f")


def movement(action,invoice,expected,status):
    j=action.journal
    if (not j or action.state!="posted" or action.invoice_id!=invoice.pk or not action.reviewed_by_id or
            action.reviewed_by_id==action.requested_by_id or not action.reviewed_at or
            action.requested_at>action.reviewed_at or not j.posted_at or
            not action.requested_at<=j.posted_at<=action.reviewed_at or j.created_by_id!=action.requested_by_id or
            j.posted_by_id!=action.reviewed_by_id or j.status!=status or
            j.organisation_id!=invoice.organisation_id or j.branch_id!=invoice.branch_id or
            j.period.organisation_id!=invoice.organisation_id or j.period.month!=j.entry_date.replace(day=1) or
            j.reference!=f"SYS-AR-{action.pk}" or not isinstance(action.snapshot,dict) or
            j.entry_date.isoformat()!=action.snapshot.get("posting_date") or j.entry_date>current_day()):
        raise ValueError("Posted journal provenance is inconsistent.")
    rows=list(j.lines.order_by("line_number").values_list("line_number","account_id","debit","credit")[:4])
    lines=[(pk,debit,credit) for _,pk,debit,credit in rows]
    if ([n for n,_,_,_ in rows]!=list(range(1,len(expected)+1)) or lines!=expected or action.snapshot.get("lines")!=[[pk,format(d,".2f"),format(c,".2f")] for pk,d,c in lines] or
            j.lines.exclude(account__organisation_id=invoice.organisation_id).exists()):
        raise ValueError("Posted accounting lines differ from the reviewed movement.")
    reverse_lines(lines)
    return j


def verified_receivable_history(invoice,snap=None):
    """Validate source accounting history under the caller's invoice row lock.

    Shared by internal statements and posting plans. No financial writes.
    """
    if invoice.currency!="GHS" or invoice.status not in ("issued","part_paid","paid"):
        raise ValueError("Only source-linked issued Ghana cedi invoices are eligible.")
    origin=reviewed_invoice_origin(invoice.contract,invoice)
    if origin is None:raise ValueError("Invoice review history requires reconciliation.")
    proposal=models.AuditEvent.objects.get(pk=origin.changes["proposal_id"])
    if snap is None:snap=snapshot(invoice)
    paid=Decimal(snap["paid"])
    if invoice.status!=("issued" if paid==ZERO else "paid" if paid==invoice.total else "part_paid"):
        raise ValueError("Invoice status and recorded receipt balance differ.")
    actions=list(models.ReceivableAction.objects.filter(invoice=invoice,state="posted").select_related(
        "journal__period","payment").order_by("pk")[:LIMIT+1])
    if len(actions)>LIMIT:raise ValueError("Movement history exceeds the statement limit; finance reconciliation required.")
    # Audit provenance is checked as one bounded set, including orphan posted
    # events. Existing audit events bind identity/scope, not cryptographic proof.
    keys={str(a.pk) for a in actions}
    events=list(models.AuditEvent.objects.filter(resource="ReceivableAction").filter(
        Q(resource_id__in=keys)|Q(action="posted",changes__invoice_id=invoice.pk)
    ).order_by("occurred_at","pk")[:2*LIMIT+1])
    if len(events)>2*LIMIT:raise ValueError("Accounting audit history exceeds the reconciliation limit.")
    grouped={key:{} for key in keys}
    for event in events:
        if event.resource_id not in grouped or event.action not in ("propose","posted"):
            raise ValueError("Orphan or conflicting posted accounting audit event.")
        by_action=grouped[event.resource_id]
        if event.action in by_action:raise ValueError("Duplicate accounting audit event.")
        by_action[event.action]=event
    for action in actions:
        by_action=grouped[str(action.pk)]
        origin_event=by_action.get("propose");posted_event=by_action.get("posted")
        if not origin_event or not posted_event or not action.reviewed_at:
            raise ValueError("Posted accounting audit events are missing.")
        for event,actor in ((origin_event,action.requested_by_id),(posted_event,action.reviewed_by_id)):
            data=event.changes
            if (event.organisation_id!=invoice.organisation_id or event.actor_id!=actor or
                    not isinstance(data,dict) or type(data.get("invoice_id")) is not int or
                    type(data.get("branch_id")) is not int or data.get("invoice_id")!=invoice.pk or
                    data.get("branch_id")!=invoice.branch_id or data.get("kind")!=action.kind):
                raise ValueError("Posted accounting audit identity or scope differs.")
        if (type(posted_event.changes.get("journal_id")) is not int or
                posted_event.changes["journal_id"]!=action.journal_id or
                origin_event.occurred_at<action.requested_at or
                posted_event.occurred_at<action.reviewed_at or
                posted_event.occurred_at<origin_event.occurred_at):
            raise ValueError("Posted accounting audit chronology differs.")
    issues=[a for a in actions if a.kind=="issue"]
    if len(issues)!=1 or any(a.kind not in ("issue","receipt","reverse_receipt") for a in actions):
        raise ValueError("Invoice must have one intact accrual and no conflicting posted movement.")
    issue=issues[0];payload=issue.payload
    accrual=issue_lines(payload["ar"],payload["revenue"],payload["tax_account"],invoice.subtotal,invoice.tax)
    journal=movement(issue,invoice,accrual,"posted")
    if issue.payment_id or issue.reversal_of_id or journal.reversal_of_id or journal.entry_date!=invoice.issued_on:
        raise ValueError("Source accrual does not match issued invoice.")
    reversals={};receipts=[];linked=set();calculated=ZERO
    for a in actions:
        if a.kind=="reverse_receipt":
            if not a.reversal_of_id or a.reversal_of_id in reversals:raise ValueError("Conflicting receipt reversal.")
            reversals[a.reversal_of_id]=a
    for a in actions:
        if a.kind!="receipt":continue
        p=a.payment;body=a.payload
        if (p is None or p.pk in linked or p.invoice_id!=invoice.pk or p.organisation_id!=invoice.organisation_id or
                p.branch_id!=invoice.branch_id or p.amount!=parse_money(body["amount"]) or p.reference!=body["reference"] or
                p.received_on.isoformat()!=body["received_on"] or not invoice.issued_on<=p.received_on<=current_day() or a.reversal_of_id):
            raise ValueError("Receipt is missing or differs from its reviewed movement.")
        linked.add(p.pk)
        expected=receipt_lines(accrual[0][0],body["cash"],p.amount,invoice.total)
        reversal=reversals.pop(a.pk,None)
        j=movement(a,invoice,expected,"reversed" if reversal else "posted")
        if j.reversal_of_id or p.received_on>j.entry_date:
            raise ValueError("Receipt journal origin is inconsistent.")
        reverse_journal=None
        if reversal:
            rj=movement(reversal,invoice,reverse_lines(expected),"posted")
            if (not p.reversed_at or reversal.payment_id or reversal.payload.get("source")!=a.pk or
                    reversal.reviewed_by_id==a.reviewed_by_id or rj.reversal_of_id!=j.pk or rj.entry_date<j.entry_date or
                    p.reversed_at.date()!=rj.entry_date):
                raise ValueError("Receipt reversal provenance is inconsistent.")
            reverse_journal=rj.pk
        else:
            if p.reversed_at is not None:raise ValueError("Receipt reversal missing.")
            calculated+=p.amount
        receipts.append({"date":p.received_on.isoformat(),"reference":p.reference,"journal":j.pk,
            "reversal":reverse_journal,"state":"Reversed" if reversal else "Recorded","amount":money_label(p.amount)})
    if reversals or linked!=set(models.Payment.objects.filter(invoice=invoice).values_list("pk",flat=True)) or calculated!=paid:
        raise ValueError("Receipt history is not fully reconciled to source journals.")
    return {"origin":proposal,"journal":journal,"paid":paid,"receipts":receipts,"snapshot":snap}


def statement_data(invoice):
    history=verified_receivable_history(invoice)
    proposal=history["origin"];journal=history["journal"];paid=history["paid"];receipts=history["receipts"]
    rs,rt,_=reservation_totals(invoice,history["snapshot"])
    return {"company":invoice.organisation.name,"branch":invoice.branch.name,"client":invoice.client.name,
        "contract":invoice.contract.contract_number,"number":invoice.number,"billing_month":proposal.changes["snapshot"]["billing_month"],
        "issued_on":invoice.issued_on.isoformat(),"due_on":invoice.due_on.isoformat(),"as_of":current_day().isoformat(),
        "status":invoice.status.replace("_"," ").title(),"journal":journal.pk,"subtotal":money_label(invoice.subtotal),
        "tax":money_label(invoice.tax),"total":money_label(invoice.total),"paid":money_label(paid),
        "outstanding":money_label(invoice.total-paid),"reserved":money_label(rs+rt),"receipts":receipts,"notice":NOTICE}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def statement(request,invoice_id):
    with transaction.atomic():
        invoice=invoices(request.user).select_for_update(of=("self",)).filter(pk=invoice_id).first()
        if invoice is None:return reply({"detail":"Invoice not found."},404)
        try:data=statement_data(invoice)
        except (ValueError,TypeError,KeyError,AttributeError,models.AuditEvent.DoesNotExist):
            return reply({"detail":"Statement unavailable: invoice, receipt or credit history requires independent finance reconciliation."},409)
        html=engines["django"].from_string(HTML).render(data)
    response=HttpResponse(html,content_type="text/html; charset=utf-8")
    response["Cache-Control"]="private, no-store"
    response["Content-Security-Policy"]="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    response["X-Content-Type-Options"]="nosniff"
    response["Referrer-Policy"]="no-referrer"
    return response
