from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from core.models import AuditEvent
from core.pagination import paginate
"""Ward and bed screens. Each action calls a service; capabilities are checked there and here."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as w
from .models import Admission, Bed, BedType, Ward

BOARD_CAPS = (Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT)


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


def board(request):
    if not request.user.is_authenticated or not any(has_capability(request.user, c) for c in BOARD_CAPS):
        raise PermissionDenied
    occupants = {a.bed_id: a for a in Admission.objects.filter(status__in=Admission.ACTIVE)
                 .select_related("patient", "encounter")}
    wards = []
    for ward in Ward.objects.all().prefetch_related("beds"):
        beds = []
        for bed in ward.beds.all():
            adm = occupants.get(bed.pk)
            beds.append({"bed": bed, "admission": adm, "name": _name(adm.patient) if adm else ""})
        wards.append({"ward": ward, "beds": beds,
                      "vacant": sum(1 for b in beds if b["bed"].status == "VACANT"),
                      "occupied": sum(1 for b in beds if b["admission"]),
                      "cleaning": sum(1 for b in beds if b["bed"].status == "CLEANING"),
                      "out_of_service": sum(1 for b in beds if b["bed"].status == "OUT_OF_SERVICE")})
    caps = {n: has_capability(request.user, getattr(Cap, n)) for n in
            ("BED_MANAGE", "ADMISSION_TRANSFER", "CLINICAL_ADMIT", "BEDDAY_POST")}
    vacant_beds = Bed.objects.filter(status="VACANT", ward__active=True).select_related("ward")
    admitted = Admission.objects.filter(status__in=Admission.ACTIVE).select_related("patient", "bed__ward")
    last_run = AuditEvent.objects.filter(action="wards.bed_days_run").order_by("-created_at").first()
    return render(request, "wards/board.html", {
        "bed_days_last_run": last_run.created_at if last_run else None,
        "wards": wards, "caps": caps, "vacant_beds": vacant_beds,
        "admitted": [{"adm": a, "name": _name(a.patient)} for a in admitted]})


@capability_required(Cap.WARD_CONFIGURE)
def setup(request):
    # Patient names show only to people who may view patients. No role holds bed-board rights and
    # ward setup together, so gating on the board would hide names from every setup user.
    can_see_names = has_capability(request.user, Cap.PATIENT_VIEW)
    occupants = {a.bed_id: a for a in Admission.objects.filter(status__in=Admission.ACTIVE)
                 .select_related("patient")}
    wards = []
    for ward in Ward.objects.all().prefetch_related("beds__bed_type"):
        beds = []
        for bed in ward.beds.all():
            adm = occupants.get(bed.pk)
            beds.append({"bed": bed, "admission": adm,
                         "name": _name(adm.patient) if adm and can_see_names else ""})
        occupied = sum(1 for b in beds if b["admission"])
        wards.append({"ward": ward, "beds": beds, "bed_total": len(beds), "occupied": occupied,
                      "occupancy_rate": round(occupied / len(beds) * 100) if beds else 0,
                      "vacant": sum(1 for b in beds if b["bed"].status == "VACANT"),
                      "cleaning": sum(1 for b in beds if b["bed"].status == "CLEANING"),
                      "out_of_service": sum(1 for b in beds if b["bed"].status == "OUT_OF_SERVICE")})
    return render(request, "wards/setup.html", {
        "wards": wards, "bed_count": Bed.objects.count(), "bed_types": BedType.objects.all(),
        "can_see_names": can_see_names})


@require_POST
@capability_required(Cap.WARD_CONFIGURE)
def save_bed_type(request, pk=None):
    bed_type = get_object_or_404(BedType, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        w.save_bed_type(request.user, data, bed_type=bed_type)
        messages.success(request, "Bed type saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:setup"))


@require_POST
@capability_required(Cap.WARD_CONFIGURE)
def set_bed_type(request, pk):
    bed = get_object_or_404(Bed, pk=pk)
    bed_type = BedType.objects.filter(pk=request.POST.get("bed_type") or None).first() \
        if request.POST.get("bed_type") else None
    try:
        w.set_bed_type(request.user, bed, bed_type)
        messages.success(request, "Bed type set.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:setup"))


@require_POST
def post_bed_days(request):
    if not has_capability(request.user, Cap.BEDDAY_POST):
        raise PermissionDenied
    try:
        posted = w.post_bed_days(request.user)
        messages.success(request, f"Posted {posted} bed-day charge(s) as provisional.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:board"))


@require_POST
@capability_required(Cap.WARD_CONFIGURE)
def save_ward(request, pk=None):
    ward = get_object_or_404(Ward, pk=pk) if pk else None
    data = {**request.POST.dict(), "active": request.POST.get("active") == "on"}
    try:
        w.save_ward(request.user, data, ward=ward)
        messages.success(request, "Ward saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:setup"))


@require_POST
@capability_required(Cap.WARD_CONFIGURE)
def toggle_ward(request, pk):
    ward = get_object_or_404(Ward, pk=pk)
    try:
        w.set_ward_active(request.user, ward, request.POST.get("active") == "on")
        messages.success(request, "Ward updated.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:setup"))


@require_POST
@capability_required(Cap.WARD_CONFIGURE)
def update_bed(request, pk):
    bed = get_object_or_404(Bed, pk=pk)
    try:
        w.update_bed(request.user, bed, {"label": request.POST.get("label", ""),
                                         "isolation": request.POST.get("isolation") == "on"})
        messages.success(request, "Bed updated.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:setup"))


@require_POST
@capability_required(Cap.WARD_CONFIGURE)
def add_bed(request, pk):
    ward = get_object_or_404(Ward, pk=pk)
    try:
        w.add_bed(request.user, ward, {"label": request.POST.get("label", ""),
                                       "isolation": request.POST.get("isolation") == "on"})
        messages.success(request, "Bed added.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:setup"))


@require_POST
def bed_status(request, pk):
    if not has_capability(request.user, Cap.BED_MANAGE):
        raise PermissionDenied
    bed = get_object_or_404(Bed, pk=pk)
    try:
        w.set_bed_status(request.user, bed, request.POST.get("status", ""), request.POST.get("reason", ""))
        messages.success(request, "Bed updated.")
    except ValidationError as exc:
        _show(request, exc)
    if request.POST.get("next") == "setup":
        return redirect(reverse("wards:setup"))
    return redirect(reverse("wards:board"))


@require_POST
def transfer(request, pk):
    if not has_capability(request.user, Cap.ADMISSION_TRANSFER):
        raise PermissionDenied
    adm = get_object_or_404(Admission, pk=pk)
    try:
        to_bed = Bed.objects.get(pk=request.POST.get("to_bed") or None) if request.POST.get("to_bed") else None
    except (Bed.DoesNotExist, ValueError, ValidationError):
        to_bed = None
    if to_bed is None:
        messages.error(request, "Choose a vacant bed.")
        return redirect(reverse("wards:board"))
    try:
        w.transfer(request.user, adm, to_bed, request.POST.get("reason", ""))
        messages.success(request, "Patient transferred.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:board"))


@require_POST
@require_POST
@capability_required(Cap.ADMISSION_TRANSFER)
def request_discharge(request, pk):
    adm = get_object_or_404(Admission, pk=pk)
    try:
        w.request_discharge(request.user, adm)
        messages.success(request, "Discharge requested. The bed stays occupied until a doctor approves.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:board"))


@require_POST
@capability_required(Cap.CLINICAL_ADMIT)
def approve_discharge(request, pk):
    adm = get_object_or_404(Admission, pk=pk)
    try:
        w.approve_discharge(request.user, adm, request.POST, request.POST.get("confirm_token", ""))
        messages.success(request, "Patient discharged. The bed is being cleaned.")
    except w.DischargeConfirmationRequired as exc:
        return render(request, "wards/confirm_discharge.html", {
            "adm": adm, "token": exc.token, "fields": request.POST})
    except ValidationError as exc:
        _show(request, exc)
    return redirect(reverse("wards:board"))


def _can_see_beds(user):
    return any(has_capability(user, c) for c in (Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT))


@capability_required(Cap.BED_MANAGE)
def bed_history(request, pk):
    bed = get_object_or_404(Bed.objects.select_related("ward"), pk=pk)
    logs = bed.status_log.select_related("actor").order_by("-changed_at")[:200]
    stays = bed.admissions.select_related("patient", "encounter").order_by("-admitted_at")[:100]
    return render(request, "wards/bed_history.html", {"bed": bed, "logs": logs, "stays": stays})


def occupancy(request):
    if not _can_see_beds(request.user):
        raise PermissionDenied
    ward_id = request.GET.get("ward", "")
    day_raw = (request.GET.get("date") or "").strip()
    stays = Admission.objects.select_related("bed__ward", "patient").order_by("-admitted_at")
    if ward_id:
        stays = stays.filter(bed__ward_id=ward_id)
    if day_raw:
        try:
            day = date.fromisoformat(day_raw)
        except ValueError:
            messages.error(request, "Use a date in the format YYYY-MM-DD.")
        else:
            day_start = timezone.make_aware(datetime.combine(day, time.min))
            stays = stays.filter(admitted_at__lt=day_start + timedelta(days=1)).filter(
                Q(discharged_at__isnull=True) | Q(discharged_at__gt=day_start))
    page = paginate(request, stays, "page")
    return render(request, "wards/occupancy.html", {
        "page_obj": page, "rows": list(page), "wards": Ward.objects.order_by("name"),
        "ward_id": ward_id, "day": day_raw})


@require_POST
@capability_required(Cap.CLINICAL_ADMIT)
def admit(request, encounter_pk):
    from triage.models import Encounter
    encounter = get_object_or_404(Encounter, pk=encounter_pk)
    try:
        bed = Bed.objects.get(pk=request.POST.get("bed") or None)
    except (Bed.DoesNotExist, ValueError, ValidationError):
        messages.error(request, "Choose a vacant bed.")
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    try:
        w.admit(request.user, encounter, bed, request.POST)
        messages.success(request, f"Admitted to {bed}.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)
