from django.contrib import admin

from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "actor_name", "actor_role", "target_type")
    list_filter = ("action", "actor_role")
    search_fields = ("actor_name", "actor_employee_id", "target_id")
    readonly_fields = [f.name for f in AuditEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


from .models import MailCredential  # noqa: E402


@admin.register(MailCredential)
class MailCredentialAdmin(admin.ModelAdmin):
    """Superusers only. The SMTP password is never shown (it lives in .env)."""

    def get_fields(self, request, obj=None):
        return [f.name for f in MailCredential._meta.fields if "password" not in f.name]

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_module_permission(self, request):
        return request.user.is_superuser
