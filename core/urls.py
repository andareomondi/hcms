from django.urls import path

from . import settings_editor, views

app_name = "core"

urlpatterns = [
    path("audit-log/", views.audit_log, name="audit_log"),
    path("settings/", settings_editor.settings_view, name="settings"),
]
