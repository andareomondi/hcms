"""
The in-app data manager: browse, add and correct records without the Django admin site.

- Config records (catalogues, wards, bed types, consultation fees, ...) can be added and edited. They are never deleted:
  a record that should stop being used is set inactive.
- Read-only records (clinical, financial, audit) can be browsed but not changed. Corrections are new rows.
- Prices are never edited here. Use the Prices page, which needs a reason and keeps history.
- Fields that hold secrets are never shown (see hospital_system/admin_helpers.py).

Access: the DATA_MANAGE capability, held by the admin role and superusers. Every write is audited.
"""
from django import forms
from django.apps import apps
from django.contrib import admin
from django.db import models

from hospital_system.admin_helpers import SENSITIVE, SIMPLE

# Models the Django admin registers for system use only. Never shown here, even to administrators.
EXCLUDED = {
    "access.BackupCode", "access.EmailOTP", "access.OTPEnrolment", "access.EmergencyPass",
    "access.AuthorisedBrowser",
}
# Fields that are money. They change only through billing.set_price, never through a plain form.
MONEY_FIELDS = {"price"}


def managed_models():
    """Every registered model that the data manager shows: key -> (model, editable)."""
    out = {}
    for model, model_admin in admin.site._registry.items():
        kind = getattr(model_admin, "admin_kind", None)
        key = f"{model._meta.app_label}.{model.__name__}"
        if kind and key not in EXCLUDED:
            out[key] = (model, kind == "config")
    return dict(sorted(out.items()))


def resolve(app_label, model_name):
    """(key, model, editable) for a managed model, or None. Links use the lowercase model name."""
    for key, (model, editable) in managed_models().items():
        if model._meta.app_label == app_label and model._meta.model_name == model_name.lower():
            return key, model, editable
    return None


def visible_fields(model):
    """Field names shown in lists and forms: no secrets, no money fields, no auto-generated primary keys."""
    return [f for f in model._meta.concrete_fields
            if not f.primary_key and not SENSITIVE.search(f.name) and f.name not in MONEY_FIELDS]


def list_columns(model):
    cols = [f for f in visible_fields(model) if isinstance(f, SIMPLE)]
    return cols[:6] or visible_fields(model)[:4]


def search_fields(model):
    return [f.name for f in visible_fields(model) if isinstance(f, (models.CharField, models.TextField))][:3]


class _StyledForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "w-full border border-slate-300 rounded-xl px-3 py-2 text-sm bg-white")


def form_for(model):
    fields = [f.name for f in visible_fields(model) if f.editable]
    fields += [f.name for f in model._meta.many_to_many if f.editable]
    return forms.modelform_factory(model, form=_StyledForm, fields=fields)


def read_only_rows(model, obj):
    return [(f.verbose_name, getattr(obj, f.attname)) for f in visible_fields(model)]
