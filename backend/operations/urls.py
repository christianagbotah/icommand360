from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import views, branding_views, branch_reports, transfer_views, invitation_views, access_management, finance_views, ledger_views

router = DefaultRouter()
for prefix, viewset in [
    ("organisations", views.OrganisationViewSet),
    ("regions", views.RegionViewSet),
    ("branches", views.BranchViewSet),
    ("clients", views.ClientViewSet),
    ("sites", views.SiteViewSet),
    ("contracts", views.ContractViewSet),
    ("employees", views.EmployeeViewSet),
    ("deployments", views.DeploymentViewSet),
    ("shifts", views.ShiftViewSet),
    ("shift-assignments", views.ShiftAssignmentViewSet),
    ("incidents", views.IncidentViewSet),
    ("invoices", views.InvoiceViewSet),
    ("payroll-runs", views.PayrollRunViewSet),
]:
    router.register(prefix, viewset, basename=prefix)

urlpatterns = [
    path("ledger-accounts/", ledger_views.accounts),
    path("ledger-accounts/starter/", ledger_views.seed_accounts),
    path("ledger-periods/", ledger_views.periods),
    path("ledger-periods/<int:pk>/lock/", ledger_views.lock_period),
    path("ledger-journals/", ledger_views.journals),
    path("ledger-journals/<int:pk>/post/", ledger_views.post_journal),
    path("ledger-journals/<int:pk>/void/", ledger_views.void_journal),
    path("ledger-journals/<int:pk>/reverse/", ledger_views.reverse_journal),
    path("ledger-trial-balance/", ledger_views.trial_balance),
    path("ledger-income-statement/", ledger_views.income_statement),
    path("branch-users/", access_management.branch_users),
    path("branch-user-access/", access_management.grant_branch_access),
    path("branch-user-access/<int:pk>/", access_management.revoke_branch_access),
    path("branch-budgets/", finance_views.budgets),
    path("branch-budgets/<int:pk>/", finance_views.update_budget),
    path("branch-expenses/", finance_views.expenses),
    path("branch-expenses/<int:pk>/decision/", finance_views.expense_decision),
    path("staff-transfers/", transfer_views.transfers),
    path("staff-transfer-destinations/", transfer_views.transfer_destinations),
    path("staff-transfers/<int:pk>/decision/", transfer_views.transfer_decision),
    path("branch-invitations/", invitation_views.invitations),
    path("branch-invitations/<uuid:public_id>/revoke/", invitation_views.revoke_invitation),
    path("branch-invitations/accept/", invitation_views.accept_invitation),
    path("branding/", branding_views.organisation_branding),
    path("public-websites/<slug:slug>/", branding_views.published_website),
    path("me/", views.me),
    path("my-shifts/", views.my_shifts),
    path("my-payslips/", views.my_payslips),
    path("overview/", branch_reports.overview),
    path("region-supervision/", branch_reports.region_supervision),
    path("client-account/", branch_reports.client_account),
    path("", include(router.urls)),
]
