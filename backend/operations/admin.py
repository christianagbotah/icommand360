from django.contrib import admin
from django import forms
from . import models


@admin.register(models.Organisation)
class OrganisationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name",)


@admin.register(models.Region)
class RegionAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "organisation")
    list_filter = ("organisation",)


@admin.register(models.AccessGrant)
class AccessGrantAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "organisation", "branch", "region", "site", "client")
    list_filter = ("organisation", "role", "branch")
    autocomplete_fields = ("user",)


@admin.register(models.Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "organisation", "industry", "status")
    search_fields = ("name",)
    list_filter = ("organisation", "status")


@admin.register(models.Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("name", "client", "region", "required_headcount", "status")
    search_fields = ("name", "code")


@admin.register(models.Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = ("contract_number", "client", "status", "starts_on", "ends_on", "monthly_value")
    list_filter = ("organisation", "status")


@admin.register(models.Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("employee_number", "full_name", "organisation", "role", "region", "status")
    search_fields = ("employee_number", "first_name", "last_name")


@admin.register(models.Deployment)
class DeploymentAdmin(admin.ModelAdmin):
    list_display = ("employee", "site", "supervisor", "status", "starts_on")


@admin.register(models.Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ("site", "starts_at", "ends_at", "supervisor")


@admin.register(models.ShiftAssignment)
class ShiftAssignmentAdmin(admin.ModelAdmin):
    list_display = ("employee", "shift", "attendance")


@admin.register(models.Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = ("reference", "title", "site", "severity", "status", "occurred_at")


def protected_invoice(obj):
    return obj is not None and (obj.number.upper().startswith("SYS-CI-") or obj.receivable_actions.exists())


class InvoiceAdminForm(forms.ModelForm):
    class Meta:
        model=models.Invoice
        fields="__all__"
    def clean_number(self):
        number=self.cleaned_data["number"]
        if number.upper().startswith("SYS-CI-"):
            raise forms.ValidationError("Contract billing references are reserved for the reviewed workflow.")
        return number


class PaymentAdminForm(forms.ModelForm):
    class Meta:
        model=models.Payment
        exclude=("reversed_at",)
    def clean_invoice(self):
        invoice=self.cleaned_data["invoice"]
        if protected_invoice(invoice):
            raise forms.ValidationError("Use the independent receivable posting workflow for this invoice.")
        return invoice


@admin.register(models.Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    form=InvoiceAdminForm
    list_display = ("number", "client", "total", "currency", "status", "due_on")
    def has_change_permission(self, request, obj=None):
        return not protected_invoice(obj) and super().has_change_permission(request,obj)
    def has_delete_permission(self, request, obj=None):
        return not protected_invoice(obj) and super().has_delete_permission(request,obj)
    # Bulk admin deletion does not perform per-object checks; omit that action.
    def get_actions(self,request):
        actions=super().get_actions(request);actions.pop("delete_selected",None);return actions


@admin.register(models.Payment)
class PaymentAdmin(admin.ModelAdmin):
    form=PaymentAdminForm
    readonly_fields=("reversed_at",)
    list_display = ("reference", "invoice", "amount", "received_on", "reversed_at")
    def has_change_permission(self, request, obj=None):
        return not (obj and protected_invoice(obj.invoice)) and super().has_change_permission(request,obj)
    def has_delete_permission(self, request, obj=None):
        return not (obj and protected_invoice(obj.invoice)) and super().has_delete_permission(request,obj)
    def get_actions(self,request):
        actions=super().get_actions(request);actions.pop("delete_selected",None);return actions


@admin.register(models.PayrollRun)
class PayrollRunAdmin(admin.ModelAdmin):
    list_display = ("organisation", "period_month", "status")


@admin.register(models.Payslip)
class PayslipAdmin(admin.ModelAdmin):
    list_display = ("employee", "payroll_run", "net_pay")


@admin.register(models.AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "actor", "organisation", "action", "resource", "resource_id")
    readonly_fields = ("occurred_at", "actor", "organisation", "action", "resource", "resource_id", "changes")
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.OrganisationBranding)
class OrganisationBrandingAdmin(admin.ModelAdmin):
    list_display = ("organisation", "display_name", "website_template", "website_published")
    list_filter = ("website_template", "website_published")
    readonly_fields = ("updated_at",)
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "organisation", "is_head_office", "region", "manager", "status")
    list_filter = ("organisation", "is_head_office", "status")
    search_fields = ("code", "name", "organisation__name")
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.StaffTransfer)
class StaffTransferAdmin(admin.ModelAdmin):
    list_display = ('id','organisation','employee','from_branch','to_branch','status','requested_at')
    list_filter = ('organisation','status')
    readonly_fields = [field.name for field in models.StaffTransfer._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.BranchInvitation)
class BranchInvitationAdmin(admin.ModelAdmin):
    list_display = ('public_id','organisation','branch','email','role','created_at','expires_at','accepted_at')
    list_filter = ('organisation','role')
    exclude = ('token_hash',)
    readonly_fields = ('public_id','organisation','branch','email','role','created_by','created_at','expires_at','accepted_at','revoked_at','accepted_user')
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.BranchBudget)
class BranchBudgetAdmin(admin.ModelAdmin):
    list_display = ("organisation","branch","category","period_month","ceiling","active")
    list_filter = ("organisation","branch","period_month","active")
    readonly_fields = [field.name for field in models.BranchBudget._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.ExpenseRequest)
class ExpenseRequestAdmin(admin.ModelAdmin):
    list_display = ("organisation","branch","vendor","amount","status","requested_at")
    list_filter = ("organisation","status","branch")
    readonly_fields = [field.name for field in models.ExpenseRequest._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


# Ledger is append-only through the approval API, including for platform superusers.
# Django admin lists are audit-only so no UI can mutate posted financial history.
@admin.register(models.LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ("organisation", "code", "name", "type", "posting_allowed", "active")
    list_filter = ("organisation", "type")
    search_fields = ("code", "name")
    readonly_fields = [field.name for field in models.LedgerAccount._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.AccountingPeriod)
class AccountingPeriodAdmin(admin.ModelAdmin):
    list_display = ("organisation", "month", "locked_at", "locked_by")
    list_filter = ("organisation",)
    readonly_fields = [field.name for field in models.AccountingPeriod._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ("organisation", "branch", "entry_date", "reference", "status", "created_by", "posted_by", "reversal_of")
    list_filter = ("organisation", "status", "branch")
    search_fields = ("reference", "description")
    readonly_fields = [field.name for field in models.JournalEntry._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.JournalLine)
class JournalLineAdmin(admin.ModelAdmin):
    list_display = ("journal", "line_number", "account", "debit", "credit")
    readonly_fields = [field.name for field in models.JournalLine._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.Supplier)
class SupplierAuditAdmin(admin.ModelAdmin):
    list_display = ("organisation","code","name","active","created_by")
    list_filter = ("organisation","active")
    search_fields = ("code","name")
    readonly_fields = [f.name for f in models.Supplier._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.PurchaseOrder)
class PurchaseOrderAuditAdmin(admin.ModelAdmin):
    list_display = ("number","organisation","branch","supplier","status","created_by","decided_by")
    list_filter = ("organisation","status","branch")
    readonly_fields = [f.name for f in models.PurchaseOrder._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.PurchaseOrderLine)
class PurchaseOrderLineAuditAdmin(admin.ModelAdmin):
    list_display = ("order","line_number","description","quantity","unit_price","debit_account")
    readonly_fields = [f.name for f in models.PurchaseOrderLine._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.GoodsReceipt)
class GoodsReceiptAuditAdmin(admin.ModelAdmin):
    list_display = ("number","organisation","branch","order","status","received_by","verified_by")
    list_filter = ("organisation","status","branch")
    readonly_fields = [f.name for f in models.GoodsReceipt._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.GoodsReceiptLine)
class GoodsReceiptLineAuditAdmin(admin.ModelAdmin):
    list_display = ("receipt","order_line","quantity")
    readonly_fields = [f.name for f in models.GoodsReceiptLine._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.SupplierInvoice)
class SupplierInvoiceAuditAdmin(admin.ModelAdmin):
    list_display = ("supplier_invoice_number","organisation","branch","order","status","journal","submitted_by","decided_by")
    list_filter = ("organisation","status","branch")
    readonly_fields = [f.name for f in models.SupplierInvoice._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.SupplierInvoiceLine)
class SupplierInvoiceLineAuditAdmin(admin.ModelAdmin):
    list_display = ("invoice","order_line","quantity")
    readonly_fields = [f.name for f in models.SupplierInvoiceLine._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.SupplierCreditNote)
class SupplierCreditNoteAuditAdmin(admin.ModelAdmin):
    """Financial corrections are sourced/approved through audited APIs, never edited here."""
    list_display = ("supplier_credit_number", "organisation", "branch", "supplier", "invoice",
                    "status", "journal", "submitted_by", "decided_by")
    list_filter = ("organisation", "status", "branch")
    search_fields = ("supplier_credit_number", "invoice__supplier_invoice_number")
    readonly_fields = [field.name for field in models.SupplierCreditNote._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierCreditLine)
class SupplierCreditLineAuditAdmin(admin.ModelAdmin):
    list_display = ("note", "invoice_line", "quantity", "posted_amount")
    readonly_fields = [field.name for field in models.SupplierCreditLine._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

@admin.register(models.PurchaseOrderClosure)
class PurchaseOrderClosureAuditAdmin(admin.ModelAdmin):
    """Read-only immutable trail for HQ-approved purchase order closures."""
    list_display = ("order", "organisation", "branch", "status", "released_commitment",
                    "submitted_by", "decided_by")
    list_filter = ("organisation", "status", "branch")
    search_fields = ("order__number", "reason", "evidence_reference")
    readonly_fields = [field.name for field in models.PurchaseOrderClosure._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierPaymentPlan)
class SupplierPaymentPlanAuditAdmin(admin.ModelAdmin):
    list_display = ("reference","organisation","branch","supplier","channel","status","planned_date","submitted_by","decided_by")
    list_filter = ("organisation","branch","status","channel")
    search_fields = ("reference","supplier__name")
    readonly_fields = [field.name for field in models.SupplierPaymentPlan._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.SupplierPaymentAllocation)
class SupplierPaymentAllocationAuditAdmin(admin.ModelAdmin):
    list_display = ("plan","invoice","amount")
    readonly_fields = [field.name for field in models.SupplierPaymentAllocation._meta.fields]
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False


@admin.register(models.BankStatementImport)
class BankStatementImportAuditAdmin(admin.ModelAdmin):
    list_display = ("source_label", "organisation", "branch", "bank_account", "sha256", "row_count", "imported_by")
    list_filter = ("organisation", "branch")
    readonly_fields = [f.name for f in models.BankStatementImport._meta.fields if f.name != "raw_csv"]
    exclude = ("raw_csv",)
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.BankStatementEntry)
class BankStatementEntryAuditAdmin(admin.ModelAdmin):
    list_display = ("transaction_ref", "organisation", "branch", "bank_account", "direction", "amount", "posted_on")
    list_filter = ("organisation", "branch", "direction")
    readonly_fields = [f.name for f in models.BankStatementEntry._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierPaymentReconciliation)
class SupplierPaymentReconciliationAuditAdmin(admin.ModelAdmin):
    list_display = ("plan", "organisation", "branch", "entry", "status", "journal", "submitted_by", "decided_by")
    list_filter = ("organisation", "branch", "status")
    readonly_fields = [f.name for f in models.SupplierPaymentReconciliation._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierBankReversal)
class SupplierBankReversalAuditAdmin(admin.ModelAdmin):
    list_display = ("reconciliation", "entry", "organisation", "branch", "status", "journal", "submitted_by", "decided_by")
    list_filter = ("organisation", "branch", "status")
    readonly_fields = [f.name for f in models.SupplierBankReversal._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierBankReturnAllocation)
class SupplierBankReturnAllocationAuditAdmin(admin.ModelAdmin):
    list_display = ("reversal", "allocation", "amount")
    list_filter = ("reversal__organisation", "reversal__status")
    readonly_fields = [field.name for field in models.SupplierBankReturnAllocation._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierBankFee)
class SupplierBankFeeAuditAdmin(admin.ModelAdmin):
    list_display = ("reconciliation", "entry", "expense_account", "organisation", "branch", "status", "journal")
    list_filter = ("organisation", "branch", "status")
    readonly_fields = [f.name for f in models.SupplierBankFee._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(models.SupplierBankFeeRefund)
class SupplierBankFeeRefundAdmin(admin.ModelAdmin):
    list_display = ("id", "organisation", "branch", "fee", "entry", "status", "posting_date")
    list_filter = ("organisation", "status")
    readonly_fields = [field.name for field in models.SupplierBankFeeRefund._meta.fields]
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

@admin.register(models.ReceivableAction)
class ReceivableActionAdmin(admin.ModelAdmin):
    list_display = ("invoice", "kind", "state", "journal", "reviewed_at")
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
