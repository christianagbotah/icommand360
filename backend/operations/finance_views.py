"""Branch budgets and external-only expense settlement, with HQ dual control."""
from datetime import date
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .branch_access import corporate_orgs, managed_branch_ids

FINANCE_ROLES={"admin","executive","finance"}
REQUEST_ROLES={"admin","executive","finance","operations"}
COMMITTED={"approved","settled"}


def budget_exposure(budget_id):
    """Committed allocation across expense approvals and approved purchase orders.

    The PO commitment is its full original authorized value, not cash spent,
    and is never charged again when its supplier invoice accrues to the GL.
    """
    expenses=models.ExpenseRequest.objects.filter(
        budget_id=budget_id,status__in=COMMITTED
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    ordered=models.PurchaseOrder.objects.filter(
        budget_id=budget_id,status__in=("approved","closed")
    ).aggregate(original=Sum("budget_committed"),released=Sum("budget_released"))
    purchase_orders=(ordered["original"] or Decimal("0"))-(ordered["released"] or Decimal("0"))
    return expenses,purchase_orders



def _org_id(value):
    try: return int(value)
    except (ValueError,TypeError):raise ValidationError({"organisation":"Choose a valid company."})


def _value(amount):
    if isinstance(amount, bool):
        raise ValidationError({"amount":"Invalid monetary amount."})
    try:
        number=Decimal(str(amount))
        if not number.is_finite() or number<=0 or number>Decimal("9999999999999.99") or number!=number.quantize(Decimal("0.01")):
            raise InvalidOperation()
        return number
    except (InvalidOperation,ValueError,TypeError):
        raise ValidationError({"amount":"Enter a positive amount using up to two decimal places."})


def _po_posted_totals(budget_ids):
    """Reconcile PO accruals from posted GL journal debits and posted credits."""
    invoices=models.SupplierInvoice.objects.filter(
        order__budget_id__in=budget_ids,status="approved",journal__status="posted"
    ).values("order__budget_id").annotate(amount=Sum("journal__lines__debit"))
    credits=models.SupplierCreditLine.objects.filter(
        note__status="approved",note__journal__status="posted",
        note__invoice__order__budget_id__in=budget_ids
    ).values("note__invoice__order__budget_id").annotate(amount=Sum("posted_amount"))
    posted={row["order__budget_id"]:row["amount"] for row in invoices}
    for row in credits:
        key=row["note__invoice__order__budget_id"]
        posted[key]=posted.get(key,Decimal("0"))-row["amount"]
    return posted


def _budget_data(budget, committed=None, pending=None, po_committed=None, po_pending=None, po_accrued=None, po_released=None):
    if committed is None or po_committed is None:
        expense_commitment,purchase_commitment=budget_exposure(budget.pk)
        if committed is None:committed=expense_commitment+purchase_commitment
        if po_committed is None:po_committed=purchase_commitment
    if pending is None:
        pending=models.ExpenseRequest.objects.filter(budget=budget,status="pending").aggregate(
            total=Sum("amount"))["total"] or Decimal("0")
    if po_pending is None:
        po_pending=models.PurchaseOrder.objects.filter(budget=budget,status="pending").aggregate(
            total=Sum("budget_committed"))["total"] or Decimal("0")
    if po_accrued is None:po_accrued=_po_posted_totals([budget.pk]).get(budget.pk,Decimal("0"))
    if po_released is None:
        release_stats=models.PurchaseOrder.objects.filter(
            budget_id=budget.pk,status="closed"
        ).aggregate(total=Sum("budget_released"))
        po_released=release_stats["total"] or Decimal("0")
    return {
        "id":budget.pk,"organisation":budget.organisation_id,"branch":budget.branch_id,
        "branch_name":budget.branch.name,"category":budget.category,
        "period_month":budget.period_month,"ceiling":str(budget.ceiling),
        "committed":f"{committed:.2f}","pending":f"{pending+po_pending:.2f}",
        "po_committed":f"{po_committed:.2f}","expense_committed":f"{committed-po_committed:.2f}",
        "po_pending":f"{po_pending:.2f}", "po_released":f"{po_released:.2f}",
        "po_original_authorised":f"{po_committed+po_released:.2f}",
        "po_accrued":f"{po_accrued:.2f}",
        "po_unbilled":f"{po_committed-po_accrued:.2f}",
        "available":f"{budget.ceiling-committed:.2f}",
        "active":budget.active,
    }


def _expense_data(record):
    return {
        "id":record.pk,"organisation":record.organisation_id,
        "branch":record.branch_id,"branch_name":record.branch.name,
        "budget":record.budget_id,"category":record.budget.category,
        "period_month":record.budget.period_month,
        "amount":str(record.amount),"vendor":record.vendor,"purpose":record.purpose,
        "document_reference":record.document_reference,"status":record.status,
        "requested_by":record.requested_by.username,"requested_at":record.requested_at,
        "decided_by":record.decided_by.username if record.decided_by_id else None,
        "decided_at":record.decided_at,"decision_note":record.decision_note,
        "settled_by":record.settled_by.username if record.settled_by_id else None,
        "settled_at":record.settled_at,"external_payment_reference":record.external_payment_reference,
    }


def _visibility(request, roles):
    corporate=corporate_orgs(request.user,roles)
    branches=managed_branch_ids(request.user,roles)
    if not corporate and not branches: raise PermissionDenied("No financial management access.")
    return corporate,branches


@api_view(["GET","POST"])
def budgets(request):
    corporate,branches=_visibility(request,REQUEST_ROLES)
    if request.method=="GET":
        organisation_id=_org_id(request.query_params.get("organisation"))
        if organisation_id not in corporate and not models.Branch.objects.filter(
            pk__in=branches,organisation_id=organisation_id).exists():
            raise PermissionDenied("No access to these company budgets.")
        qs=models.BranchBudget.objects.filter(organisation_id=organisation_id).filter(
            Q(organisation_id__in=corporate)|Q(branch_id__in=branches)
        ).select_related("branch")
        branch_id=request.query_params.get("branch")
        if branch_id:
            try:qs=qs.filter(branch_id=int(branch_id))
            except (ValueError,TypeError):raise ValidationError({"branch":"Invalid branch."})
        # Aggregate all visible budgets, not per-row queries, so HQ remains efficient at scale.
        entries=list(qs.order_by("-period_month","branch__name","category")[:250])
        totals=models.ExpenseRequest.objects.filter(budget_id__in=[b.pk for b in entries]).values(
            "budget_id","status").annotate(total=Sum("amount"))
        aggregated={}
        for row in totals:
            item=aggregated.setdefault(row["budget_id"],{"committed":Decimal("0"),"pending":Decimal("0")})
            if row["status"] in COMMITTED:item["committed"]+=row["total"]
            if row["status"]=="pending":item["pending"]+=row["total"]
        purchase_totals=models.PurchaseOrder.objects.filter(budget_id__in=[b.pk for b in entries]).values(
            "budget_id","status").annotate(
                total=Sum("budget_committed"),released=Sum("budget_released")
            )
        for row in purchase_totals:
            item=aggregated.setdefault(row["budget_id"],{"committed":Decimal("0"),"pending":Decimal("0")})
            if row["status"] in ("approved","closed"):
                effective=row["total"]-row["released"]
                item["committed"]+=effective
                item["po_committed"]=item.get("po_committed",Decimal("0"))+effective
                if row["status"]=="closed":
                    item["po_released"]=item.get("po_released",Decimal("0"))+row["released"]
            if row["status"]=="pending":
                item["po_pending"]=row["total"]
        accruals=_po_posted_totals([b.pk for b in entries])
        return Response([_budget_data(
            b,committed=aggregated.get(b.pk,{}).get("committed",Decimal("0")),
            pending=aggregated.get(b.pk,{}).get("pending",Decimal("0")),
            po_committed=aggregated.get(b.pk,{}).get("po_committed",Decimal("0")),
            po_pending=aggregated.get(b.pk,{}).get("po_pending",Decimal("0")),
            po_accrued=accruals.get(b.pk,Decimal("0")),
            po_released=aggregated.get(b.pk,{}).get("po_released",Decimal("0")),
        ) for b in entries])
    org_id=_org_id(request.data.get("organisation"))
    if org_id not in corporate_orgs(request.user,FINANCE_ROLES):
        raise PermissionDenied("Only head-office finance or executives can authorize operating budgets.")
    try:branch_id=int(request.data.get("branch",""))
    except (ValueError,TypeError):raise ValidationError({"branch":"Select a branch."})
    branch=models.Branch.objects.filter(pk=branch_id,organisation_id=org_id,status="active").first()
    if not branch:raise ValidationError({"branch":"Select an active branch in this company."})
    category=str(request.data.get("category",""))
    if category not in dict(models.BranchBudget._meta.get_field("category").choices):
        raise ValidationError({"category":"Choose an operating expenditure category."})
    try:period=date.fromisoformat(str(request.data.get("period_month","")))
    except ValueError:raise ValidationError({"period_month":"Use YYYY-MM-01."})
    ceiling=_value(request.data.get("ceiling"))
    with transaction.atomic():
        budget=models.BranchBudget(organisation_id=org_id,branch=branch,category=category,
            period_month=period,ceiling=ceiling,created_by=request.user,updated_by=request.user)
        try:budget.full_clean()
        except ModelValidationError as exc:raise ValidationError(exc.message_dict if hasattr(exc,"message_dict") else exc.messages)
        budget.save()
        models.AuditEvent.objects.create(organisation_id=org_id,actor=request.user,
            action="create",resource="BranchBudget",resource_id=str(budget.pk),
            changes={"branch_id":branch_id,"category":category,"ceiling":str(ceiling),"period_month":period.isoformat()})
    return Response(_budget_data(budget),status=201)


@api_view(["PATCH"])
def update_budget(request,pk):
    with transaction.atomic():
        budget=models.BranchBudget.objects.select_for_update().select_related("branch").filter(pk=pk).first()
        if not budget:raise ValidationError({"budget":"Unknown budget."})
        if budget.organisation_id not in corporate_orgs(request.user,FINANCE_ROLES):
            raise PermissionDenied("Only head-office finance can adjust branch budgets.")
        new_ceiling=_value(request.data["ceiling"]) if "ceiling" in request.data else budget.ceiling
        active=request.data.get("active",budget.active)
        if not isinstance(active,bool):raise ValidationError({"active":"Use true or false."})
        expense_committed,po_committed=budget_exposure(budget.pk)
        committed=expense_committed+po_committed
        if new_ceiling<committed:
            raise ValidationError({"ceiling":"Cannot reduce ceiling below already approved or settled spending."})
        previous={"ceiling":str(budget.ceiling),"active":budget.active}
        budget.ceiling=new_ceiling;budget.active=active;budget.updated_by=request.user
        try:budget.full_clean()
        except ModelValidationError as exc:raise ValidationError(exc.message_dict if hasattr(exc,"message_dict") else exc.messages)
        budget.save(update_fields=["ceiling","active","updated_by","updated_at"])
        models.AuditEvent.objects.create(organisation=budget.organisation,actor=request.user,action="adjust",
            resource="BranchBudget",resource_id=str(budget.pk),
            changes={"before":previous,"after":{"ceiling":str(new_ceiling),"active":active}})
    return Response(_budget_data(budget,committed=committed))


@api_view(["GET","POST"])
def expenses(request):
    corporate,branches=_visibility(request,REQUEST_ROLES)
    if request.method=="GET":
        org_id=_org_id(request.query_params.get("organisation"))
        if org_id not in corporate and not models.Branch.objects.filter(
            pk__in=branches,organisation_id=org_id).exists():
            raise PermissionDenied("No access to company expenses.")
        qs=models.ExpenseRequest.objects.filter(organisation_id=org_id).filter(
            Q(organisation_id__in=corporate)|Q(branch_id__in=branches)
        ).select_related("branch","budget","requested_by","decided_by","settled_by")
        if request.query_params.get("branch"):
            try:qs=qs.filter(branch_id=int(request.query_params["branch"]))
            except (ValueError,TypeError):raise ValidationError({"branch":"Invalid branch."})
        return Response([_expense_data(e) for e in qs[:250]])
    try:budget_id=int(request.data.get("budget",""))
    except (ValueError,TypeError):raise ValidationError({"budget":"Select a budget."})
    with transaction.atomic():
        budget=models.BranchBudget.objects.select_for_update().select_related("branch").filter(pk=budget_id).first()
        if not budget:raise ValidationError({"budget":"Budget does not exist."})
        if budget.organisation_id not in corporate and budget.branch_id not in branches:
            raise PermissionDenied("You cannot request expenses for another branch.")
        if not budget.active or budget.branch.status!="active":
            raise ValidationError({"budget":"Budget and operating branch must be active."})
        vendor=str(request.data.get("vendor") or "").strip()
        purpose=str(request.data.get("purpose") or "").strip()
        document=str(request.data.get("document_reference") or "").strip()
        if not 2<=len(vendor)<=180:raise ValidationError({"vendor":"Enter a supplier or recipient name."})
        if not 8<=len(purpose)<=1200:raise ValidationError({"purpose":"Explain the expense in 8–1,200 characters."})
        if len(document)>120:raise ValidationError({"document_reference":"Reference is too long."})
        amount=_value(request.data.get("amount"))
        expense=models.ExpenseRequest(organisation=budget.organisation,branch=budget.branch,
            budget=budget,amount=amount,vendor=vendor,purpose=purpose,
            document_reference=document,requested_by=request.user)
        try:expense.full_clean()
        except ModelValidationError as exc:raise ValidationError(exc.message_dict if hasattr(exc,"message_dict") else exc.messages)
        expense.save()
        models.AuditEvent.objects.create(organisation=budget.organisation,actor=request.user,action="request",
            resource="ExpenseRequest",resource_id=str(expense.pk),
            changes={"branch_id":budget.branch_id,"budget_id":budget.pk,"amount":str(amount)})
    return Response(_expense_data(expense),status=201)


@api_view(["POST"])
def expense_decision(request,pk):
    decision=request.data.get("decision")
    if decision not in {"approve","reject","cancel","settle"}:
        raise ValidationError({"decision":"Choose approve, reject, cancel or settle."})
    note=str(request.data.get("decision_note") or "").strip()
    if len(note)>1200:raise ValidationError({"decision_note":"Decision note is too long."})
    payment_ref=str(request.data.get("external_payment_reference") or "").strip()
    with transaction.atomic():
        expense=models.ExpenseRequest.objects.select_for_update(of=("self",)).select_related(
            "branch","budget","requested_by","decided_by","settled_by").filter(pk=pk).first()
        if not expense:raise ValidationError({"expense":"Expense not found."})
        finance=corporate_orgs(request.user,FINANCE_ROLES)
        if decision=="cancel":
            if expense.requested_by_id!=request.user.pk and expense.organisation_id not in finance:
                raise PermissionDenied("Only the requester or head office can cancel an expense.")
        elif expense.organisation_id not in finance:
            raise PermissionDenied("Only head-office finance may authorize or record settlement.")
        if decision=="settle":
            if expense.status!="approved":
                raise ValidationError({"expense":"Only approved expenses can be marked externally settled."})
            if expense.decided_by_id==request.user.pk:
                raise PermissionDenied("The approving officer cannot also confirm disbursement.")
            if not 5<=len(payment_ref)<=120:
                raise ValidationError({"external_payment_reference":"Provide an external payment receipt/reference (5–120 characters)."})
            if models.ExpenseRequest.objects.filter(organisation=expense.organisation,
                 external_payment_reference=payment_ref).exclude(pk=expense.pk).exists():
                raise ValidationError({"external_payment_reference":"Reference already recorded in this company."})
            expense.status="settled"
            expense.settled_by=request.user;expense.settled_at=timezone.now()
            expense.external_payment_reference=payment_ref
            expense.save(update_fields=["status","settled_by","settled_at","external_payment_reference"])
            changes={"budget_id":expense.budget_id,"amount":str(expense.amount),
                     "external_payment_reference":payment_ref}
        else:
            if expense.status!="pending":
                raise ValidationError({"expense":"Only pending requests can be decided."})
            if decision=="approve":
                if expense.requested_by_id==request.user.pk:
                    raise PermissionDenied("Expense requesters cannot approve their own expenses.")
                budget=models.BranchBudget.objects.select_for_update().get(pk=expense.budget_id)
                if not budget.active or budget.branch.status!="active":
                    raise ValidationError({"budget":"Budget is frozen or branch inactive; no further approvals allowed."})
                expenses_reserved,po_reserved=budget_exposure(budget.pk)
                committed=expenses_reserved+po_reserved
                if committed+expense.amount>budget.ceiling:
                    raise ValidationError({"amount":f"Over budget. Available allocation is {budget.ceiling-committed:.2f}."})
                expense.status="approved"
            elif decision=="reject":
                if len(note)<5:raise ValidationError({"decision_note":"Explain rejection in at least five characters."})
                expense.status="rejected"
            else:expense.status="cancelled"
            expense.decided_by=request.user;expense.decided_at=timezone.now()
            expense.decision_note=note
            expense.save(update_fields=["status","decided_by","decided_at","decision_note"])
            changes={"budget_id":expense.budget_id,"amount":str(expense.amount),"decision":decision}
        models.AuditEvent.objects.create(organisation=expense.organisation,actor=request.user,
            action=expense.status,resource="ExpenseRequest",resource_id=str(expense.pk),changes=changes)
    return Response(_expense_data(expense))
