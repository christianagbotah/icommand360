from django.contrib import admin
from django.urls import include, path
from operations import views
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health/", views.health),
    path("api/v1/auth/csrf/", views.csrf_cookie),
    path("api/v1/auth/login/", views.login_view),
    path("api/v1/auth/logout/", views.logout_view),
    path("api/v1/", include("operations.urls")),
]
admin.site.site_header = "iCommand360 System Administration"
admin.site.site_title = "iCommand360"
admin.site.index_title = "Enterprise operations"
