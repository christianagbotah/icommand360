from django.contrib import admin
from django.urls import include, path
from operations import views, demo_auth
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health/", views.health),
    path("api/v1/auth/csrf/", views.csrf_cookie),
    path("api/v1/auth/login/", views.login_view),
    path("api/v1/auth/demo-accounts/", demo_auth.demo_accounts),
    path("api/v1/auth/demo-login/", demo_auth.demo_login),
    path("api/v1/auth/logout/", views.logout_view),
    path("api/v1/", include("operations.urls")),
]
# Django's global admin is platform-only. Tenant/branch managers use scoped APIs.
# Prevent is_staff with model permissions from bypassing company boundaries.
admin.site.has_permission = lambda request: bool(request.user.is_active and request.user.is_superuser)
admin.site.site_header = "iCommand360 System Administration"
admin.site.site_title = "iCommand360"
admin.site.index_title = "Enterprise operations"
