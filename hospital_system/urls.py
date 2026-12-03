from django.contrib import admin
from . import views_pwa
from django.urls import include, path

from core.views import home

urlpatterns = [
    path("sw.js", views_pwa.service_worker, name="service_worker"),
    path("", home, name="home"),
    path("admin/", admin.site.urls),
    path("staff/", include("staff.urls")),
    path("clocking/", include("clocking.urls")),
    path("dashboard/", include("dashboards.urls")),
    path("notifications/", include("notifications.urls")),
    path("patients/", include("patients.urls")),
    path("triage/", include("triage.urls")),
    path("billing/", include("billing.urls")),
    path("doctors/", include("doctors_portal.urls")),
    path("lab/", include("lab.urls")),
    path("pharmacy/", include("pharmacy.urls")),
    path("radiology/", include("radiology.urls")),
    path("wards/", include("wards.urls")),
    path("maternity/", include("maternity.urls")),
    path("nursing/", include("nursing.urls")),
    path("surgery/", include("surgery.urls")),
    path("claims/", include("claims.urls")),
    path("administration/", include("administration.urls")),
    path("access/", include("access.urls")),
    path("", include("core.urls")),
]
