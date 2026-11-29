from django.contrib import admin

from .models import CapacityFlag, Level, Location, LocationStay, ShiftSession, Site


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("name", "code")


@admin.register(Level)
class LevelAdmin(admin.ModelAdmin):
    list_display = ("site", "name", "order")


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "site", "department", "kind", "capacity", "is_active")
    list_filter = ("site", "kind", "is_active")


@admin.register(ShiftSession)
class ShiftSessionAdmin(admin.ModelAdmin):
    list_display = ("staff", "role", "started_at", "ended_at", "status")
    list_filter = ("status", "role")
    readonly_fields = [f.name for f in ShiftSession._meta.fields]


@admin.register(LocationStay)
class LocationStayAdmin(admin.ModelAdmin):
    list_display = ("session", "location", "from_at", "to_at")


@admin.register(CapacityFlag)
class CapacityFlagAdmin(admin.ModelAdmin):
    list_display = ("location", "staff", "raised_at", "present_count", "capacity")
