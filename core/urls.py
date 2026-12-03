from django.urls import path

from . import email_settings, settings_editor, views

app_name = "core"

urlpatterns = [
    path("audit-log/", views.audit_log, name="audit_log"),
    path("audit-log/<uuid:pk>/reveal-ip/", views.reveal_ip, name="reveal_ip"),
    path("settings/", settings_editor.settings_view, name="settings"),
    path("settings/email/", email_settings.email_settings_view, name="email_settings"),
]
