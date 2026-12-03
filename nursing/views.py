"""Nursing screens for admitted patients. Each action calls a service."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.pagination import paginate
from patients import services as patient_services
from pharmacy.models import Prescription
from rules import Cap
from staff.decorators import capability_required
from wards.models import Admission

from .models import Administration

from . import services as n


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


@capability_required(Cap.NURSE_ADMINISTER)
def census(request):
    qs = Admission.objects.filter(status__in=Admission.ACTIVE).select_related("patient", "bed__ward")
    page = paginate(request, qs.order_by("bed__ward__name", "bed__label"), "page")
    rows = []
    for adm in page:
        last = adm.observations.first()
        rows.append({"adm": adm, "name": _name(adm.patient), "last": last, "overdue": n.overdue(adm)})
    return render(request, "nursing/census.html", {"page_obj": page, "rows": rows})


@capability_required(Cap.NURSE_ADMINISTER)
def patient(request, pk):
    adm = get_object_or_404(Admission.objects.select_related("patient", "bed__ward", "encounter"), pk=pk)
    prescriptions = Prescription.objects.filter(encounter=adm.encounter).exclude(status="CANCELLED") \
        .select_related("medicine").order_by("prescribed_at")
    obs = paginate(request, adm.observations.order_by("-recorded_at"), "obs_page")
    history = paginate(request, adm.administrations.select_related("prescription__medicine")
                       .order_by("-recorded_at"), "mar_page")
    latest = adm.observations.order_by("-recorded_at").first()
    return render(request, "nursing/patient.html", {
        "latest_news2": latest.news2 if latest else None,
        "adm": adm, "name": _name(adm.patient), "prescriptions": prescriptions,
        "obs": obs, "history": history, "overdue": n.overdue(adm),
        "interval": adm.bed.ward.observation_interval_hours, "outcomes": Administration.OUTCOME})


@require_POST
@capability_required(Cap.NURSE_ADMINISTER)
def observe(request, pk):
    adm = get_object_or_404(Admission, pk=pk)
    try:
        n.record_observation(request.user, adm, request.POST)
        messages.success(request, "Observations saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("nursing:patient", args=[adm.pk]))


@require_POST
@capability_required(Cap.NURSE_ADMINISTER)
def administer(request, pk):
    adm = get_object_or_404(Admission, pk=pk)
    rx = Prescription.objects.filter(pk=request.POST.get("prescription") or None).first() \
        if request.POST.get("prescription") else None
    if rx is None:
        messages.error(request, "Choose a prescription.")
        return redirect(reverse("nursing:patient", args=[adm.pk]))
    try:
        n.record_administration(request.user, adm, rx, request.POST.get("outcome", ""),
                                request.POST.get("dose_given", ""), request.POST.get("reason", ""))
        messages.success(request, "Dose recorded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("nursing:patient", args=[adm.pk]))
