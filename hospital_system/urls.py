from django.views.generic import RedirectView
from django.contrib import admin
from . import views_pwa
from django.urls import include, path

from core.views import home
from .search import global_search

urlpatterns = [
    path("sw.js", views_pwa.service_worker, name="service_worker"),
    path("", home, name="home"),
    path("search/", global_search, name="global_search"),
    path("admin/", admin.site.urls),
    path("licence/", include("licence.urls")),
    path("staff/", include("staff.urls")),
    path("clocking/", include("clocking.urls")),
    # Legacy duty pages now live in clocking. Old links redirect.
    path("duty/board/", RedirectView.as_view(pattern_name="clocking:board", permanent=True)),
    path("duty/clock-in/", RedirectView.as_view(pattern_name="clocking:clock_in", permanent=True)),
    path("duty/clock-in/submit/", RedirectView.as_view(pattern_name="clocking:clock_in", permanent=True)),
    path("duty/clock-out/", RedirectView.as_view(pattern_name="clocking:clock_in", permanent=True)),
    path("duty/room/", RedirectView.as_view(pattern_name="clocking:locations", permanent=True)),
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
    path("handbook/", include("handbook.urls")),
    path("", include("core.urls")),
]
