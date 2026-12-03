"""Radiology screens. Each action calls a service; capabilities are checked there and here."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from billing.models import PriceItem
from core.pagination import paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as rd
from .models import ImagingOrder, ImagingProcedure

WORK_CAPS = (Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_VERIFY)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def worklist(request):
    user = request.user
    if not user.is_authenticated or not any(has_capability(user, c) for c in WORK_CAPS):
        raise PermissionDenied
    status = request.GET.get("status", "open")
    qs = ImagingOrder.objects.select_related("encounter__patient", "procedure")
    if status == "open":
        qs = qs.filter(status__in=ImagingOrder.OPEN_STATES)
    elif status in dict(ImagingOrder.STATUS):
        qs = qs.filter(status=status)
    else:
        status = "open"
        qs = qs.filter(status__in=ImagingOrder.OPEN_STATES)
    page = paginate(request, qs.order_by("-priority", "ordered_at"), "page")
    rows = [{"order": o, "name": _name(o.encounter.patient), "report": rd.current_report(o)} for o in page]
    caps = {name: has_capability(user, getattr(Cap, name)) for name in
            ("RADIOLOGY_PERFORM", "RADIOLOGY_REPORT", "RADIOLOGY_VERIFY")}
    return render(request, "radiology/worklist.html", {
        "page_obj": page, "rows": rows, "status": status, "statuses": ImagingOrder.STATUS, "caps": caps})


@require_POST
def action(request, pk):
    if not any(has_capability(request.user, c) for c in WORK_CAPS):
        raise PermissionDenied
    order = get_object_or_404(ImagingOrder.objects.select_related("encounter__patient", "procedure"), pk=pk)
    p = request.POST
    steps = {
        "arrive": lambda: rd.arrive(request.user, order),
        "perform": lambda: rd.perform(request.user, order),
        "report": lambda: rd.report(request.user, order, p),
        "verify": lambda: rd.verify(request.user, order, p.get("reason", "")),
        "release": lambda: rd.release(request.user, order),
        "amend": lambda: rd.amend(request.user, order, p),
    }
    step = steps.get(p.get("action"))
    if step is None:
        messages.error(request, "That action is not known.")
    else:
        try:
            step()
            messages.success(request, "Saved.")
        except ValidationError as exc:
            _show(request, exc)
    return redirect(reverse("radiology:worklist"))


@capability_required(Cap.RADIOLOGY_CATALOGUE)
def catalogue(request):
    procedures = paginate(request, ImagingProcedure.objects.select_related("price_item").order_by("name"), "page")
    editing = ImagingProcedure.objects.filter(pk=request.GET.get("edit")).first() if request.GET.get("edit") else None
    return render(request, "radiology/catalogue.html", {
        "page_obj": procedures, "procedures": procedures, "editing": editing,
        "modalities": ImagingProcedure.MODALITY,
        "prices": PriceItem.objects.filter(active=True).order_by("name")})


@require_POST
@capability_required(Cap.RADIOLOGY_CATALOGUE)
def save_procedure(request, pk=None):
    procedure = get_object_or_404(ImagingProcedure, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        rd.save_procedure(request.user, data, procedure=procedure)
        messages.success(request, "Procedure saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("radiology:catalogue"))
