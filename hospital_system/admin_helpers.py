"""Shared Django admin helpers.

Two kinds of model are registered:
- read-only records (clinical, financial, audit): view only; no add, change or delete.
  Corrections are new rows, so admins never edit history.
- configuration records (catalogues, prices, wards): editable, never deletable.

Fields that hold secrets (passwords, OTP codes, hashes, keys, tokens) are never shown.
"""
import re

from django.contrib import admin
from django.db import models

SENSITIVE = re.compile(r"(password|secret|token|hash|otp|key)", re.IGNORECASE)
SIMPLE = (models.CharField, models.DateField, models.DateTimeField, models.IntegerField,
          models.BooleanField, models.DecimalField, models.ForeignKey, models.TextField)


def visible_fields(model):
    return [f.name for f in model._meta.concrete_fields if not SENSITIVE.search(f.name)]


def _defaults(model):
    names = visible_fields(model)
    fields = [f for f in model._meta.concrete_fields if f.name in names]
    list_display = [f.name for f in fields if isinstance(f, SIMPLE)][:6] or ["pk"]
    search = [f.name for f in fields if isinstance(f, (models.CharField, models.TextField))][:3]
    list_filter = [f.name for f in fields
                   if isinstance(f, (models.BooleanField, models.DateField)) or getattr(f, "choices", None)][:4]
    return names, list_display, search, list_filter


def register_readonly(model):
    names, list_display, search, list_filter = _defaults(model)

    class ReadOnlyAdmin(admin.ModelAdmin):
        def get_fields(self, request, obj=None):
            return names

        def get_readonly_fields(self, request, obj=None):
            return names

        def has_add_permission(self, request):
            return False

        def has_change_permission(self, request, obj=None):
            return False

        def has_delete_permission(self, request, obj=None):
            return False

    ReadOnlyAdmin.list_display = list_display
    ReadOnlyAdmin.search_fields = search
    ReadOnlyAdmin.list_filter = list_filter
    ReadOnlyAdmin.__name__ = f"{model.__name__}Admin"
    ReadOnlyAdmin.admin_kind = "readonly"  # read by the in-app data manager
    admin.site.register(model, ReadOnlyAdmin)


def register_config(model):
    names, list_display, search, list_filter = _defaults(model)

    class ConfigAdmin(admin.ModelAdmin):
        def get_fields(self, request, obj=None):
            return names

        def has_delete_permission(self, request, obj=None):
            return False

    ConfigAdmin.list_display = list_display
    ConfigAdmin.search_fields = search
    ConfigAdmin.list_filter = list_filter
    ConfigAdmin.__name__ = f"{model.__name__}Admin"
    ConfigAdmin.admin_kind = "config"  # read by the in-app data manager
    admin.site.register(model, ConfigAdmin)
