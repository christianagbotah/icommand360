"""Audited purchase-to-pay intake, independent receiving, and idempotent AP accrual."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .branch_access import corporate_orgs, managed_branch_ids, dashboard_scope
from .ledger_views import validate, audit, integer, day, text_field
from .finance_views import budget_exposure

OPERATIONS = {"admin","executive","operations"}
FINANCE = {"admin","executive","finance"}
BUYERS = OPERATIONS | FINANCE
CENT = Decimal("0.01")
THOU = Decimal("0.001")


def positive(value, field, scale=CENT, limit=Decimal("9999999999999.99")):
    if isinstance(value,bool):raise ValidationError({field:"Invalid numeric amount."})
    try:
        number=Decimal(str(value))
        if not number.is_finite() or number<=0 or number>limit or number!=number.quantize(scale):
            raise InvalidOperation()
        return number
    except (InvalidOperation,TypeError,ValueError):
        raise ValidationError({field:"Enter a positive number with the permitted decimal places."})


def permitted(request, org, branch, roles=BUYERS):
    return dashboard_scope(request.user,org,branch,roles)


def org_directory(request, org):
    if org in corporate_orgs(request.user,BUYERS):return
    if models.Branch.objects.filter(organisation_id=org,pk__in=managed_branch_ids(request.user,BUYERS)).exists():return
    raise PermissionDenied("Company supplier directory requires an authorized role.")


def hq(request, org):
    if org not in corporate_orgs(request.user,FINANCE):
        raise PermissionDenied("Head-office finance authorization is required.")


def scoped_rows(request,model,query,roles=BUYERS):
    org=integer(query.get("organisation"),"organisation")
    branch=integer(query["branch"],"branch") if query.get("branch") else None
    chosen=permitted(request,org,branch,roles)
    qs=model.objects.filter(organisation_id=org)
    if chosen is not None:qs=qs.filter(branch_id=chosen)
    return qs


def supplier_data(s):
    return {"id":s.pk,"organisation":s.organisation_id,"code":s.code,"name":s.name,
            "email":s.email,"phone":s.phone,"address":s.address,"tax_reference":s.tax_reference,
            "active":s.active}


def line_data(l):
    return {"id":l.pk,"line_number":l.line_number,"description":l.description,"unit":l.unit,
            "quantity":f"{l.quantity:.3f}","unit_price":f"{l.unit_price:.2f}",
            "total":f"{l.total:.2f}","debit_account":l.debit_account_id,
            "account_code":l.debit_account.code}


def order_data(po):
    items=list(po.lines.all())
    return {"id":po.pk,"organisation":po.organisation_id,"branch":po.branch_id,"branch_name":po.branch.name,
            "supplier":po.supplier_id,"supplier_name":po.supplier.name,"number":po.number,
            "budget":po.budget_id,"budget_category":po.budget.category if po.budget_id else None,
            "budget_month":po.budget.period_month.isoformat() if po.budget_id else None,
            "budget_committed":f"{po.budget_committed:.2f}",
            "budget_released":f"{po.budget_released:.2f}",
            "budget_reserved":f"{po.budget_committed-po.budget_released:.2f}",
            "closed_by":po.closed_by.username if po.closed_by_id else None,
            "closed_at":po.closed_at.isoformat() if po.closed_at else None,
            "purpose":po.purpose,"status":po.status,"created_by":po.created_by.username,
            "created_at":po.created_at,"decided_by":po.decided_by.username if po.decided_by_id else None,
            "decision_note":po.decision_note,"total":f"{sum((x.total for x in items),Decimal('0')):.2f}",
            "lines":[line_data(x) for x in items]}


def receipt_data(r):
    items=list(r.lines.all())
    return {"id":r.pk,"organisation":r.organisation_id,"branch":r.branch_id,"branch_name":r.branch.name,
            "order":r.order_id,"order_number":r.order.number,"number":r.number,
            "status":r.status,"received_on":r.received_on,"notes":r.notes,
            "received_by":r.received_by.username,"verified_by":r.verified_by.username if r.verified_by_id else None,
            "decision_note":r.decision_note,"lines":[{
                "order_line":x.order_line_id,"description":x.order_line.description,
                "quantity":f"{x.quantity:.3f}","unit":x.order_line.unit,
            } for x in items]}


def invoice_data(i, credited_total=None, paid_total=None):
    items=list(i.lines.all())
    credits=credited_total
    if credits is None:
        credits=models.SupplierCreditLine.objects.filter(
            note__invoice=i,note__status="approved"
        ).aggregate(total=Sum("posted_amount"))["total"] or Decimal("0")
    gross=sum((item.total for item in items),Decimal("0"))
    paid=paid_total
    if paid is None:
        paid=models.SupplierPaymentAllocation.objects.filter(
            invoice=i,plan__status="settled",plan__reconciliations__status="confirmed"
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    if paid > gross-credits:
        raise ValidationError({"ledger":"Reconciled supplier payments exceed the corrected source invoice; finance investigation required."})
    return {"id":i.pk,"organisation":i.organisation_id,"branch":i.branch_id,"branch_name":i.branch.name,
            "supplier":i.supplier_id,"supplier_name":i.supplier.name,
            "order":i.order_id,"order_number":i.order.number,
            "supplier_invoice_number":i.supplier_invoice_number,
            "invoice_date":i.invoice_date,"due_date":i.due_date,"status":i.status,
            "submitted_by":i.submitted_by.username,"decided_by":i.decided_by.username if i.decided_by_id else None,
            "journal":i.journal_id,"decision_note":i.decision_note,
            "total":f"{gross:.2f}", "credited_total":f"{credits:.2f}",
            "net_accrued":f"{gross-credits:.2f}", "reconciled_paid":f"{paid:.2f}",
            "net_payable":f"{gross-credits-paid:.2f}",
            "lines":[{
                "id":x.pk,"order_line":x.order_line_id,"description":x.order_line.description,"quantity":f"{x.quantity:.3f}",
                "unit":x.order_line.unit,"unit_price":f"{x.order_line.unit_price:.2f}",
                "total":f"{x.total:.2f}","debit_account":x.order_line.debit_account_id,
            } for x in items]}


def _order_qs():
    return models.PurchaseOrder.objects.select_related(
        "branch","supplier","created_by","decided_by","budget","closed_by"
    ).prefetch_related("lines__debit_account")


def _receipt_qs():
    return models.GoodsReceipt.objects.select_related(
        "branch","order","received_by","verified_by"
    ).prefetch_related("lines__order_line")


def _invoice_qs():
    return models.SupplierInvoice.objects.select_related(
        "branch","order","supplier","submitted_by","decided_by"
    ).prefetch_related("lines__order_line")


def _line_input(raw, key, maximum=30):
    if not isinstance(raw,list) or not 1<=len(raw)<=maximum:
        raise ValidationError({key:f"Provide 1–{maximum} valid lines."})
    if any(not isinstance(row,dict) for row in raw):
        raise ValidationError({key:"Every line must have a valid object."})
    return raw


@api_view(["GET","POST"])
def suppliers(request):
    org=integer(request.query_params.get("organisation") if request.method=="GET" else request.data.get("organisation"),"organisation")
    if request.method=="GET":
        org_directory(request,org)
        return Response([supplier_data(s) for s in models.Supplier.objects.filter(organisation_id=org)[:250]])
    hq(request,org)
    data=request.data
    record=models.Supplier(organisation_id=org,
        code=text_field(data.get("code"),"code",2,35).upper(),
        name=text_field(data.get("name"),"name",2,180),
        email=str(data.get("email") or "").strip(),phone=str(data.get("phone") or "").strip(),
        address=str(data.get("address") or "").strip(),
        tax_reference=str(data.get("tax_reference") or "").strip(),
        created_by=request.user)
    with transaction.atomic():
        validate(record);record.save()
        audit(org,request.user,"create","Supplier",record.pk,{"code":record.code,"name":record.name})
    return Response(supplier_data(record),status=201)


@api_view(["GET","POST"])
def purchase_orders(request):
    if request.method=="GET":
        qs=scoped_rows(request,models.PurchaseOrder,request.query_params)
        return Response([order_data(x) for x in _order_qs().filter(pk__in=qs.values("pk"))[:200]])
    org=integer(request.data.get("organisation"),"organisation")
    branch_id=integer(request.data.get("branch"),"branch")
    permitted(request,org,branch_id)
    branch=models.Branch.objects.filter(pk=branch_id,organisation_id=org,status="active").first()
    if not branch:raise ValidationError({"branch":"Select an active branch in this company."})
    supplier=models.Supplier.objects.filter(pk=integer(request.data.get("supplier"),"supplier"),
        organisation_id=org,active=True).first()
    if not supplier:raise ValidationError({"supplier":"Select an active company supplier."})
    raw=_line_input(request.data.get("lines"),"lines")
    requested_budget=request.data.get("budget")
    month=timezone.localdate().replace(day=1)
    with transaction.atomic():
        budget=None
        configured=models.BranchBudget.objects.filter(
            organisation_id=org,branch_id=branch_id,period_month=month).exists()
        if requested_budget not in (None,""):
            budget=models.BranchBudget.objects.select_for_update().filter(
                pk=integer(requested_budget,"budget"),organisation_id=org,
                branch_id=branch_id,period_month=month).first()
            if not budget:
                raise ValidationError({"budget":"Choose this branch's spending budget for the current month."})
            if not budget.active:
                raise ValidationError({"budget":"The selected spending budget is frozen."})
        elif configured:
            raise ValidationError({"budget":"A branch budget exists for this month. Choose its category before submitting the purchase order."})
        accounts={a.pk:a for a in models.LedgerAccount.objects.filter(
            organisation_id=org,pk__in=[integer(row.get("debit_account"),"debit_account") for row in raw])}
        po=models.PurchaseOrder(organisation_id=org,branch=branch,supplier=supplier,
            budget=budget,
            number=text_field(request.data.get("number"),"number",3,65),
            purpose=text_field(request.data.get("purpose"),"purpose",8,800),created_by=request.user)
        validate(po);po.save()
        for index,row in enumerate(raw,1):
            acct_id=integer(row.get("debit_account"),"debit_account")
            if acct_id not in accounts:raise ValidationError({"debit_account":"Account must belong to this company."})
            line=models.PurchaseOrderLine(
                order=po,line_number=index,
                description=text_field(row.get("description"),"description",3,220),
                unit=text_field(row.get("unit") or "unit","unit",1,24),
                quantity=positive(row.get("quantity"),"quantity",THOU,Decimal("999999999.999")),
                unit_price=positive(row.get("unit_price"),"unit_price"),debit_account=accounts[acct_id])
            if line.total<=0 or line.total>Decimal("9999999999999.99"):
                raise ValidationError({"unit_price":"Line value must be within representable ledger money limits."})
            validate(line);line.save()
        total=sum((item.total for item in po.lines.all()),Decimal("0"))
        if total>Decimal("9999999999999.99"):
            raise ValidationError({"lines":"Total order exceeds financial posting capacity."})
        po.budget_committed=total if budget else Decimal("0.00")
        po.save(update_fields=["budget_committed"])
        audit(org,request.user,"request","PurchaseOrder",po.pk,
            {"supplier_id":supplier.pk,"branch_id":branch_id,"number":po.number,
             "budget_id":budget.pk if budget else None,"amount":f"{total:.2f}",
             "funding":"budgeted" if budget else "unbudgeted_no_monthly_allocations"})
    return Response(order_data(_order_qs().get(pk=po.pk)),status=201)


@api_view(["POST"])
def purchase_order_decision(request,pk):
    action=request.data.get("decision")
    if action not in ("approve","reject","cancel"):raise ValidationError({"decision":"Choose approve, reject or cancel."})
    reason=text_field(request.data.get("reason") or "","reason",0,500)
    with transaction.atomic():
        po=models.PurchaseOrder.objects.select_for_update().filter(pk=pk).first()
        if not po:raise ValidationError({"order":"Purchase order not found."})
        if action=="cancel":
            if po.created_by_id!=request.user.pk:
                hq(request,po.organisation_id)
            else:
                permitted(request,po.organisation_id,po.branch_id)
        else:
            hq(request,po.organisation_id)
            if action=="approve" and po.created_by_id==request.user.pk:
                raise PermissionDenied("Purchase order author cannot approve their own order.")
        if po.status!="pending":raise ValidationError({"order":"Only pending purchase orders may be decided."})
        if action=="reject" and len(reason)<8:
            raise ValidationError({"reason":"Provide a rejection explanation of at least eight characters."})
        if action=="approve" and po.branch.status!="active":
            raise ValidationError({"branch":"Cannot approve an order for an inactive branch."})
        if action=="approve":
            today_month=timezone.localdate().replace(day=1)
            if po.budget_id:
                budget=models.BranchBudget.objects.select_for_update().get(pk=po.budget_id)
                if not budget.active or budget.period_month!=today_month:
                    raise ValidationError({"budget":"Purchase budget must be active for the month in which the order is approved."})
                expense_committed,po_committed=budget_exposure(budget.pk)
                remaining=budget.ceiling-expense_committed-po_committed
                if po.budget_committed<=0 or po.budget_committed>remaining:
                    raise ValidationError({"budget":f"Insufficient budget: ₵{remaining:.2f} available for this category. New purchase order requires ₵{po.budget_committed:.2f}."})
            elif models.BranchBudget.objects.filter(
                organisation_id=po.organisation_id,branch_id=po.branch_id,
                period_month=today_month).exists():
                raise ValidationError({"budget":"This branch has configured monthly budgets. An unbudgeted pending order cannot bypass HQ's allocation policy."})
        po.status={"approve":"approved","reject":"rejected","cancel":"cancelled"}[action]
        po.decided_by=request.user;po.decided_at=timezone.now();po.decision_note=reason
        po.save(update_fields=["status","decided_by","decided_at","decision_note"])
        audit(po.organisation_id,request.user,action,"PurchaseOrder",po.pk,
              {"branch_id":po.branch_id,"supplier_id":po.supplier_id,
               "budget_id":po.budget_id,
               "budget_commitment":f"{po.budget_committed:.2f}" if action=="approve" else "0.00"})
    return Response(order_data(_order_qs().get(pk=pk)))


@api_view(["GET","POST"])
def goods_receipts(request):
    if request.method=="GET":
        qs=scoped_rows(request,models.GoodsReceipt,request.query_params,OPERATIONS|FINANCE)
        return Response([receipt_data(x) for x in _receipt_qs().filter(pk__in=qs.values("pk"))[:200]])
    po_id=integer(request.data.get("order"),"order")
    raw=_line_input(request.data.get("lines"),"lines")
    with transaction.atomic():
        po=models.PurchaseOrder.objects.select_for_update().filter(pk=po_id).first()
        if not po:raise ValidationError({"order":"Purchase order not found."})
        permitted(request,po.organisation_id,po.branch_id,OPERATIONS)
        if po.status!="approved":raise ValidationError({"order":"Only approved orders may be received."})
        if po.branch.status!="active":raise ValidationError({"branch":"Inactive branches cannot receive orders."})
        order_lines={line.pk:line for line in po.lines.all()}
        receipt=models.GoodsReceipt(
            organisation=po.organisation,branch=po.branch,order=po,
            number=text_field(request.data.get("number"),"number",3,65),
            received_on=day(request.data.get("received_on"),"received_on"),
            notes=text_field(request.data.get("notes") or "","notes",0,500),received_by=request.user)
        if receipt.received_on>timezone.localdate():
            raise ValidationError({"received_on":"Receipt date cannot be in the future."})
        validate(receipt);receipt.save()
        seen=set()
        for row in raw:
            line_id=integer(row.get("order_line"),"order_line")
            if line_id not in order_lines or line_id in seen:
                raise ValidationError({"lines":"Each receipt line must reference a unique line of this order."})
            seen.add(line_id)
            line=models.GoodsReceiptLine(receipt=receipt,order_line=order_lines[line_id],
                quantity=positive(row.get("quantity"),"quantity",THOU,Decimal("999999999.999")))
            if line.quantity>line.order_line.quantity:
                raise ValidationError({"quantity":"Received quantity cannot exceed ordered quantity."})
            validate(line);line.save()
        audit(po.organisation_id,request.user,"receive","GoodsReceipt",receipt.pk,
            {"order_id":po.pk,"number":receipt.number,"branch_id":po.branch_id})
    return Response(receipt_data(_receipt_qs().get(pk=receipt.pk)),status=201)


@api_view(["POST"])
def goods_receipt_decision(request,pk):
    action=request.data.get("decision")
    if action not in ("verify","reject"):raise ValidationError({"decision":"Choose verify or reject."})
    reason=text_field(request.data.get("reason") or "","reason",0,500)
    # Lock the order first, so two independent verified receipts cannot over-fulfil.
    receipt_meta=models.GoodsReceipt.objects.filter(pk=pk).values("order_id").first()
    if not receipt_meta:raise ValidationError({"receipt":"Receipt not found."})
    with transaction.atomic():
        po=models.PurchaseOrder.objects.select_for_update().get(pk=receipt_meta["order_id"])
        receipt=models.GoodsReceipt.objects.select_for_update().get(pk=pk)
        permitted(request,po.organisation_id,po.branch_id,OPERATIONS)
        if receipt.received_by_id==request.user.pk:
            raise PermissionDenied("Receiving officer cannot verify their own receipt.")
        if receipt.status!="pending":raise ValidationError({"receipt":"Receipt already decided."})
        if action=="reject" and len(reason)<8:raise ValidationError({"reason":"Explain why the receipt was rejected."})
        if action=="verify":
            if po.status!="approved":raise ValidationError({"order":"Only approved orders may have verified receipts."})
            for line in receipt.lines.select_related("order_line").all():
                verified=(models.GoodsReceiptLine.objects.filter(
                    order_line=line.order_line,receipt__status="verified").aggregate(
                    total=Sum("quantity"))["total"] or Decimal("0"))
                if verified+line.quantity>line.order_line.quantity:
                    raise ValidationError({"quantity":f"Over-receipt on PO line {line.order_line.line_number}."})
        receipt.status="verified" if action=="verify" else "rejected"
        receipt.verified_by=request.user;receipt.verified_at=timezone.now();receipt.decision_note=reason
        receipt.save(update_fields=["status","verified_by","verified_at","decision_note"])
        audit(po.organisation_id,request.user,action,"GoodsReceipt",receipt.pk,
            {"order_id":po.pk,"branch_id":po.branch_id})
    return Response(receipt_data(_receipt_qs().get(pk=pk)))


def verify_invoice_line_match(item):
    """Locked three-way match by quantity AND money, preventing split-line cent overaccrual.

    A late invoice on a closed purchase order can only bill previously verified
    goods/services; no new receipt can be entered once the PO has closed.
    """
    accepted=models.GoodsReceiptLine.objects.filter(
        order_line=item.order_line,receipt__status="verified"
    ).aggregate(total=Sum("quantity"))["total"] or Decimal("0")
    approved_lines=list(models.SupplierInvoiceLine.objects.filter(
        order_line=item.order_line,invoice__status="approved"
    ).select_related("order_line"))
    billed_qty=sum((line.quantity for line in approved_lines),Decimal("0"))
    billed_amount=sum((line.total for line in approved_lines),Decimal("0"))
    approved_credits=models.SupplierCreditLine.objects.filter(
        invoice_line__order_line=item.order_line,note__status="approved"
    ).aggregate(quantity=Sum("quantity"),amount=Sum("posted_amount"))
    credited_qty=approved_credits["quantity"] or Decimal("0")
    credited_amount=approved_credits["amount"] or Decimal("0")
    consumed=billed_qty-credited_qty
    if consumed<0 or billed_amount<credited_amount:
        raise ValidationError({"match":"AP source reconciliation failed: approved supplier credits exceed prior approved billing."})
    if item.quantity+consumed>accepted:
        raise ValidationError({"match":f"Three-way match failed: line {item.order_line.line_number} has {accepted-consumed:.3f} received but unbilled, invoice requests {item.quantity:.3f}."})
    accepted_amount=(accepted*item.order_line.unit_price).quantize(CENT,rounding=ROUND_HALF_UP)
    if accepted>0 and accepted_amount<CENT:
        accepted_amount=CENT
    permitted_amount=min(accepted_amount,item.order_line.total)
    if billed_amount-credited_amount+item.total>permitted_amount:
        raise ValidationError({"match":f"Three-way value match failed: PO line {item.order_line.line_number} cannot accrue more than its verified delivery value of {permitted_amount:.2f}."})


@api_view(["GET","POST"])
def supplier_invoices(request):
    if request.method=="GET":
        qs=scoped_rows(request,models.SupplierInvoice,request.query_params,FINANCE)
        records=list(_invoice_qs().filter(pk__in=qs.values("pk"))[:200])
        # One grouped AP-credit query prevents per-invoice aggregate queries.
        total_rows=models.SupplierCreditLine.objects.filter(
            note__invoice_id__in=[record.pk for record in records],
            note__status="approved"
        ).values("note__invoice_id").annotate(total=Sum("posted_amount"))
        credits={row["note__invoice_id"]:row["total"] for row in total_rows}
        paid_rows=models.SupplierPaymentAllocation.objects.filter(
            invoice_id__in=[record.pk for record in records],
            plan__status="settled",plan__reconciliations__status="confirmed"
        ).values("invoice_id").annotate(total=Sum("amount"))
        paid={row["invoice_id"]:row["total"] for row in paid_rows}
        return Response([invoice_data(
            record,credits.get(record.pk,Decimal("0")),paid.get(record.pk,Decimal("0"))
        ) for record in records])
    po_id=integer(request.data.get("order"),"order")
    raw=_line_input(request.data.get("lines"),"lines")
    with transaction.atomic():
        po=models.PurchaseOrder.objects.select_for_update().filter(pk=po_id).first()
        if not po:raise ValidationError({"order":"Purchase order not found."})
        permitted(request,po.organisation_id,po.branch_id,FINANCE)
        if po.status not in ("approved","closed"):
            raise ValidationError({"order":"Supplier invoices require an approved or formally closed purchase order."})
        order_lines={line.pk:line for line in po.lines.all()}
        invoice=models.SupplierInvoice(
            organisation=po.organisation,branch=po.branch,supplier=po.supplier,order=po,
            supplier_invoice_number=text_field(request.data.get("supplier_invoice_number"),"supplier_invoice_number",3,90),
            invoice_date=day(request.data.get("invoice_date"),"invoice_date"),
            due_date=day(request.data.get("due_date"),"due_date"),submitted_by=request.user)
        validate(invoice);invoice.save()
        seen=set()
        for row in raw:
            line_id=integer(row.get("order_line"),"order_line")
            if line_id not in order_lines or line_id in seen:
                raise ValidationError({"lines":"Each invoice line must reference a unique line of this purchase order."})
            seen.add(line_id)
            q=positive(row.get("quantity"),"quantity",THOU,Decimal("999999999.999"))
            if q>order_lines[line_id].quantity:
                raise ValidationError({"quantity":"Invoiced quantity cannot exceed original PO quantity."})
            line=models.SupplierInvoiceLine(invoice=invoice,order_line=order_lines[line_id],quantity=q)
            validate(line);line.save()
        # Never trust a client amount: invoice valuation uses immutable approved PO prices.
        total=sum((line.total for line in invoice.lines.select_related("order_line").all()),Decimal("0"))
        if total>Decimal("9999999999999.99") or any(
            x.total<=0 for x in invoice.lines.select_related("order_line").all()
        ):
            raise ValidationError({"lines":"Every invoiced line must have a positive cent amount, within ledger limits."})
        if "claimed_total" not in request.data:
            raise ValidationError({"claimed_total":"Provide the total printed on the actual supplier invoice."})
        claimed=positive(request.data["claimed_total"],"claimed_total")
        if total!=claimed:
            raise ValidationError({"claimed_total":f"Invoice does not match purchase order prices: {total:.2f}."})
        if po.status=="closed":
            # Late invoices are permitted ONLY for old, already-verified
            # receipt quantities and values. The PO is locked by this transaction.
            for item in invoice.lines.select_related("order_line").all():
                verify_invoice_line_match(item)
        audit(po.organisation_id,request.user,"submit","SupplierInvoice",invoice.pk,
            {"order_id":po.pk,"branch_id":po.branch_id,"number":invoice.supplier_invoice_number,
             "total":f"{total:.2f}","supplier_claimed_total":f"{claimed:.2f}"})
    return Response(invoice_data(_invoice_qs().get(pk=invoice.pk)),status=201)


@api_view(["POST"])
def supplier_invoice_decision(request,pk):
    decision=request.data.get("decision")
    if decision not in ("approve","reject"):raise ValidationError({"decision":"Choose approve or reject."})
    reason=text_field(request.data.get("reason") or "","reason",0,500)
    info=models.SupplierInvoice.objects.filter(pk=pk).values("organisation_id","order_id","status","journal_id").first()
    if not info:raise ValidationError({"invoice":"Supplier invoice not found."})
    hq(request,info["organisation_id"])
    # Idempotent replay of a completed invoice remains safe after month close.
    if decision=="approve" and info["status"]=="approved":
        if not info["journal_id"]:
            raise ValidationError({"invoice":"Approved invoice missing posting linkage; finance must investigate."})
        return Response(invoice_data(_invoice_qs().get(pk=pk)))
    if decision=="reject" and len(reason)<8:
        raise ValidationError({"reason":"Provide an explanation of at least eight characters."})
    posting_date=day(request.data.get("posting_date"),"posting_date") if decision=="approve" else None
    if posting_date and posting_date>timezone.localdate():
        raise ValidationError({"posting_date":"Cannot post a future-dated expense."})
    with transaction.atomic():
        # Standard lock sequence: period -> PO -> invoice. Period locking and
        # other payable approvals cannot race or deadlock with financial close.
        period=None
        if decision=="approve":
            period=models.AccountingPeriod.objects.select_for_update().filter(
                organisation_id=info["organisation_id"],month=posting_date.replace(day=1)).first()
            if not period or period.locked_at:
                raise ValidationError({"period":"Select a posting date in an open accounting period."})
        po=models.PurchaseOrder.objects.select_for_update().get(pk=info["order_id"])
        invoice=models.SupplierInvoice.objects.select_for_update().get(pk=pk)
        if invoice.status=="approved" and decision=="approve":
            # Strict idempotency: repeated approval never makes another journal.
            if not invoice.journal_id:
                raise ValidationError({"invoice":"Approved invoice missing posting linkage; finance must investigate."})
            return Response(invoice_data(_invoice_qs().get(pk=pk)))
        if invoice.status!="pending":
            raise ValidationError({"invoice":"Only pending supplier invoices may be decided."})
        if decision=="approve" and posting_date < invoice.invoice_date:
            raise ValidationError({"posting_date":"Payable posting cannot precede the supplier invoice date."})
        if decision=="approve" and invoice.submitted_by_id==request.user.pk:
            raise PermissionDenied("Invoice submitter cannot approve their own payable.")
        if decision=="approve":
            if po.status not in ("approved","closed"):
                raise ValidationError({"order":"Purchase order must have been approved or formally closed."})
            if invoice.branch.status!="active":raise ValidationError({"branch":"Operating branch is inactive."})
            lines=list(invoice.lines.select_related("order_line__debit_account").all())
            # Verified delivery / service acceptance must be sufficient and
            # unmatched by prior APPROVED invoices for each PO line.
            for item in lines:
                verify_invoice_line_match(item)
                debit_account=item.order_line.debit_account
                if debit_account.organisation_id!=po.organisation_id or not debit_account.active or not debit_account.posting_allowed or debit_account.type not in ("asset","expense"):
                    raise ValidationError({"account":"PO debit account is not an active asset or expense posting account."})
            ap_id=integer(request.data.get("ap_account"),"ap_account")
            payable=models.LedgerAccount.objects.filter(pk=ap_id,organisation=po.organisation,active=True,
                posting_allowed=True,type="liability").first()
            if not payable:raise ValidationError({"ap_account":"Choose a company liability posting account for trade payables."})
            total=sum((row.total for row in lines),Decimal("0"))
            if total<=0:raise ValidationError({"invoice":"Supplier invoice needs positive invoice lines."})
            ref=f"SYS-AP-{invoice.pk}"
            if models.JournalEntry.objects.filter(organisation=po.organisation,reference=ref).exists():
                raise ValidationError({"journal":"Payable journal reference already exists; cannot safely post."})
            journal=models.JournalEntry(organisation=po.organisation,branch=po.branch,period=period,
                reference=ref,entry_date=posting_date,
                description=f"Supplier {po.supplier.code} invoice {invoice.supplier_invoice_number} · PO {po.number}",
                status="posted",created_by=invoice.submitted_by,posted_by=request.user,posted_at=timezone.now())
            validate(journal);journal.save()
            for idx,row in enumerate(lines,1):
                gl=models.JournalLine(journal=journal,account=row.order_line.debit_account,line_number=idx,
                    memo=f"AP {invoice.supplier_invoice_number} / PO {po.number}"[:240],
                    debit=row.total,credit=Decimal("0"))
                validate(gl);gl.save()
            credit=models.JournalLine(journal=journal,account=payable,line_number=len(lines)+1,
                memo=f"Trade payable {po.supplier.code} · {invoice.supplier_invoice_number}"[:240],
                debit=Decimal("0"),credit=total)
            validate(credit);credit.save()
            invoice.status="approved";invoice.journal=journal
            changes={"order_id":po.pk,"journal_id":journal.pk,"total":f"{total:.2f}",
                     "debit_lines":len(lines),"payable_account_id":payable.pk}
        else:
            invoice.status="rejected";changes={"order_id":po.pk,"reason":reason}
        invoice.decided_by=request.user;invoice.decided_at=timezone.now();invoice.decision_note=reason
        invoice.save(update_fields=["status","journal","decided_by","decided_at","decision_note"])
        audit(po.organisation_id,request.user,decision,"SupplierInvoice",invoice.pk,changes)
    return Response(invoice_data(_invoice_qs().get(pk=pk)))


@api_view(["GET"])
def procurement_accounts(request):
    """Restricted debit-coding directory for branch purchasers; never exposes other company accounts."""
    org=integer(request.query_params.get("organisation"),"organisation")
    org_directory(request,org)
    return Response([{
        "id":a.pk,"code":a.code,"name":a.name,"type":a.type
    } for a in models.LedgerAccount.objects.filter(
        organisation_id=org,active=True,posting_allowed=True,
        type__in=("asset","expense")
    ).order_by("code")[:250]])


@api_view(["PATCH"])
def supplier_detail(request,pk):
    details=models.Supplier.objects.filter(pk=pk).values("organisation_id").first()
    if not details:raise ValidationError({"supplier":"Supplier not found."})
    hq(request,details["organisation_id"])
    allowed={"name","email","phone","address","tax_reference","active"}
    illegal=set(request.data.keys())-allowed
    if illegal:raise ValidationError({"supplier":"Supplier ID and code cannot be changed; edit only profile and active status."})
    with transaction.atomic():
        supplier=models.Supplier.objects.select_for_update().get(pk=pk)
        before=supplier_data(supplier)
        if "name" in request.data:
            supplier.name=text_field(request.data["name"],"name",2,180)
        for key in ("email","phone","address","tax_reference"):
            if key in request.data:
                value=request.data[key]
                if not isinstance(value,str):
                    raise ValidationError({key:"Use a text value."})
                setattr(supplier,key,value.strip())
        if "active" in request.data:
            if not isinstance(request.data["active"],bool):
                raise ValidationError({"active":"Use true or false."})
            supplier.active=request.data["active"]
        validate(supplier)
        supplier.save()
        audit(supplier.organisation_id,request.user,"update","Supplier",supplier.pk,
              {"before":before,"after":supplier_data(supplier)})
    return Response(supplier_data(supplier))
