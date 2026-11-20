import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from django.utils import timezone
from rest_framework import filters, permissions, serializers as drf_serializers, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from . import models, serializers


MANAGEMENT_ROLES = {"admin", "executive", "hr", "finance", "operations"}
FULL_ROLES = {"admin", "executive"}


@require_GET
def health(request):
    return JsonResponse({"status": "ok", "service": "icommand360-api"})


@require_GET
@ensure_csrf_cookie
def csrf_cookie(request):
    return JsonResponse({"csrf": "ready"})


@require_POST
@csrf_protect
def login_view(request):
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"detail": "Invalid request."}, status=400)
    username = data.get("username", "")
    password = data.get("password", "")
    if not isinstance(username, str) or not isinstance(password, str):
        return JsonResponse({"detail": "Invalid credentials."}, status=400)
    user = authenticate(request, username=username, password=password)
    if user is None or not user.is_active:
        return JsonResponse({"detail": "Incorrect username or password."}, status=401)
    if not user.is_superuser and not models.AccessGrant.objects.filter(user=user).exists():
        return JsonResponse({"detail": "No access has been granted to this account."}, status=403)
    login(request, user)
    return JsonResponse({"ok": True})


@require_POST
@csrf_protect
def logout_view(request):
    logout(request)
    return JsonResponse({"ok": True})


def org_ids(user, roles=None):
    if not user.is_authenticated:
        return []
    if user.is_superuser:
        return list(models.Organisation.objects.values_list("id", flat=True))
    grants = models.AccessGrant.objects.filter(
        user=user, region__isnull=True, site__isnull=True, client__isnull=True)
    if roles:
        grants = grants.filter(role__in=roles)
    return list(grants.values_list("organisation_id", flat=True).distinct())


def ensure_org_access(user, organisation_id, roles):
    if organisation_id not in org_ids(user, roles):
        raise PermissionDenied("Insufficient permission for this organisation.")


class ScopedViewSet(viewsets.ModelViewSet):
    # Broad management endpoints are granted ONLY to organisation-wide roles.
    # Regional, site, and client grants cannot escalate to full enterprise access.
    model = None
    module_roles = FULL_ROLES
    edit_roles = FULL_ROLES
    filterset_fields = []
    ordering = ["-id"]

    def get_queryset(self):
        if self.model is None:
            return models.Organisation.objects.none()
        keys = org_ids(self.request.user, self.module_roles)
        qs = self.model.objects.all()
        if self.model is models.Organisation:
            return qs.filter(id__in=keys).order_by('-id')
        if self.model is models.ShiftAssignment:
            return qs.filter(shift__organisation_id__in=keys).select_related("shift", "employee", "shift__site").order_by("-id")
        return qs.filter(organisation_id__in=keys).order_by('-id')

    def get_serializer_context(self):
        return super().get_serializer_context()

    def check_write_scope(self, instance, validated_data):
        allowed = org_ids(self.request.user, self.edit_roles)
        if not allowed:
            raise PermissionDenied("You cannot modify these records.")
        # For updates, don't allow a record to be transferred to another organisation.
        organisation_id = getattr(instance, "organisation_id", None)
        if self.model is models.ShiftAssignment:
            shift = validated_data.get("shift", getattr(instance, "shift", None))
            organisation_id = shift.organisation_id if shift else None
        if self.model is models.Organisation:
            organisation_id = instance.pk
        if organisation_id not in allowed:
            raise PermissionDenied("You cannot modify records in this organisation.")
        if self.model not in (models.ShiftAssignment, models.Organisation):
            org = validated_data.get("organisation")
            if org and org.pk != organisation_id:
                raise PermissionDenied("Organisation cannot be changed.")

    @transaction.atomic
    def perform_create(self, serializer):
        roles = org_ids(self.request.user, self.edit_roles)
        org = serializer.validated_data.get("organisation")
        if self.model is models.ShiftAssignment:
            org = serializer.validated_data.get("shift").organisation
        if org is None or org.pk not in roles:
            raise PermissionDenied("No permission to create this record.")
        instance = serializer.save()
        self._validate_and_audit(instance, "create", serializer.validated_data)

    @transaction.atomic
    def perform_update(self, serializer):
        current = self.get_object()
        self.check_write_scope(current, serializer.validated_data)
        instance = serializer.save()
        self._validate_and_audit(instance, "update", serializer.validated_data)

    @transaction.atomic
    def perform_destroy(self, instance):
        self.check_write_scope(instance, {})
        organisation_id = instance.shift.organisation_id if self.model is models.ShiftAssignment else instance.organisation_id
        models.AuditEvent.objects.create(
            organisation_id=organisation_id, actor=self.request.user,
            action="delete", resource=self.model.__name__, resource_id=str(instance.pk),
            changes={"deleted": True})
        instance.delete()

    def _validate_and_audit(self, instance, action, changed):
        try:
            instance.full_clean()
        except DjangoValidationError as error:
            raise ValidationError(error.message_dict if hasattr(error, "message_dict") else error.messages)
        organisation_id = instance.shift.organisation_id if self.model is models.ShiftAssignment else instance.organisation_id
        models.AuditEvent.objects.create(
            organisation_id=organisation_id, actor=self.request.user, action=action,
            resource=self.model.__name__, resource_id=str(instance.pk),
            changes={"fields": sorted(changed.keys())})


class OrganisationViewSet(ScopedViewSet):
    model = models.Organisation
    serializer_class = serializers.OrganisationSerializer
    module_roles = MANAGEMENT_ROLES
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        # The organisation name and visual identity are safe for its own staff
        # even when access is limited to a region, site or individual client.
        if self.request.user.is_superuser:
            return models.Organisation.objects.all().order_by("-id")
        return models.Organisation.objects.filter(
            access_grants__user=self.request.user
        ).distinct().order_by("-id")


class RegionViewSet(ScopedViewSet):
    model = models.Region
    serializer_class = serializers.RegionSerializer
    module_roles = MANAGEMENT_ROLES
    http_method_names = ["get", "head", "options"]


class ClientViewSet(ScopedViewSet):
    model = models.Client
    serializer_class = serializers.ClientSerializer
    module_roles = {"admin", "executive", "operations", "finance"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["status", "industry", "organisation"]


class SiteViewSet(ScopedViewSet):
    model = models.Site
    serializer_class = serializers.SiteSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["region", "client", "status", "organisation"]


class ContractViewSet(ScopedViewSet):
    model = models.Contract
    serializer_class = serializers.ContractSerializer
    module_roles = {"admin", "executive", "finance", "operations"}
    edit_roles = {"admin", "executive", "finance"}
    filterset_fields = ["client", "status", "organisation"]


class EmployeeViewSet(ScopedViewSet):
    model = models.Employee
    serializer_class = serializers.EmployeeSerializer
    module_roles = {"admin", "executive", "hr", "operations"}
    edit_roles = {"admin", "executive", "hr"}
    filterset_fields = ["role", "status", "region", "organisation"]


class DeploymentViewSet(ScopedViewSet):
    model = models.Deployment
    serializer_class = serializers.DeploymentSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["site", "employee", "status", "organisation"]


class ShiftViewSet(ScopedViewSet):
    model = models.Shift
    serializer_class = serializers.ShiftSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["site", "organisation"]


class ShiftAssignmentViewSet(ScopedViewSet):
    model = models.ShiftAssignment
    serializer_class = serializers.ShiftAssignmentSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["attendance", "employee", "shift"]


class IncidentViewSet(ScopedViewSet):
    model = models.Incident
    serializer_class = serializers.IncidentSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["site", "status", "severity", "organisation"]


class InvoiceViewSet(ScopedViewSet):
    model = models.Invoice
    serializer_class = serializers.InvoiceSerializer
    module_roles = {"admin", "executive", "finance"}
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["organisation", "client", "status"]


class PayrollRunViewSet(ScopedViewSet):
    model = models.PayrollRun
    serializer_class = serializers.PayrollRunSerializer
    module_roles = {"admin", "executive", "finance", "hr"}
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["organisation", "status"]


@api_view(["GET"])
def me(request):
    user = request.user
    grants = list(models.AccessGrant.objects.filter(user=user).select_related("organisation").values(
        "organisation_id", "organisation__name", "role", "region_id", "client_id", "site_id"))
    employee = models.Employee.objects.filter(user=user).first()
    return Response({
        "username": user.get_username(),
        "is_superuser": user.is_superuser,
        "grants": grants,
        "employee": serializers.EmployeeSerializer(employee).data if employee else None,
    })


@api_view(["GET"])
def my_shifts(request):
    employee = models.Employee.objects.filter(user=request.user).first()
    qs = models.ShiftAssignment.objects.none()
    if employee:
        qs = models.ShiftAssignment.objects.filter(employee=employee).select_related(
            "shift", "shift__site", "employee").order_by("-shift__starts_at")[:80]
    return Response(serializers.ShiftAssignmentSerializer(qs, many=True).data)


@api_view(["GET"])
def my_payslips(request):
    employee = models.Employee.objects.filter(user=request.user).first()
    qs = models.Payslip.objects.none()
    if employee:
        qs = models.Payslip.objects.filter(employee=employee, payroll_run__status="paid").order_by(
            "-payroll_run__period_month")[:24]
    return Response(serializers.PayslipSerializer(qs, many=True).data)


@api_view(["GET"])
def overview(request):
    permitted = org_ids(request.user, MANAGEMENT_ROLES)
    if not permitted:
        raise PermissionDenied("Executive overview is restricted to authorised management.")
    raw = request.query_params.get("organisation_id", "")
    try:
        organisation_id = int(raw) if raw else permitted[0]
    except (ValueError, TypeError):
        raise ValidationError({"organisation_id": "Must be a valid integer."})
    if organisation_id not in permitted:
        raise PermissionDenied("No dashboard access for this organisation.")
    now = timezone.now()
    today = timezone.localdate()
    employees = models.Employee.objects.filter(organisation_id=organisation_id, status="active")
    sites = models.Site.objects.filter(organisation_id=organisation_id, status="active")
    incidents = models.Incident.objects.filter(organisation_id=organisation_id, status__in=["open", "investigating"])
    contracts = models.Contract.objects.filter(organisation_id=organisation_id, status="active")
    invoices = models.Invoice.objects.filter(
        organisation_id=organisation_id, status__in=["issued", "part_paid"]).prefetch_related("payments")
    unpaid = sum((max(Decimal("0"), inv.total - sum((p.amount for p in inv.payments.all()), Decimal("0"))) for inv in invoices), Decimal("0"))
    upcoming = list(contracts.filter(
        ends_on__gte=today, ends_on__lte=today + timedelta(days=60)).select_related("client").order_by("ends_on")[:12])
    region_summary = list(models.Region.objects.filter(organisation_id=organisation_id).annotate(
        active_employees=Count("employee", filter=Q(employee__status="active"), distinct=True),
        active_sites=Count("sites", filter=Q(sites__status="active"), distinct=True)
    ).values("id", "name", "active_employees", "active_sites").order_by("name"))
    recent_incidents = list(incidents.select_related("site").order_by("-occurred_at").values(
        "id", "reference", "title", "severity", "status", "site__name", "occurred_at")[:8])
    return Response({
        "organisation_id": organisation_id,
        "as_of": now,
        "metrics": {
            "clients": models.Client.objects.filter(organisation_id=organisation_id, status="active").count(),
            "sites": sites.count(),
            "active_staff": employees.count(),
            "guards": employees.filter(role="guard").count(),
            "supervisors": employees.filter(role="supervisor").count(),
            "control_room": employees.filter(role="control_room").count(),
            "active_deployments": models.Deployment.objects.filter(organisation_id=organisation_id, status="active").count(),
            "active_contracts": contracts.count(),
            "open_incidents": incidents.count(),
            "shifts_today": models.Shift.objects.filter(organisation_id=organisation_id, starts_at__date=today).count(),
            "outstanding_receivables": str(unpaid),
            "currency": "GHS",
        },
        "regions": region_summary,
        "renewals": [{"id": c.id, "client": c.client.name, "title": c.title, "ends_on": c.ends_on, "contract_number": c.contract_number} for c in upcoming],
        "incidents": recent_incidents,
    })


@api_view(["GET"])
def region_supervision(request):
    """Region management drilldown for organisation-wide authorised operations staff."""
    try:
        region_id = int(request.query_params.get("region_id", ""))
    except (TypeError, ValueError):
        raise ValidationError({"region_id": "A valid region ID is required."})
    region = models.Region.objects.filter(
        id=region_id,
        organisation_id__in=org_ids(request.user, {"admin", "executive", "operations", "hr"})
    ).first()
    if region is None:
        raise PermissionDenied("Not authorised to inspect this region.")
    supervisors = models.Employee.objects.filter(
        organisation=region.organisation, status="active", role="supervisor"
    ).filter(Q(region=region) | Q(supervised_deployments__site__region=region)).distinct().order_by("last_name")
    result = []
    for manager in supervisors:
        deployments = models.Deployment.objects.filter(
            organisation=region.organisation, supervisor=manager,
            site__region=region, status="active"
        ).select_related("employee", "site", "site__client")
        direct_reports = models.Employee.objects.filter(
            organisation=region.organisation, supervisor=manager, status="active", region=region
        )
        team = {}
        for dep in deployments:
            team[dep.employee_id] = {
                "id": dep.employee_id, "employee_number": dep.employee.employee_number,
                "name": dep.employee.full_name, "site": dep.site.name,
                "client": dep.site.client.name,
            }
        for officer in direct_reports:
            team.setdefault(officer.pk, {"id": officer.pk, "employee_number": officer.employee_number,
                "name": officer.full_name, "site": None, "client": None})
        result.append({
            "id": manager.id, "employee_number": manager.employee_number,
            "name": manager.full_name, "phone": manager.phone,
            "active_team_size": len(team), "team": list(team.values())
        })
    return Response({
        "region_id": region.pk, "region": region.name,
        "supervisor_count": len(result), "supervisors": result,
    })


@api_view(["GET"])
def client_account(request):
    """Read-only per-client contracted value, billing/collection and deployment view."""
    try:
        client_id = int(request.query_params.get("client_id", ""))
    except (TypeError, ValueError):
        raise ValidationError({"client_id": "A valid client ID is required."})
    client = models.Client.objects.filter(
        id=client_id,
        organisation_id__in=org_ids(request.user, {"admin", "executive", "finance"})
    ).first()
    if client is None:
        raise PermissionDenied("Not authorised to inspect this client account.")
    active_contracts = models.Contract.objects.filter(client=client, status="active")
    invoice_qs = models.Invoice.objects.filter(client=client).exclude(status__in=["draft", "void"]).prefetch_related("payments")
    invoiced = Decimal("0")
    paid = Decimal("0")
    outstanding = Decimal("0")
    for invoice in invoice_qs:
        settled = sum((payment.amount for payment in invoice.payments.all()), Decimal("0"))
        invoiced += invoice.total
        paid += settled
        outstanding += max(Decimal("0"), invoice.total - settled)
    sites = models.Site.objects.filter(client=client).select_related("region")
    deployments = models.Deployment.objects.filter(
        site__client=client, status="active").select_related("site")
    headcount_by_site = {}
    for deployment in deployments:
        headcount_by_site[deployment.site_id] = headcount_by_site.get(deployment.site_id, 0) + 1
    return Response({
        "client": {"id": client.id, "name": client.name, "status": client.status},
        "currency": "GHS",
        "active_contracts": active_contracts.count(),
        "monthly_contracted_value": str(active_contracts.aggregate(total=Sum("monthly_value"))["total"] or Decimal("0")),
        "issued_invoices_total": str(invoiced),
        "payments_recorded": str(paid),
        "outstanding": str(outstanding),
        "sites": [{"id":site.id, "name":site.name, "region":site.region.name,
                   "required_headcount":site.required_headcount,
                   "active_deployments":headcount_by_site.get(site.id, 0)} for site in sites],
    })
