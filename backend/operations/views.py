import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Exists, F, Prefetch, Q, Sum
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from django.utils import timezone
from rest_framework import filters, permissions, serializers as drf_serializers, viewsets
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from . import models, serializers
from .branch_access import corporate_orgs, managed_branch_ids, management_scopes, dashboard_scope, permitted_branch
from . import tenant_provisioning as admission
from .receivable_reminder_views import invoices as scoped_invoices,invoice_payment_problems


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
@never_cache
def login_view(request):
    try:
        if len(request.body)>16384:
            return JsonResponse({"detail": "Invalid request."}, status=400)
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"detail": "Invalid request."}, status=400)
    if not isinstance(data,dict):
        return JsonResponse({"detail": "Invalid request."}, status=400)
    username = data.get("username", "")
    password = data.get("password", "")
    if not isinstance(username, str) or not isinstance(password, str) or len(username)>150 or len(password)>4096:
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
    # Legacy-compatible alias: *corporate only*. Branch grants never become HQ grants.
    return corporate_orgs(user, roles)


def ensure_org_access(user, organisation_id, roles):
    if organisation_id not in org_ids(user, roles):
        raise PermissionDenied("Insufficient corporate permission for this organisation.")


class ScopedViewSet(viewsets.ModelViewSet):
    """Scoped branch access, with separate corporate/HQ grants."""
    model = None
    module_roles = FULL_ROLES
    edit_roles = FULL_ROLES
    filterset_fields = []
    ordering = ["-id"]

    def get_queryset(self):
        if self.model is None:
            return models.Organisation.objects.none()
        corporate, branches = management_scopes(self.request.user, self.module_roles)
        if self.model is models.Organisation:
            return models.Organisation.objects.filter(id__in=corporate).order_by("-id")
        if self.model is models.Branch:
            return models.Branch.objects.filter(
                Q(organisation_id__in=corporate) | Q(id__in=branches)
            ).distinct().order_by("-id")
        if self.model is models.Region:
            related = models.Branch.objects.filter(id__in=branches, region__isnull=False).values_list("region_id",flat=True)
            other = models.Site.objects.filter(branch_id__in=branches).values_list("region_id",flat=True)
            return models.Region.objects.filter(
                Q(organisation_id__in=corporate) | Q(id__in=related) | Q(id__in=other)
            ).distinct().order_by("-id")
        if self.model is models.ShiftAssignment:
            return models.ShiftAssignment.objects.filter(
                Q(shift__organisation_id__in=corporate) | Q(shift__branch_id__in=branches)
            ).select_related("shift","employee","shift__site").distinct().order_by("-id")
        return self.model.objects.filter(
            Q(organisation_id__in=corporate) | Q(branch_id__in=branches)
        ).distinct().order_by("-id")

    def _scope(self, instance):
        if self.model is models.ShiftAssignment:
            return instance.shift.organisation_id, instance.shift.branch_id
        if self.model is models.Branch:
            return instance.organisation_id, instance.pk
        if self.model is models.Region:
            return instance.organisation_id, None
        return instance.organisation_id, instance.branch_id

    def check_write_scope(self, instance, validated_data):
        org_id, old_branch_id = self._scope(instance)
        corporate, branches = management_scopes(self.request.user, self.edit_roles)
        if self.model in (models.Branch, models.Region):
            if org_id not in corporate:
                raise PermissionDenied("Only head office may manage branches and regions.")
        elif org_id not in corporate and old_branch_id not in branches:
            raise PermissionDenied("This record is outside your branch permissions.")
        # Explicitly disallow re-parenting other-branch objects, even on PATCH.
        if self.model is models.ShiftAssignment:
            updated_shift = validated_data.get("shift", instance.shift)
            new_org_id,new_branch_id = updated_shift.organisation_id,updated_shift.branch_id
        elif self.model in (models.Branch, models.Region):
            new_org_id = validated_data.get("organisation", instance.organisation).pk
            new_branch_id = instance.pk if self.model is models.Branch else None
        else:
            new_org_id = validated_data.get("organisation", instance.organisation).pk
            new_branch = validated_data.get("branch", instance.branch)
            new_branch_id = new_branch.pk if new_branch else None
        if new_org_id != org_id:
            raise PermissionDenied("Records cannot be transferred between organisations.")
        if new_branch_id != old_branch_id and org_id not in corporate:
            raise PermissionDenied("Branch-to-branch transfers require head-office approval.")

    @transaction.atomic
    def perform_create(self, serializer):
        data=serializer.validated_data
        org = data.get("organisation")
        branch = data.get("branch")
        if self.model is models.ShiftAssignment:
            shift=data.get("shift")
            org=shift.organisation
            branch=shift.branch
        if org is None:
            raise ValidationError({"organisation":"Select the owning organisation."})
        corporate, branches = management_scopes(self.request.user,self.edit_roles)
        if org.pk not in corporate and not models.Branch.objects.filter(
            organisation=org, pk__in=branches).exists():
            raise PermissionDenied("No permission to create records in this organisation.")
        if self.model in (models.Branch, models.Region):
            if org.pk not in corporate:
                raise PermissionDenied("Only head office may create branches and regions.")
            if self.model is models.Branch and data.get("status","active")=="active":
                admission.require_capacity(org.pk,"branches")
            instance=serializer.save()
        else:
            if branch is None:
                if org.pk in corporate:
                    branch=models.Branch.objects.filter(
                        organisation=org, is_head_office=True, status="active").first()
                else:
                    owned=models.Branch.objects.filter(id__in=branches,organisation=org)
                    if owned.count()==1: branch=owned.first()
            if branch is None:
                raise ValidationError({"branch":"An operating branch is required."})
            permitted_branch(self.request.user,branch,org.pk,self.edit_roles)
            if self.model is models.Employee and data.get("status","active")=="active":
                admission.require_capacity(org.pk,"employees")
            if self.model is models.ShiftAssignment:
                instance=serializer.save()
            else:
                instance=serializer.save(branch=branch)
        self._validate_and_audit(instance, "create", data)

    @transaction.atomic
    def perform_update(self, serializer):
        current=self.get_object()
        self.check_write_scope(current,serializer.validated_data)
        if admission.enabled() and self.model in (models.Branch,models.Employee):
            admission.lock_organisation(current.organisation_id)
            current=self.model.objects.select_for_update(of=("self",)).get(pk=current.pk,organisation_id=current.organisation_id)
            self.check_write_scope(current,serializer.validated_data)
            if self.model is models.Employee:
                requested=serializer.validated_data.get("branch",current.branch)
                if (requested.pk if requested else None)!=current.branch_id:
                    raise ValidationError({"branch":"Use the audited head-office staff transfer approval workflow."})
            if current.status!="active" and serializer.validated_data.get("status",current.status)=="active":
                admission.require_capacity(current.organisation_id,"branches" if self.model is models.Branch else "employees")
            serializer.instance=current
        if self.model not in (models.ShiftAssignment, models.Branch, models.Region):
            new_branch=serializer.validated_data.get("branch",current.branch)
            if new_branch:
                permitted_branch(self.request.user,new_branch,current.organisation_id,self.edit_roles)
        instance=serializer.save()
        self._validate_and_audit(instance, "update", serializer.validated_data)

    @transaction.atomic
    def perform_destroy(self, instance):
        self.check_write_scope(instance, {})
        organisation_id,_ = self._scope(instance)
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
        organisation_id,_=self._scope(instance)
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
    edit_roles = FULL_ROLES
    filterset_fields = ["organisation"]
    http_method_names = ["get", "post", "patch", "put", "head", "options"]


class BranchViewSet(ScopedViewSet):
    model = models.Branch
    serializer_class = serializers.BranchSerializer
    module_roles = MANAGEMENT_ROLES
    edit_roles = FULL_ROLES
    filterset_fields = ["organisation","status","is_head_office"]
    # Never delete organisational structures with historical allocations; deactivate them.
    http_method_names = ["get", "post", "patch", "put", "head", "options"]


class ClientViewSet(ScopedViewSet):
    model = models.Client
    serializer_class = serializers.ClientSerializer
    module_roles = {"admin", "executive", "operations", "finance"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["branch", "status", "industry", "organisation"]


class SiteViewSet(ScopedViewSet):
    model = models.Site
    serializer_class = serializers.SiteSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["branch", "region", "client", "status", "organisation"]


class ContractViewSet(ScopedViewSet):
    model = models.Contract
    serializer_class = serializers.ContractSerializer
    module_roles = {"admin", "executive", "finance", "operations"}
    edit_roles = {"admin", "executive", "finance"}
    filterset_fields = ["branch", "client", "status", "organisation"]


class EmployeeViewSet(ScopedViewSet):
    model = models.Employee
    serializer_class = serializers.EmployeeSerializer
    module_roles = {"admin", "executive", "hr", "operations"}
    edit_roles = {"admin", "executive", "hr"}
    filterset_fields = ["branch", "role", "status", "region", "organisation"]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    search_fields = ["employee_number", "first_name", "last_name"]

    @transaction.atomic
    def perform_update(self, serializer):
        initial=self.get_object()
        admission.lock_organisation(initial.organisation_id)
        current=models.Employee.objects.select_for_update(of=("self",)).get(pk=initial.pk)
        self.check_write_scope(current,serializer.validated_data)
        requested=serializer.validated_data.get("branch",current.branch)
        if (requested.pk if requested else None)!=current.branch_id:
            raise ValidationError({"branch":"Use the audited head-office staff transfer approval workflow."})
        serializer.instance=current
        return super().perform_update(serializer)


class DeploymentViewSet(ScopedViewSet):
    model = models.Deployment
    serializer_class = serializers.DeploymentSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["branch", "site", "employee", "status", "organisation"]

    def _lock_staff(self,data,current=None):
        selected={field:data.get(field,getattr(current,field,None)) for field in ("employee","supervisor")}
        ids={person.pk for person in selected.values() if person is not None}
        locked={person.pk:person for person in models.Employee.objects.select_for_update(of=("self",))
            .filter(pk__in=ids).order_by("pk")}
        if len(locked)!=len(ids):raise ValidationError({"employee":"Staff record changed."})
        org=data.get("organisation",getattr(current,"organisation",None))
        branch=data.get("branch",getattr(current,"branch",None))
        site=data.get("site",getattr(current,"site",None))
        expected_branch=(branch.pk if branch else site.branch_id if site else None)
        status=data.get("status",getattr(current,"status","scheduled"))
        for field,person in selected.items():
            if person is None:continue
            person=locked[person.pk]
            if (org is None or person.organisation_id!=org.pk or person.branch_id!=expected_branch or
                    (status in ("scheduled","active") and person.status!="active")):
                raise ValidationError({field:"Select staff from the current operating branch; open deployments require active staff."})
            if field in data:data[field]=person
            elif current is not None:setattr(current,field,person)

    @transaction.atomic
    def perform_create(self,serializer):
        self._lock_staff(serializer.validated_data)
        return super().perform_create(serializer)

    @transaction.atomic
    def perform_update(self,serializer):
        initial=self.get_object()
        current=models.Deployment.objects.select_for_update(of=("self",)).get(pk=initial.pk)
        self.check_write_scope(current,serializer.validated_data)
        self._lock_staff(serializer.validated_data,current)
        serializer.instance=current
        return super().perform_update(serializer)


class ShiftViewSet(ScopedViewSet):
    model = models.Shift
    serializer_class = serializers.ShiftSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["branch", "site", "organisation"]

    @transaction.atomic
    def perform_update(self, serializer):
        current = models.Shift.objects.select_for_update().get(pk=self.get_object().pk)
        self.check_write_scope(current, serializer.validated_data)
        # Existing assignments and contractual targets bind the scheduled window.
        # Changing it would bypass overlap and contract-scope checks.
        fields = ("organisation", "branch", "site", "starts_at", "ends_at")
        changed = any(key in serializer.validated_data and serializer.validated_data[key] != getattr(current,key)
                      for key in fields)
        if changed and (current.assignments.exists() or models.ShiftStaffingTarget.objects.filter(shift=current).exists()):
            raise ValidationError({"detail":"Use a reviewed roster rescheduling workflow; assigned or contracted shifts cannot be moved directly."})
        serializer.instance = current
        return super().perform_update(serializer)

    @transaction.atomic
    def perform_destroy(self, instance):
        current=models.Shift.objects.select_for_update().get(pk=instance.pk)
        self.check_write_scope(current,{})
        if current.starts_at<=timezone.now()+timedelta(hours=1) or current.assignments.exists() or models.ShiftStaffingTarget.objects.filter(shift=current).exists():
            raise ValidationError({"detail":"Only unused future shifts outside the check-in window can be removed."})
        try:
            return super().perform_destroy(current)
        except ProtectedError as exc:
            raise ValidationError({"detail":"Preserve shifts referenced by historical workflow records."}) from exc


class ShiftAssignmentViewSet(ScopedViewSet):
    model = models.ShiftAssignment
    serializer_class = serializers.ShiftAssignmentSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["attendance", "employee", "shift"]

    def get_queryset(self):
        return super().get_queryset().filter(
            employee__organisation_id=F("shift__organisation_id"),
            shift__site__organisation_id=F("shift__organisation_id")
        ).filter(Q(shift__branch__isnull=True,employee__branch__isnull=True,shift__site__branch__isnull=True)
                 | Q(shift__branch__organisation_id=F("shift__organisation_id"),employee__branch_id=F("shift__branch_id"),
                     shift__site__branch_id=F("shift__branch_id")))

    @transaction.atomic
    def perform_create(self, serializer):
        data=serializer.validated_data
        if data.get("attendance","scheduled")!="scheduled" or data.get("check_in") is not None or data.get("check_out") is not None:
            raise ValidationError({"attendance":"Roster allocation cannot record attendance. Use self-service attendance and independently reviewed corrections."})
        shift=models.Shift.objects.select_for_update().get(pk=data["shift"].pk)
        employee=models.Employee.objects.select_for_update().get(pk=data["employee"].pk)
        # Authorize the selected shift before inspecting any conflicting duty.
        if shift.branch_id is None:
            raise ValidationError({"shift":"Select a shift with an operating branch."})
        permitted_branch(self.request.user,shift.branch,shift.organisation_id,self.edit_roles)
        if (employee.organisation_id!=shift.organisation_id or employee.branch_id!=shift.branch_id
                or employee.status!="active" or shift.site.status!="active"
                or shift.site.organisation_id!=shift.organisation_id or shift.site.branch_id!=shift.branch_id):
            raise ValidationError({"employee":"Choose an active employee in the operating branch and an active site."})
        if models.ShiftAssignment.objects.filter(employee=employee,
                shift__starts_at__lt=shift.ends_at,shift__ends_at__gt=shift.starts_at).exists():
            raise ValidationError({"employee":"The officer has an overlapping scheduled duty. Review availability before assignment."})
        from zoneinfo import ZoneInfo
        ghana=ZoneInfo("Africa/Accra")
        start=timezone.localtime(shift.starts_at,ghana).date()
        end=timezone.localtime(shift.ends_at-timedelta(microseconds=1),ghana).date()
        if models.StaffLeaveReview.objects.filter(employee=employee,organisation_id=employee.organisation_id,
                branch_id=employee.branch_id,state="acknowledged",starts_on__lte=end,ends_on__gte=start).exists():
            raise ValidationError({"employee":"Reviewed leave overlaps the proposed duty."})
        # Serializer still goes through the normal scoped creation and audit.
        data["shift"]=shift;data["employee"]=employee
        return super().perform_create(serializer)

    @transaction.atomic
    def perform_update(self, serializer):
        current=models.ShiftAssignment.objects.select_for_update().get(pk=self.get_object().pk)
        self.check_write_scope(current,serializer.validated_data)
        if any(key in serializer.validated_data and serializer.validated_data[key]!=getattr(current,key)
               for key in ("employee","shift")):
            raise ValidationError({"detail":"Use an independently reviewed duty transfer; direct reassignment is disabled."})
        if any(key in serializer.validated_data and serializer.validated_data[key]!=getattr(current,key)
               for key in ("attendance","check_in","check_out")):
            raise ValidationError({"attendance":"Recorded duty attendance can only change through self-service or independently reviewed corrections."})
        serializer.instance=current
        return super().perform_update(serializer)

    @transaction.atomic
    def perform_destroy(self, instance):
        # Same shift -> assignment lock order as allocation, no cascaded duty history deletion.
        shift=models.Shift.objects.select_for_update().get(pk=instance.shift_id)
        current=models.ShiftAssignment.objects.select_for_update().get(pk=instance.pk,shift=shift)
        self.check_write_scope(current,{})
        if shift.starts_at<=timezone.now()+timedelta(hours=1) or current.attendance!="scheduled" or current.check_in or current.check_out:
            raise ValidationError({"detail":"Only unrecorded future allocations outside the check-in window can be removed."})
        try:
            return super().perform_destroy(current)
        except ProtectedError as exc:
            raise ValidationError({"detail":"Preserve allocations linked to historical workflow records."}) from exc


class IncidentViewSet(ScopedViewSet):
    model = models.Incident
    serializer_class = serializers.IncidentSerializer
    module_roles = {"admin", "executive", "operations"}
    edit_roles = {"admin", "executive", "operations"}
    filterset_fields = ["branch", "site", "status", "severity", "organisation"]


class InvoiceViewSet(ScopedViewSet):
    model = models.Invoice
    serializer_class = serializers.InvoiceSerializer
    module_roles = {"admin", "executive", "finance"}
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["branch", "organisation", "client", "status"]

    def get_queryset(self):
        payments=models.Payment.objects.filter(organisation_id=F("invoice__organisation_id"),
            branch_id=F("invoice__branch_id")).select_related("branch").order_by("pk")
        return scoped_invoices(self.request.user).select_related("branch","client").annotate(
            bad_payment=Exists(invoice_payment_problems())).prefetch_related(
            Prefetch("payments",queryset=payments,to_attr="scoped_receipts")).order_by("-id")

    def finalize_response(self,request,response,*args,**kwargs):
        response=super().finalize_response(request,response,*args,**kwargs)
        response["Cache-Control"]="private, no-store"
        return response


class PayrollRunViewSet(ScopedViewSet):
    model = models.PayrollRun
    serializer_class = serializers.PayrollRunSerializer
    module_roles = {"admin", "executive", "finance", "hr"}
    http_method_names = ["get", "head", "options"]
    filterset_fields = ["branch", "organisation", "status"]


@api_view(["GET"])
def me(request):
    user = request.user
    grants = list(models.AccessGrant.objects.filter(user=user).select_related("organisation").values(
        "organisation_id", "organisation__name", "role", "branch_id", "region_id", "client_id", "site_id"))
    employee = models.Employee.objects.filter(user=user).first()
    return Response({
        "username": user.get_username(),
        "is_superuser": user.is_superuser,
        "grants": grants,
        "employee": serializers.EmployeeSerializer(employee).data if employee else None,
    })


@api_view(["GET"])
def my_shifts(request):
    from .duty_access import current_guard_assignments
    qs = current_guard_assignments(request.user)
    # Scope is optional for legacy callers, but always intersects live grants.
    for field in ("organisation","branch"):
        value=request.query_params.get(field)
        if value is not None:
            if not value.isascii() or not value.isdecimal() or len(value)>19 or not 1<=int(value)<2**63:
                raise ValidationError({field:"Choose a valid positive identifier."})
            qs=qs.filter(**{"shift__"+field+"_id":int(value)})
    qs=qs.select_related("shift","shift__site","employee").order_by("-shift__starts_at","-pk")[:80]
    response = Response(serializers.ShiftAssignmentSerializer(qs, many=True).data)
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
def my_payslips(request):
    employee = models.Employee.objects.filter(user=request.user).first()
    qs = models.Payslip.objects.none()
    if employee:
        qs = models.Payslip.objects.filter(employee=employee, payroll_run__status="paid").order_by(
            "-payroll_run__period_month")[:24]
    return Response(serializers.PayslipSerializer(qs, many=True).data)
