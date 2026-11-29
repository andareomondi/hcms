from django.contrib import admin
from django.urls import include, path

from core.views import home

urlpatterns = [
    path("", home, name="home"),
    path("admin/", admin.site.urls),
    path("staff/", include("staff.urls")),
    path("clocking/", include("clocking.urls")),
    path("dashboard/", include("dashboards.urls")),
    path("notifications/", include("notifications.urls")),
    path("patients/", include("patients.urls")),
    path("", include("core.urls")),
]
