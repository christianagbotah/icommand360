"""Internal contract-specific targets, not automatic external notification."""
from datetime import timedelta
from django.db import transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from .branch_access import management_scopes
from .control_room_reporting_views import day,positive,reply,GHANA
from .models import AuditEvent,Client,Contract,ContractResponseTarget

ROLES={"admin","executive","operations","supervisor"}
EDIT={"admin","executive","operations"}
SEVERITIES={"critical","high","medium","low"}


def contracts(user,roles):
    orgs,branches=management_scopes(user,roles)
    return Contract.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__isnull=False,branch__organisation_id=F("organisation_id"),
        client__organisation_id=F("organisation_id"),client__branch_id=F("branch_id"))


def row(p):
    return {"id":p.pk,"contract":p.contract_id,"contract_number":p.contract.contract_number,
        "client":p.contract.client.name,"severity":p.severity,"effective_from":p.effective_from.isoformat(),
        "effective_until":p.effective_until.isoformat(),"acknowledge_minutes":p.acknowledge_minutes,
        "response_minutes":p.response_minutes,"reason":p.reason}


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def targets(request):
    if request.method=="GET":
        org=positive(request.query_params.get("organisation"),"organisation")
        raw=request.query_params.get("branch")
        qs=contracts(request.user,ROLES).filter(organisation_id=org)
        editable=contracts(request.user,EDIT).filter(organisation_id=org)
        if raw is not None:
            branch=positive(raw,"branch");qs=qs.filter(branch_id=branch);editable=editable.filter(branch_id=branch)
        rows=ContractResponseTarget.objects.filter(contract_id__in=qs.values("pk")).select_related("contract__client").order_by("-effective_from","-pk")
        page=positive(request.query_params.get("page","1"),"page",100000)
        options=editable.filter(status="active",branch__status="active",ends_on__gte=timezone.localdate(timezone=GHANA)+timedelta(days=1)).select_related("client","branch").order_by("contract_number")
        return reply({"results":[row(p) for p in rows[(page-1)*25:page*25]],"total":rows.count(),"page":page,
            "contracts":[{"id":c.pk,"number":c.contract_number,"client":c.client.name,"branch":c.branch.name} for c in options[:100]],
            "notice":"Internal planning targets for new cases only. No external dispatch or contractual compliance certification."})
    d=request.data
    if not isinstance(d,dict):raise ValidationError({"detail":"Submit JSON."})
    pk,ack,response=d.get("contract"),d.get("acknowledge_minutes"),d.get("response_minutes")
    severity,reason=d.get("severity"),d.get("reason")
    if type(pk) is not int or not 1<=pk<2**63 or type(ack) is not int or type(response) is not int or not 1<=ack<=1440 or not ack<=response<=2880 or not isinstance(severity,str) or severity not in SEVERITIES or not isinstance(reason,str) or not 10<=len(reason.strip())<=700:
        raise ValidationError({"detail":"Provide contract, severity, valid minute targets and documented rationale."})
    start,end=day(d.get("effective_from"),"effective_from"),day(d.get("effective_until"),"effective_until")
    today=timezone.localdate(timezone=GHANA)
    if start<=today or end<start:raise ValidationError({"detail":"Targets start on a future Ghana calendar day."})
    with transaction.atomic():
        c=contracts(request.user,EDIT).filter(pk=pk,status="active",branch__status="active").first()
        if c is None:return reply({"detail":"Contract not found."},404)
        Client.objects.select_for_update().get(pk=c.client_id)
        c=contracts(request.user,EDIT).select_for_update(of=("self",)).filter(pk=pk,status="active",branch__status="active").first()
        if c is None:return reply({"detail":"Contract changed."},409)
        if start<c.starts_on or end>c.ends_on:return reply({"detail":"Target dates must lie within the active contract."},400)
        if ContractResponseTarget.objects.filter(contract__organisation_id=c.organisation_id,contract__branch_id=c.branch_id,
                contract__client_id=c.client_id,severity=severity,effective_from__lte=end,effective_until__gte=start).exists():
            return reply({"detail":"An overlapping client severity target already exists. Review its effective period."},409)
        p=ContractResponseTarget.objects.create(contract=c,severity=severity,effective_from=start,effective_until=end,
            acknowledge_minutes=ack,response_minutes=response,reason=reason.strip(),created_by=request.user)
        AuditEvent.objects.create(organisation_id=c.organisation_id,actor=request.user,resource="ContractResponseTarget",resource_id=str(p.pk),
            action="contract_response_target_created",changes={"branch_id":c.branch_id,"contract_id":c.pk,"client_id":c.client_id,
                "severity":severity,"effective_from":start.isoformat(),"effective_until":end.isoformat(),"acknowledge_minutes":ack,
                "response_minutes":response,"reason":p.reason,"future_only":True,"external_dispatch":False})
        return reply(row(p),201)
