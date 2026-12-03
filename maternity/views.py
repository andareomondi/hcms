"""Maternity screens. Each action calls a service; capabilities are checked there and here."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.pagination import paginate
from patients import services as patient_services
from patients.models import Patient
from rules import Cap
from staff.decorators import capability_required

from . import services as m
from .models import Delivery, Pregnancy


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


@capability_required(Cap.MATERNITY_RECORD)
def pregnancy_list(request):
    qs = Pregnancy.objects.select_related("patient").order_by("-opened_at")
    page = paginate(request, qs, "page")
    rows = [{"p": p, "name": _name(p.patient)} for p in page]
    return render(request, "maternity/list.html", {"page_obj": page, "rows": rows})


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def open_pregnancy(request):
    number = (request.POST.get("hospital_number") or "").strip()
    patient = Patient.objects.filter(hospital_number=number).first()
    if patient is None:
        messages.error(request, "No patient has that hospital number.")
        return redirect(reverse("maternity:list"))
    try:
        pregnancy = m.open_pregnancy(request.user, patient, request.POST)
        messages.success(request, "Pregnancy record opened.")
        return redirect("maternity:detail", pk=pregnancy.pk)
    except ValidationError as exc:
        _show(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "Not allowed.")
    return redirect(reverse("maternity:list"))


@capability_required(Cap.MATERNITY_RECORD)
def detail(request, pk):
    pregnancy = get_object_or_404(Pregnancy.objects.select_related("patient"), pk=pk)
    visits = pregnancy.anc_visits.order_by("visit_date")
    delivery = getattr(pregnancy, "delivery", None)
    newborns = delivery.newborns.all() if delivery else []
    return render(request, "maternity/detail.html", {
        "p": pregnancy, "name": _name(pregnancy.patient), "visits": visits,
        "delivery": delivery, "newborns": newborns,
        "delivery_types": Delivery.TYPE, "outcomes": Delivery.OUTCOME})


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def add_anc(request, pk):
    pregnancy = get_object_or_404(Pregnancy, pk=pk)
    try:
        m.record_anc(request.user, pregnancy, request.POST)
        messages.success(request, "Antenatal visit saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:detail", pk=pregnancy.pk)


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def add_delivery(request, pk):
    pregnancy = get_object_or_404(Pregnancy, pk=pk)
    try:
        m.record_delivery(request.user, pregnancy, request.POST)
        messages.success(request, "Delivery recorded. The pregnancy is now closed.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:detail", pk=pregnancy.pk)


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def add_newborn(request, pk):
    pregnancy = get_object_or_404(Pregnancy, pk=pk)
    delivery = getattr(pregnancy, "delivery", None)
    if delivery is None:
        messages.error(request, "Record the delivery first.")
        return redirect("maternity:detail", pk=pregnancy.pk)
    try:
        m.add_newborn(request.user, delivery, request.POST)
        messages.success(request, "Newborn recorded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:detail", pk=pregnancy.pk)
