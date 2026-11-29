from django.contrib import admin

from .models import Department, RegistrationRequest, RoleAssignment, StaffMember, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "last_name", "is_active", "is_superuser")
    search_fields = ("email", "first_name", "last_name")
    exclude = ("password",)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "kind")


@admin.register(StaffMember)
class StaffMemberAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "user", "primary_department", "deactivated_at")
    readonly_fields = ("employee_id",)


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("staff", "role", "starts_on", "ends_on", "revoked_at")


@admin.register(RegistrationRequest)
class RegistrationRequestAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "last_name", "status", "submitted_at")
    exclude = ("password_hash",)
