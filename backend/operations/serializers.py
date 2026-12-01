from rest_framework import serializers
from . import models


class OrganisationSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Organisation
        fields = ["id", "name", "slug", "registration_number"]


class RegionSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Region
        fields = ["id", "organisation", "code", "name"]


class BranchSerializer(serializers.ModelSerializer):
    region_name = serializers.CharField(source="region.name", read_only=True)
    manager_name = serializers.CharField(source="manager.full_name", read_only=True)
    class Meta:
        model = models.Branch
        fields = ["id","organisation","code","name","is_head_office","region","region_name",
                  "manager","manager_name","address","phone","email","status"]
        read_only_fields = ["id","region_name","manager_name"]


class ClientSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Client
        fields = ["id", "organisation", "branch", "branch_name", "name", "industry", "contact_person", "contact_email", "contact_phone", "status", "created_at"]
        read_only_fields = ["id", "created_at"]


class SiteSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.name", read_only=True)
    region_name = serializers.CharField(source="region.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Site
        fields = ["id", "organisation", "branch", "branch_name", "client", "client_name", "region", "region_name", "code", "name", "address", "required_headcount", "status"]
        read_only_fields = ["id", "client_name", "region_name"]


class ContractSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.name", read_only=True)
    renewal_alert_date = serializers.DateField(read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Contract
        fields = ["id", "organisation", "branch", "branch_name", "client", "client_name", "contract_number", "title", "signed_on",
                  "starts_on", "ends_on", "renewal_alert_date", "notice_days", "status", "currency", "monthly_value"]
        read_only_fields = ["id", "client_name", "renewal_alert_date"]


class EmployeeSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    has_login = serializers.SerializerMethodField()
    def get_has_login(self, obj):
        return bool(obj.user_id and obj.user.is_active)
    region_name = serializers.CharField(source="region.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Employee
        fields = ["id", "organisation", "branch", "branch_name", "employee_number", "first_name", "last_name", "full_name", "has_login", "email", "phone",
                  "role", "region", "region_name", "supervisor", "employed_on", "status"]
        read_only_fields = ["id", "full_name", "region_name"]


class DeploymentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    site_name = serializers.CharField(source="site.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Deployment
        fields = ["id", "organisation", "branch", "branch_name", "site", "site_name", "employee", "employee_name", "contract", "supervisor",
                  "starts_on", "ends_on", "status", "monthly_bill_rate"]
        read_only_fields = ["id", "site_name", "employee_name"]


class ShiftSerializer(serializers.ModelSerializer):
    site_name = serializers.CharField(source="site.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Shift
        fields = ["id", "organisation", "branch", "branch_name", "site", "site_name", "starts_at", "ends_at", "supervisor", "notes"]
        read_only_fields = ["id", "site_name"]


class ShiftAssignmentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    site_name = serializers.CharField(source="shift.site.name", read_only=True)
    starts_at = serializers.DateTimeField(source="shift.starts_at", read_only=True)
    ends_at = serializers.DateTimeField(source="shift.ends_at", read_only=True)
    class Meta:
        model = models.ShiftAssignment
        fields = ["id", "shift", "employee", "employee_name", "site_name", "starts_at", "ends_at",
                  "attendance", "check_in", "check_out"]
        read_only_fields = ["id", "employee_name", "site_name", "starts_at", "ends_at"]


class IncidentSerializer(serializers.ModelSerializer):
    site_name = serializers.CharField(source="site.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Incident
        fields = ["id", "organisation", "branch", "branch_name", "site", "site_name", "reference", "title", "description", "occurred_at",
                  "severity", "status", "reported_by", "created_at"]
        read_only_fields = ["id", "site_name", "created_at"]


class PaymentSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Payment
        fields = ["id", "organisation", "branch", "branch_name", "invoice", "reference", "received_on", "amount", "reversed_at"]


class InvoiceSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.name", read_only=True)
    payments = serializers.SerializerMethodField()
    payment_reconciliation_required=serializers.BooleanField(source="bad_payment",read_only=True,default=False)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.Invoice
        fields = ["id", "organisation", "branch", "branch_name", "client", "client_name", "contract", "number", "issued_on",
                  "due_on", "currency", "subtotal", "tax", "total", "status", "payments","payment_reconciliation_required"]

    def get_payments(self,obj):
        if getattr(obj,"bad_payment",False):
            return []
        # Always scope receipts to the parent, including alternate serializer callers.
        rows=getattr(obj,"scoped_receipts",None)
        if rows is None:
            rows=obj.payments.filter(organisation_id=obj.organisation_id,branch_id=obj.branch_id)
        return PaymentSerializer(rows,many=True,context=self.context).data


class PayrollRunSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    class Meta:
        model = models.PayrollRun
        fields = ["id", "organisation", "branch", "branch_name", "period_month", "status"]


class PayslipSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Payslip
        fields = ["id", "payroll_run", "employee", "basic", "allowances", "deductions", "net_pay"]
