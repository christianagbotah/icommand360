"""Double-entry general ledger: authorization, immutable posting and audited reversals.

No automatic bank payout, settlement validation or expense-to-GL bridge is implied.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import models
from .branch_access import corporate_orgs, managed_branch_ids, dashboard_scope

HQ_ROLES = {"admin", "executive", "finance"}
FINANCE_ROLES = {"admin", "executive", "finance"}
STARTER_ACCOUNTS = [
    ("1000","Cash on hand","asset"), ("1010","Bank - operating","asset"),
    ("1100","Trade receivables","asset"),("1200","Staff advances","asset"),
    ("1500","Equipment and vehicles","asset"),
    ("2000","Accounts payable","liability"),("2100","Payroll payable","liability"),
    ("2200","Statutory deductions payable","liability"),
    ("3000","Opening equity","equity"),("3100","Retained earnings","equity"),
    ("4000","Security services revenue","revenue"),("4100","Other service income","revenue"),
    ("5000","Security officer wages","expense"),("5100","Transport and fuel","expense"),
    ("5200","Uniforms and protective gear","expense"),("5300","Field operations","expense"),
    ("5400","Equipment maintenance","expense"),("5500","Office and administration","expense"),
    ("5600","Staff training","expense"), ("5700","Bank charges and transfer fees","expense"),
]
POSTED_STATUSES = ("posted","reversed")
CENT = Decimal("0.01")


def integer(value, field):
    try:
        if isinstance(value, bool): raise ValueError()
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "Provide a valid numeric identifier."})


def day(value, field):
    try: return date.fromisoformat(str(value))
    except (TypeError, ValueError): raise ValidationError({field:"Use YYYY-MM-DD."})


def amount(value, field):
    if isinstance(value, bool): raise ValidationError({field:"Invalid money amount."})
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or number > Decimal("9999999999999.99") or number != number.quantize(CENT):
            raise InvalidOperation
        return number
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError({field:"Use a nonnegative amount with at most two decimal places."})


def text_field(value, name, minimum, maximum):
    if not isinstance(value, str):
        raise ValidationError({name:"A text value is required."})
    text = value.strip()
    if not minimum <= len(text) <= maximum:
        raise ValidationError({name:f"Use {minimum}–{maximum} characters."})
    return text


def validate(instance):
    try: instance.full_clean()
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict if hasattr(exc,"message_dict") else exc.messages)


def hq(request, org_id):
    if org_id not in corporate_orgs(request.user,HQ_ROLES):
        raise PermissionDenied("Head-office finance approval is required.")


def scope(request, org_id, branch=None):
    return dashboard_scope(request.user,org_id,branch,FINANCE_ROLES)


def allow_org_directory(request, org_id):
    # Multiple branch accountants can read the shared account/period directory
    # without gaining any cross-branch journal or report access.
    if org_id in corporate_orgs(request.user,FINANCE_ROLES):
        return
    permitted=managed_branch_ids(request.user,FINANCE_ROLES)
    if not models.Branch.objects.filter(organisation_id=org_id,pk__in=permitted).exists():
        raise PermissionDenied("Company accounting directory is restricted.")


def audit(org, actor, action, name, pk, changes):
    models.AuditEvent.objects.create(
        organisation_id=org,actor=actor,action=action,
        resource=name,resource_id=str(pk),changes=changes)


def account_data(account):
    return {
        "id":account.pk,"organisation":account.organisation_id,"code":account.code,
        "name":account.name,"type":account.type,"parent":account.parent_id,
        "active":account.active,"posting_allowed":account.posting_allowed,
    }


def period_data(period):
    return {
        "id":period.pk,"organisation":period.organisation_id,
        "month":period.month.isoformat(),"status":period.status,
        "locked_at":period.locked_at.isoformat() if period.locked_at else None,
    }


def journal_data(entry):
    return {
        "id":entry.pk,"organisation":entry.organisation_id,"branch":entry.branch_id,
        "branch_name":entry.branch.name,"period":entry.period_id,
        "entry_date":entry.entry_date.isoformat(),"reference":entry.reference,
        "description":entry.description,"status":entry.status,
        "created_by":entry.created_by.username,
        "posted_by":entry.posted_by.username if entry.posted_by_id else None,
        "created_at":entry.created_at.isoformat(),
        "posted_at":entry.posted_at.isoformat() if entry.posted_at else None,
        "reversal_of":entry.reversal_of_id,
        "total":f"{sum((item.debit for item in entry.lines.all()),Decimal('0')):.2f}",
        "lines":[{
            "id":line.pk,"line_number":line.line_number,
            "account":line.account_id,"account_code":line.account.code,
            "account_name":line.account.name,"memo":line.memo,
            "debit":f"{line.debit:.2f}","credit":f"{line.credit:.2f}",
        } for line in entry.lines.all()],
    }


def journal_queryset():
    return models.JournalEntry.objects.select_related(
        "branch","period","created_by","posted_by"
    ).prefetch_related("lines__account")


@api_view(["GET","POST"])
def accounts(request):
    org_id=integer(request.query_params.get("organisation") if request.method=="GET" else request.data.get("organisation"),"organisation")
    if request.method=="GET":
        allow_org_directory(request,org_id)
        qs=models.LedgerAccount.objects.filter(organisation_id=org_id).order_by("code")[:400]
        return Response([account_data(a) for a in qs])
    hq(request,org_id)
    code=text_field(request.data.get("code"),"code",2,24).upper()
    name=text_field(request.data.get("name"),"name",3,160)
    kind=request.data.get("type")
    if kind not in dict(models.LedgerAccount._meta.get_field("type").choices):
        raise ValidationError({"type":"Choose asset, liability, equity, revenue or expense."})
    parent_id=request.data.get("parent")
    parent=None
    if parent_id is not None and parent_id!="":
        parent=models.LedgerAccount.objects.filter(pk=integer(parent_id,"parent"),organisation_id=org_id).first()
        if not parent: raise ValidationError({"parent":"Choose an account within this company."})
    posting_allowed=request.data.get("posting_allowed",True)
    if not isinstance(posting_allowed,bool):
        raise ValidationError({"posting_allowed":"Use true or false."})
    record=models.LedgerAccount(
        organisation_id=org_id,code=code,name=name,type=kind,parent=parent,
        posting_allowed=posting_allowed)
    with transaction.atomic():
        validate(record)
        record.save()
        audit(org_id,request.user,"create","LedgerAccount",record.pk,
              {"code":code,"name":name,"type":kind,"parent_id":parent_id})
    return Response(account_data(record),status=201)


@api_view(["POST"])
def seed_accounts(request):
    org_id=integer(request.data.get("organisation"),"organisation")
    hq(request,org_id)
    created=0
    with transaction.atomic():
        # Existing tenant-customized code/name is never overwritten.
        for code,name,kind in STARTER_ACCOUNTS:
            existing=models.LedgerAccount.objects.filter(organisation_id=org_id,code=code).first()
            if existing and existing.type!=kind:
                raise ValidationError({"code":f"Existing account {code} has an incompatible type; resolve before applying starter template."})
            if not existing:
                account=models.LedgerAccount(organisation_id=org_id,code=code,name=name,type=kind)
                validate(account)
                account.save()
                created+=1
        audit(org_id,request.user,"seed","LedgerAccount",org_id,
              {"new_accounts":created,"template":"security_company_general_ledger_v1"})
    return Response({"created":created,"total":models.LedgerAccount.objects.filter(organisation_id=org_id).count()})


@api_view(["GET","POST"])
def periods(request):
    org_id=integer(request.query_params.get("organisation") if request.method=="GET" else request.data.get("organisation"),"organisation")
    if request.method=="GET":
        allow_org_directory(request,org_id)
        return Response([period_data(p) for p in models.AccountingPeriod.objects.filter(
            organisation_id=org_id).order_by("-month")[:120]])
    hq(request,org_id)
    month=day(request.data.get("month"),"month")
    record=models.AccountingPeriod(organisation_id=org_id,month=month,created_by=request.user)
    with transaction.atomic():
        validate(record)
        record.save()
        audit(org_id,request.user,"open","AccountingPeriod",record.pk,{"month":month.isoformat()})
    return Response(period_data(record),status=201)


@api_view(["POST"])
def lock_period(request,pk):
    org_id=models.AccountingPeriod.objects.filter(pk=pk).values_list("organisation_id",flat=True).first()
    if org_id is None: raise ValidationError({"period":"Period not found."})
    hq(request,org_id)
    with transaction.atomic():
        period=models.AccountingPeriod.objects.select_for_update().get(pk=pk)
        if period.locked_at: raise ValidationError({"period":"This accounting period is already locked."})
        if models.JournalEntry.objects.filter(period=period,status="draft").exists():
            raise ValidationError({"period":"Void or post every draft journal before closing this period."})
        period.locked_at=timezone.now()
        period.locked_by=request.user
        validate(period)
        period.save(update_fields=["locked_at","locked_by"])
        audit(org_id,request.user,"lock","AccountingPeriod",period.pk,{"month":period.month.isoformat()})
    return Response(period_data(period))


@api_view(["GET","POST"])
def journals(request):
    if request.method=="GET":
        org_id=integer(request.query_params.get("organisation"),"organisation")
        branch=integer(request.query_params["branch"],"branch") if request.query_params.get("branch") else None
        selected=scope(request,org_id,branch)
        qs=journal_queryset().filter(organisation_id=org_id)
        if selected is not None:qs=qs.filter(branch_id=selected)
        if request.query_params.get("status"):qs=qs.filter(status=request.query_params["status"])
        return Response([journal_data(j) for j in qs[:120]])
    org_id=integer(request.data.get("organisation"),"organisation")
    branch_id=integer(request.data.get("branch"),"branch")
    selected=scope(request,org_id,branch_id)
    if selected!=branch_id and selected is not None:
        raise PermissionDenied("Cannot create a journal for this branch.")
    branch=models.Branch.objects.filter(pk=branch_id,organisation_id=org_id,status="active").first()
    if not branch:raise ValidationError({"branch":"An active branch in this company is required."})
    period_id=integer(request.data.get("period"),"period")
    entered_date=day(request.data.get("entry_date"),"entry_date")
    reference=text_field(request.data.get("reference"),"reference",3,65)
    description=text_field(request.data.get("description"),"description",8,1200)
    raw_lines=request.data.get("lines")
    if not isinstance(raw_lines,list) or not 2<=len(raw_lines)<=50:
        raise ValidationError({"lines":"A journal needs 2–50 accounting lines."})
    parsed=[]
    for index,line in enumerate(raw_lines,1):
        if not isinstance(line,dict):raise ValidationError({"lines":f"Line {index} must be an object."})
        account_id=integer(line.get("account"),f"lines[{index}].account")
        debit=amount(line.get("debit","0"),f"lines[{index}].debit")
        credit=amount(line.get("credit","0"),f"lines[{index}].credit")
        if (debit>0)==(credit>0):
            raise ValidationError({"lines":f"Line {index} must have exactly one positive debit or credit."})
        memo=text_field(line.get("memo",""),f"lines[{index}].memo",0,240)
        parsed.append((account_id,debit,credit,memo))
    debit_sum=sum((row[1] for row in parsed),Decimal("0"))
    credit_sum=sum((row[2] for row in parsed),Decimal("0"))
    if debit_sum<=0 or debit_sum!=credit_sum:
        raise ValidationError({"lines":f"Journal is not balanced: debit {debit_sum:.2f} / credit {credit_sum:.2f}."})
    if len({row[0] for row in parsed})<2:
        raise ValidationError({"lines":"Use at least two different posting accounts."})
    with transaction.atomic():
        period=models.AccountingPeriod.objects.select_for_update().filter(pk=period_id,organisation_id=org_id).first()
        if not period:raise ValidationError({"period":"Select a period for this company."})
        if period.locked_at:raise ValidationError({"period":"The selected accounting period is locked."})
        if entered_date.replace(day=1)!=period.month:
            raise ValidationError({"entry_date":"Journal date must be in the selected month."})
        accounts_by_id={a.pk:a for a in models.LedgerAccount.objects.filter(
            organisation_id=org_id,pk__in=[row[0] for row in parsed]
        )}
        if any(row[0] not in accounts_by_id or
               not accounts_by_id[row[0]].active or
               not accounts_by_id[row[0]].posting_allowed for row in parsed):
            raise ValidationError({"lines":"Select active posting accounts belonging to this company."})
        record=models.JournalEntry(organisation_id=org_id,branch=branch,period=period,
            reference=reference,entry_date=entered_date,description=description,created_by=request.user)
        validate(record)
        record.save()
        for index,(account_id,debit,credit,memo) in enumerate(parsed,1):
            line=models.JournalLine(journal=record,account=accounts_by_id[account_id],line_number=index,
                debit=debit,credit=credit,memo=memo)
            validate(line)
            line.save()
        audit(org_id,request.user,"draft","JournalEntry",record.pk,
              {"reference":reference,"branch_id":branch_id,"debits":f"{debit_sum:.2f}","line_count":len(parsed)})
    return Response(journal_data(journal_queryset().get(pk=record.pk)),status=201)


def _get_entry_with_period_lock(pk):
    minimal=models.JournalEntry.objects.filter(pk=pk).values("id","period_id","organisation_id").first()
    if not minimal:raise ValidationError({"journal":"Journal not found."})
    period=models.AccountingPeriod.objects.select_for_update().get(pk=minimal["period_id"])
    entry=models.JournalEntry.objects.select_for_update().get(pk=pk)
    return entry,period


@api_view(["POST"])
def post_journal(request,pk):
    minimal=models.JournalEntry.objects.filter(pk=pk).values("organisation_id").first()
    if not minimal:raise ValidationError({"journal":"Journal not found."})
    hq(request,minimal["organisation_id"])
    with transaction.atomic():
        record,period=_get_entry_with_period_lock(pk)
        if record.status!="draft":raise ValidationError({"journal":"Only a draft journal may be posted."})
        if period.locked_at:raise ValidationError({"period":"This accounting month is locked."})
        if record.entry_date>timezone.localdate():
            raise ValidationError({"entry_date":"Future-dated journals cannot be posted."})
        if record.created_by_id==request.user.pk:
            raise PermissionDenied("The journal author cannot post their own entry.")
        lines=list(record.lines.all())
        debits=sum((line.debit for line in lines),Decimal("0"))
        credits=sum((line.credit for line in lines),Decimal("0"))
        if len(lines)<2 or debits<=0 or debits!=credits or len({line.account_id for line in lines})<2:
            raise ValidationError({"lines":"Posting requires balanced debit and credit lines in at least two accounts."})
        if any(line.account.organisation_id!=record.organisation_id or
               not line.account.active or not line.account.posting_allowed for line in lines):
            raise ValidationError({"lines":"Journal contains inactive or foreign posting accounts."})
        record.status="posted";record.posted_by=request.user;record.posted_at=timezone.now()
        validate(record)
        record.save(update_fields=["status","posted_by","posted_at"])
        audit(record.organisation_id,request.user,"post","JournalEntry",pk,
              {"branch_id":record.branch_id,"debit":f"{debits:.2f}","credit":f"{credits:.2f}"})
    return Response(journal_data(record))


@api_view(["POST"])
def void_journal(request,pk):
    minimal=models.JournalEntry.objects.filter(pk=pk).values("organisation_id","created_by_id").first()
    if not minimal:raise ValidationError({"journal":"Journal not found."})
    if minimal["created_by_id"]!=request.user.pk:
        hq(request,minimal["organisation_id"])
    reason=text_field(request.data.get("reason"),"reason",8,500)
    with transaction.atomic():
        record,period=_get_entry_with_period_lock(pk)
        if record.status!="draft":raise ValidationError({"journal":"Only an unposted draft may be voided."})
        if period.locked_at:raise ValidationError({"period":"Locked months cannot change journal status."})
        if record.created_by_id==request.user.pk:
            # A draft creator may void only inside their current permitted branch.
            scope(request,record.organisation_id,record.branch_id)
        record.status="void"
        record.save(update_fields=["status"])
        audit(record.organisation_id,request.user,"void","JournalEntry",pk,{"reason":reason})
    return Response(journal_data(record))


@api_view(["POST"])
def reverse_journal(request,pk):
    minimal=models.JournalEntry.objects.filter(pk=pk).values("organisation_id").first()
    if not minimal:raise ValidationError({"journal":"Journal not found."})
    hq(request,minimal["organisation_id"])
    reason=text_field(request.data.get("reason"),"reason",8,500)
    entered_date=day(request.data.get("entry_date"),"entry_date")
    with transaction.atomic():
        # Lock the accounting month BEFORE the journal, matching posting/closing.
        # Consistent lock order avoids month↔journal deadlocks under concurrency.
        period=models.AccountingPeriod.objects.select_for_update().filter(
            organisation_id=minimal["organisation_id"],month=entered_date.replace(day=1)
        ).first()
        if not period or period.locked_at:
            raise ValidationError({"period":"Reversal requires an open accounting period for the correcting date."})
        original=models.JournalEntry.objects.select_for_update().get(pk=pk)
        if original.status!="posted":
            raise ValidationError({"journal":"Only an unreversed posted journal can be reversed."})
        if models.SupplierInvoice.objects.filter(journal=original,status="approved").exists():
            raise ValidationError({"journal":"Supplier payable postings must be corrected with a credit-note workflow; general manual reversal would desynchronize accounts payable."})
        if models.SupplierCreditNote.objects.filter(journal=original,status="approved").exists():
            raise ValidationError({"journal":"Supplier credit corrections may not be manually reversed; the credit-note source and accounts payable must remain synchronized."})
        if models.SupplierPaymentReconciliation.objects.filter(journal=original,status="confirmed").exists():
            raise ValidationError({"journal":"Posted bank supplier reconciliations require a dedicated correction workflow; manual journal reversal would desynchronize paid AP."})
        if models.SupplierBankReversal.objects.filter(journal=original,status="confirmed").exists():
            raise ValidationError({"journal":"Source-linked bank returns may not be manually reversed: investigate and initiate a new bank-evidenced payment instruction."})
        if models.SupplierBankFee.objects.filter(journal=original,status="confirmed").exists():
            raise ValidationError({"journal":"Posted source-linked bank fees cannot be reversed with a generic journal; use a separately evidenced bank-charge correction process."})
        if models.SupplierBankFeeRefund.objects.filter(journal=original,status="confirmed").exists():
            raise ValidationError({"journal":"Posted bank fee refund journals are immutable source-linked evidence and cannot be reversed generically."})
        if entered_date < original.entry_date:
            raise ValidationError({"entry_date":"A reversing entry cannot precede the original journal date."})
        if original.posted_by_id==request.user.pk:
            raise PermissionDenied("A journal's posting officer cannot reverse their own posting.")
        if entered_date>timezone.localdate():
            raise ValidationError({"entry_date":"Future-dated reversals cannot be posted."})
        reverse=models.JournalEntry(
            organisation=original.organisation,branch=original.branch,period=period,
            entry_date=entered_date,reference=f"RV-{original.pk}-{entered_date.strftime('%Y%m%d')}",
            description=f"Reversal of {original.reference}: {reason}",
            status="posted",created_by=request.user,posted_by=request.user,
            posted_at=timezone.now(),reversal_of=original,
        )
        validate(reverse)
        reverse.save()
        for index,line in enumerate(original.lines.all(),1):
            opposite=models.JournalLine(
                journal=reverse,account=line.account,line_number=index,
                memo=f"Reverse {line.memo}"[:240],debit=line.credit,credit=line.debit
            )
            validate(opposite)
            opposite.save()
        original.status="reversed"
        original.save(update_fields=["status"])
        audit(original.organisation_id,request.user,"reverse","JournalEntry",original.pk,
              {"reversing_entry_id":reverse.pk,"reason":reason,
               "branch_id":original.branch_id,"original_reference":original.reference})
    return Response(journal_data(journal_queryset().get(pk=reverse.pk)),status=201)


def report_base(request):
    org_id=integer(request.query_params.get("organisation"),"organisation")
    branch=integer(request.query_params["branch"],"branch") if request.query_params.get("branch") else None
    selected=scope(request,org_id,branch)
    queryset=models.JournalLine.objects.filter(
        journal__organisation_id=org_id,journal__status__in=POSTED_STATUSES
    )
    if selected is not None:queryset=queryset.filter(journal__branch_id=selected)
    return org_id,selected,queryset


@api_view(["GET"])
def trial_balance(request):
    org_id,selected,base=report_base(request)
    as_of=day(request.query_params.get("as_of",timezone.localdate().isoformat()),"as_of")
    rows=base.filter(journal__entry_date__lte=as_of).values(
        "account_id","account__code","account__name","account__type"
    ).annotate(debit_total=Sum("debit"),credit_total=Sum("credit")).order_by("account__code")
    result=[];all_debits=Decimal("0");all_credits=Decimal("0")
    for row in rows:
        debit=row["debit_total"] or Decimal("0")
        credit=row["credit_total"] or Decimal("0")
        net=debit-credit
        all_debits+=debit;all_credits+=credit
        result.append({
            "account":row["account_id"],"code":row["account__code"],
            "name":row["account__name"],"type":row["account__type"],
            "debit":f"{max(net,Decimal('0')):.2f}",
            "credit":f"{max(-net,Decimal('0')):.2f}",
            "movement_debit":f"{debit:.2f}","movement_credit":f"{credit:.2f}",
        })
    debit_balance=sum((Decimal(row["debit"]) for row in result),Decimal("0"))
    credit_balance=sum((Decimal(row["credit"]) for row in result),Decimal("0"))
    return Response({
        "organisation":org_id,"branch":selected,"as_of":as_of.isoformat(),
        "accounts":result,"totals":{
            "debit":f"{debit_balance:.2f}","credit":f"{credit_balance:.2f}",
            "movement_debit":f"{all_debits:.2f}","movement_credit":f"{all_credits:.2f}",
            "balanced":debit_balance==credit_balance,
        },
        "basis":"posted_general_ledger_only",
    })


@api_view(["GET"])
def income_statement(request):
    org_id,selected,base=report_base(request)
    start=day(request.query_params.get("from"),"from")
    end=day(request.query_params.get("to"),"to")
    if start>end:raise ValidationError({"to":"End date must not precede start date."})
    qs=base.filter(journal__entry_date__range=(start,end),account__type__in=("revenue","expense"))
    rows=qs.values("journal__branch_id","journal__branch__name","account__type").annotate(
        debit_total=Sum("debit"),credit_total=Sum("credit")
    ).order_by("journal__branch__name","account__type")
    branches={}
    for row in rows:
        branch_id=row["journal__branch_id"]
        branch=branches.setdefault(branch_id,{
            "branch":branch_id,"name":row["journal__branch__name"],
            "revenue":Decimal("0"),"expenses":Decimal("0"),
        })
        debit=row["debit_total"] or Decimal("0")
        credit=row["credit_total"] or Decimal("0")
        if row["account__type"]=="revenue":branch["revenue"]+=credit-debit
        else:branch["expenses"]+=debit-credit
    results=[]
    for obj in sorted(branches.values(),key=lambda x:x["name"]):
        results.append({
            "branch":obj["branch"],"name":obj["name"],
            "revenue":f"{obj['revenue']:.2f}","expenses":f"{obj['expenses']:.2f}",
            "net_result":f"{obj['revenue']-obj['expenses']:.2f}",
        })
    rev=sum((b["revenue"] for b in branches.values()),Decimal("0"))
    expense=sum((b["expenses"] for b in branches.values()),Decimal("0"))
    return Response({
        "organisation":org_id,"branch":selected,"from":start.isoformat(),"to":end.isoformat(),
        "branches":results,
        "totals":{"revenue":f"{rev:.2f}","expenses":f"{expense:.2f}","net_result":f"{rev-expense:.2f}"},
        "basis":"posted_general_ledger_only",
    })
