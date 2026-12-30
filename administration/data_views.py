"""Views for the in-app data manager. Gated by the DATA_MANAGE capability (admin role and superusers)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from core.audit import log_action
from rules import Cap
from staff.permissions import has_capability

from . import data_manager as dm

PAGE_SIZE = 25


def _gate(request):
    if not has_capability(request.user, Cap.DATA_MANAGE):
        raise PermissionDenied


def _resolve_or_404(app_label, model_name):
    found = dm.resolve(app_label, model_name)
    if found is None:
        raise Http404("This model is not managed here.")
    return found


@login_required
def data_index(request):
    _gate(request)
    groups = {}
    for key, (model, editable) in dm.managed_models().items():
        groups.setdefault(model._meta.app_label, []).append({
            "key": key, "app": model._meta.app_label, "name": model._meta.model_name,
            "label": model._meta.verbose_name_plural.capitalize(), "editable": editable,
            "count": model.objects.count(),
        })
    return render(request, "administration/data/index.html", {"groups": groups})


@login_required
def data_list(request, app_label, model_name):
    _gate(request)
    key, model, editable = _resolve_or_404(app_label, model_name)
    query = (request.GET.get("q") or "").strip()
    rows = model.objects.all()
    if query:
        cond = Q()
        for name in dm.search_fields(model):
            cond |= Q(**{f"{name}__icontains": query})
        rows = rows.filter(cond) if cond else rows
    rows = rows.order_by("pk")
    page = Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page"))
    columns = dm.list_columns(model)
    table = [{"pk": obj.pk, "cells": [getattr(obj, c.attname) for c in columns]} for obj in page]
    return render(request, "administration/data/list.html", {
        "key": key, "model": model, "label": model._meta.verbose_name_plural.capitalize(),
        "editable": editable, "columns": columns, "table": table, "page": page, "query": query,
        "app_label": app_label, "model_name": model_name,
    })


@login_required
def data_create(request, app_label, model_name):
    _gate(request)
    key, model, editable = _resolve_or_404(app_label, model_name)
    if not editable:
        raise PermissionDenied("This is a read-only record.")
    Form = dm.form_for(model)
    form = Form(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj._history_user = request.user
        obj._change_reason = "Added in data manager"
        obj.save()
        log_action(request.user, "data.created", obj, {"model": key, "pk": str(obj.pk)})
        messages.success(request, f"Added {model._meta.verbose_name} {obj}.")
        return redirect("administration:data_edit", app_label=app_label, model_name=model_name, pk=obj.pk)
    return render(request, "administration/data/form.html", {
        "key": key, "model": model, "form": form, "obj": None, "editable": True, **_names(model),
        "app_label": app_label, "model_name": model_name,
    })


def _names(model):
    """Plain names for templates, which may not read model._meta."""
    return {"verbose_name": model._meta.verbose_name, "verbose_name_plural": model._meta.verbose_name_plural}


@login_required
def data_edit(request, app_label, model_name, pk):
    _gate(request)
    key, model, editable = _resolve_or_404(app_label, model_name)
    obj = get_object_or_404(model, pk=pk)
    if not editable:
        return render(request, "administration/data/form.html", {
            "key": key, "model": model, "form": None, "obj": obj, "editable": False, **_names(model),
            "rows": dm.read_only_rows(model, obj), "app_label": app_label, "model_name": model_name,
        })
    Form = dm.form_for(model)
    form = Form(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        changed = sorted(form.changed_data)
        if changed:
            obj = form.save(commit=False)
            obj._history_user = request.user
            obj._change_reason = "Changed in data manager: " + ", ".join(changed)[:90]
            obj.save()
            log_action(request.user, "data.updated", obj, {"model": key, "pk": str(obj.pk), "fields": changed})
            messages.success(request, f"Saved {model._meta.verbose_name} {obj}.")
        else:
            messages.info(request, "Nothing changed.")
        return redirect("administration:data_edit", app_label=app_label, model_name=model_name, pk=obj.pk)
    return render(request, "administration/data/form.html", {
        "key": key, "model": model, "form": form, "obj": obj, "editable": True, **_names(model),
        "app_label": app_label, "model_name": model_name,
    })
