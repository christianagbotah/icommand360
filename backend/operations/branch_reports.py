"""Branch-aware operational dashboards; read-only financial indicators, not a general ledger."""
from datetime import timedelta
from decimal import Decimal
from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from . import models
from .branch_access import management_scopes, dashboard_scope
from .receivable_reminder_views import recorded_summary


def selection(request, roles):
    allowed_orgs,allowed_branches = management_scopes(request.user, roles)
    raw=request.query_params.get("organisation_id","")
    try:
        org_id=int(raw) if raw else (allowed_orgs[0] if allowed_orgs else (
            models.Branch.objects.filter(id__in=allowed_branches).values_list("organisation_id",flat=True).first()))
        branch_raw=request.query_params.get("branch_id","")
        branch_id=int(branch_raw) if branch_raw not in ("",None) else None
    except (TypeError,ValueError):
        raise ValidationError({"organisation_id":"Choose a valid organisation and branch."})
    if not org_id:
        raise PermissionDenied("No reporting permission is configured.")
    return org_id,dashboard_scope(request.user,org_id,branch_id,roles)


def organisation_metrics(org_id,branch_id):
    def pick(model,**filters):
        kw={"organisation_id":org_id}
        if branch_id is not None: kw["branch_id"]=branch_id
        return model.objects.filter(**kw).filter(**filters)
    active_people=pick(models.Employee,status="active")
    sites=pick(models.Site,status="active")
    open_cases=pick(models.Incident,status__in=["open","investigating"])
    contracts=pick(models.Contract,status="active")
    bills=pick(models.Invoice,status__in=["issued","part_paid","paid"])
    financial=recorded_summary(bills)
    return {
        "clients":pick(models.Client,status="active").count(),
        "sites":sites.count(),
        "active_staff":active_people.count(),
        "guards":active_people.filter(role="guard").count(),
        "supervisors":active_people.filter(role="supervisor").count(),
        "control_room":active_people.filter(role="control_room").count(),
        "active_deployments":pick(models.Deployment,status="active").count(),
        "active_contracts":contracts.count(),
        "open_incidents":open_cases.count(),
        "shifts_today":pick(models.Shift,starts_at__date=timezone.localdate()).count(),
        "outstanding_receivables":financial["outstanding"],
        "receivables_reconciliation_required":financial["reconciliation_required"],
        "currency":"GHS",
    }


@api_view(["GET"])
def overview(request):
    org_id,branch_id=selection(request,{"admin","executive","operations","hr","finance"})
    active_contracts=models.Contract.objects.filter(organisation_id=org_id,status="active")
    incidents=models.Incident.objects.filter(organisation_id=org_id,status__in=["open","investigating"])
    if branch_id is not None:
        active_contracts=active_contracts.filter(branch_id=branch_id)
        incidents=incidents.filter(branch_id=branch_id)
    now=timezone.now();today=timezone.localdate()
    emp_filter=Q(employee__status="active")
    site_filter=Q(sites__status="active")
    if branch_id is not None:
        emp_filter &= Q(employee__branch_id=branch_id)
        site_filter &= Q(sites__branch_id=branch_id)
    regions=list(models.Region.objects.filter(organisation_id=org_id).annotate(
        active_employees=Count("employee",filter=emp_filter,distinct=True),
        active_sites=Count("sites",filter=site_filter,distinct=True)
    ).values("id","name","active_employees","active_sites").order_by("name"))
    renewals=list(active_contracts.filter(ends_on__gte=today,ends_on__lte=today+timedelta(days=60))
        .select_related("client").order_by("ends_on")[:12])
    recent=list(incidents.select_related("site").order_by("-occurred_at").values(
        "id","reference","title","severity","status","site__name","occurred_at")[:8])
    # Corporate staff can compare all branches; branch staff see only their branch.
    orgwide,branch_ids=management_scopes(request.user,{"admin","executive","operations","hr","finance"})
    branch_list=models.Branch.objects.filter(organisation_id=org_id,status="active")
    if org_id not in orgwide:branch_list=branch_list.filter(id__in=branch_ids)
    branch_stats=[{
        "id":b.id,"name":b.name,"code":b.code,"is_head_office":b.is_head_office,
        "metrics":organisation_metrics(org_id,b.id)
    } for b in branch_list.order_by("-is_head_office","name")]
    return Response({
        "organisation_id":org_id,
        "branch_id":branch_id,
        "scope":"head_office_consolidated" if branch_id is None else "branch",
        "as_of":now,
        "metrics":organisation_metrics(org_id,branch_id),
        "branches":branch_stats,
        "regions":regions,
        "renewals":[{"id":c.id,"client":c.client.name,"title":c.title,"ends_on":c.ends_on,"contract_number":c.contract_number} for c in renewals],
        "incidents":recent,
    })


@api_view(["GET"])
def region_supervision(request):
    try: region_id=int(request.query_params.get("region_id",""))
    except (ValueError,TypeError):raise ValidationError({"region_id":"A valid region ID is required."})
    org_id,branch_id=selection(request,{"admin","executive","operations","hr"})
    region=models.Region.objects.filter(pk=region_id,organisation_id=org_id).first()
    if not region:raise PermissionDenied("This region is outside your organisation.")
    employee_qs=models.Employee.objects.filter(organisation_id=org_id,status="active",role="supervisor").filter(
        Q(region=region)|Q(supervised_deployments__site__region=region))
    if branch_id is not None:employee_qs=employee_qs.filter(branch_id=branch_id)
    result=[]
    for supervisor in employee_qs.distinct().order_by("last_name","first_name"):
        deps=models.Deployment.objects.filter(organisation_id=org_id,supervisor=supervisor,
            site__region=region,status="active").select_related("employee","site","site__client")
        direct=models.Employee.objects.filter(organisation_id=org_id,supervisor=supervisor,
            status="active",region=region)
        if branch_id is not None:
            deps=deps.filter(branch_id=branch_id)
            direct=direct.filter(branch_id=branch_id)
        team={}
        for dep in deps:
            team[dep.employee_id]={"id":dep.employee_id,"employee_number":dep.employee.employee_number,
                "name":dep.employee.full_name,"site":dep.site.name,"client":dep.site.client.name}
        for officer in direct:
            team.setdefault(officer.pk,{"id":officer.pk,"employee_number":officer.employee_number,
                "name":officer.full_name,"site":None,"client":None})
        result.append({"id":supervisor.pk,"employee_number":supervisor.employee_number,
            "name":supervisor.full_name,"phone":supervisor.phone,"active_team_size":len(team),
            "team":list(team.values())})
    return Response({"region_id":region.pk,"region":region.name,
        "branch_id":branch_id,"supervisor_count":len(result),"supervisors":result})


@api_view(["GET"])
def client_account(request):
    try: client_id=int(request.query_params.get("client_id",""))
    except (ValueError,TypeError):raise ValidationError({"client_id":"A valid client ID is required."})
    orgwide,branches=management_scopes(request.user,{"admin","executive","finance"})
    client=models.Client.objects.filter(pk=client_id,branch__isnull=False,
        branch__organisation_id=F("organisation_id")).filter(
        Q(organisation_id__in=orgwide)|Q(branch_id__in=branches)).first()
    if not client:raise PermissionDenied("Client account access denied.")
    contracts=models.Contract.objects.filter(client=client,status="active",branch_id=client.branch_id,
        organisation_id=client.organisation_id)
    invoices=models.Invoice.objects.filter(client=client,branch_id=client.branch_id,
        organisation_id=client.organisation_id,status__in=("issued","part_paid","paid"))
    financial=recorded_summary(invoices)
    sites=models.Site.objects.filter(client=client,branch_id=client.branch_id,organisation_id=client.organisation_id,
        region__organisation_id=client.organisation_id).select_related("region")
    deps=models.Deployment.objects.filter(site_id__in=sites.values("pk"),branch_id=client.branch_id,
        organisation_id=client.organisation_id,employee__organisation_id=client.organisation_id,
        employee__branch_id=client.branch_id,status="active")
    counts={}
    for dep in deps:counts[dep.site_id]=counts.get(dep.site_id,0)+1
    return Response({"client":{"id":client.id,"name":client.name,"status":client.status},
        "branch_id":client.branch_id,"currency":"GHS","active_contracts":contracts.count(),
        "monthly_contracted_value":str(contracts.aggregate(total=Sum("monthly_value"))["total"] or Decimal("0")),
        "issued_invoices_total":financial["invoiced"],"payments_recorded":financial["recorded"],"outstanding":financial["outstanding"],
        "reconciliation_required":financial["reconciliation_required"],
        "sites":[{"id":site.pk,"name":site.name,"region":site.region.name,
            "required_headcount":site.required_headcount,
            "active_deployments":counts.get(site.pk,0)} for site in sites]})
