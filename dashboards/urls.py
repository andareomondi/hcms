from django.urls import path

from . import views

app_name = "dashboards"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("admin/", views.admin_view, name="admin"),
    path("dept/<slug:dept>/", views.department_view, name="department"),
    path("me/", views.personal_view, name="personal"),
    path("role-guide/", views.role_guide, name="role_guide"),
    path("rules/", views.rules_view, name="rules"),
]
