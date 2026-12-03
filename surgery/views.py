"""Theatre screens. Each action calls a service."""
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
from triage.models import Encounter

from . import services as s
from .models import SurgicalCase, SurgicalProcedure, Theatre, TheatreRecord

LIST_CAPS = (Cap.SURGERY_RECORD, Cap.SURGERY_BOOK)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def theatre_list(request):
    if not request.user.is_authenticated or not any(has_capability(request.user, c) for c in LIST_CAPS):
        raise PermissionDenied
    status = request.GET.get("status", "open")
    qs = SurgicalCase.objects.select_related("encounter__patient", "procedure", "theatre")
    if status == "open":
        qs = qs.filter(status__in=SurgicalCase.OPEN_STATES)
    elif status in dict(SurgicalCase.STATUS):
        qs = qs.filter(status=status)
    else:
        status = "open"
        qs = qs.filter(status__in=SurgicalCase.OPEN_STATES)
    page = paginate(request, qs.order_by("scheduled_start"), "page")
    rows = [{"case": c, "name": _name(c.encounter.patient)} for c in page]
    caps = {n: has_capability(request.user, getattr(Cap, n)) for n in ("SURGERY_RECORD", "SURGERY_BOOK")}
    return render(request, "surgery/list.html", {
        "page_obj": page, "rows": rows, "status": status, "statuses": SurgicalCase.STATUS,
        "caps": caps, "checklist": SurgicalCase.CHECKLIST, "recovery": TheatreRecord.RECOVERY})


def case_detail(request, pk):
    if not (has_capability(request.user, Cap.SURGERY_RECORD) or has_capability(request.user, Cap.SURGERY_BOOK)):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase.objects.select_related("encounter__patient", "procedure", "theatre"), pk=pk)
    caps = {n: has_capability(request.user, getattr(Cap, n)) for n in ("SURGERY_RECORD", "SURGERY_BOOK")}
    rows = [{"case": case, "name": _name(case.encounter.patient)}]
    return render(request, "surgery/case.html", {"rows": rows, "caps": caps,
                                                 "checklist": SurgicalCase.CHECKLIST, "recovery": TheatreRecord.RECOVERY})


@require_POST
def checklist(request, pk):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.update_checklist(request.user, case, request.POST)
        messages.success(request, "Checklist saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def start(request, pk):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.start(request.user, case)
        messages.success(request, "Case started in theatre.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def complete(request, pk):
    if not has_capability(request.user, Cap.SURGERY_RECORD):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.complete(request.user, case, request.POST)
        messages.success(request, "Theatre record saved and case completed.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def stop(request, pk):
    if not has_capability(request.user, Cap.SURGERY_BOOK):
        raise PermissionDenied
    case = get_object_or_404(SurgicalCase, pk=pk)
    try:
        s.stop(request.user, case, request.POST.get("kind", ""), request.POST.get("reason", ""))
        messages.success(request, "Case updated.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:case", args=[case.pk]))


@require_POST
def book(request, encounter_pk):
    encounter = get_object_or_404(Encounter, pk=encounter_pk)
    try:
        s.book(request.user, encounter, request.POST)
        messages.success(request, "Surgery booked. It is added to the bill as provisional.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


@capability_required(Cap.SURGERY_CATALOGUE)
def catalogue(request):
    return render(request, "surgery/catalogue.html", {
        "procedures": SurgicalProcedure.objects.select_related("price_item").order_by("name"),
        "theatres": Theatre.objects.all(),
        "prices": PriceItem.objects.filter(active=True).order_by("name")})


@require_POST
@capability_required(Cap.SURGERY_CATALOGUE)
def save_procedure(request, pk=None):
    procedure = get_object_or_404(SurgicalProcedure, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        s.save_procedure(request.user, data, procedure=procedure)
        messages.success(request, "Procedure saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:catalogue"))


@require_POST
@capability_required(Cap.SURGERY_CATALOGUE)
def save_theatre(request):
    try:
        s.save_theatre(request.user, {**request.POST.dict(), "active": request.POST.get("active") == "on"})
        messages.success(request, "Theatre saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("surgery:catalogue"))
