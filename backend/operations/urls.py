from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import views, branding_views

router = DefaultRouter()
for prefix, viewset in [
    ("organisations", views.OrganisationViewSet),
    ("regions", views.RegionViewSet),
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
    path("branding/", branding_views.organisation_branding),
    path("public-websites/<slug:slug>/", branding_views.published_website),
    path("me/", views.me),
    path("my-shifts/", views.my_shifts),
    path("my-payslips/", views.my_payslips),
    path("overview/", views.overview),
    path("region-supervision/", views.region_supervision),
    path("client-account/", views.client_account),
    path("", include(router.urls)),
]
