"""Maternity screens. Each action calls a service; capabilities are checked there and here."""
from django.contrib import messages
from django.utils import timezone
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.pagination import paginate
from patients import services as patient_services
from patients.models import Patient
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as m
from triage.models import Encounter
from wards.models import Bed

from .models import Delivery, LabourBed, LabourStay, NameCorrection, Newborn, Pregnancy, Vaccination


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
    newborns = delivery.newborns.select_related("patient") if delivery else []
    babies = []
    for n in newborns:
        babies.append({"n": n, "vaccines": n.vaccinations.all(),
                       "corrections": n.name_corrections.order_by("-requested_at")[:5],
                       "batches": _vaccine_batches(n)})
    return render(request, "maternity/detail.html", {
        "p": pregnancy, "name": _name(pregnancy.patient), "visits": visits,
        "delivery": delivery, "babies": babies,
        "vaccine_total": sum(len(b["vaccines"]) for b in babies),
        "delivery_types": Delivery.TYPE, "outcomes": Delivery.OUTCOME,
        "open_encounters": Encounter.objects.filter(patient=pregnancy.patient, status="OPEN"),
        "can_catalogue": has_capability(request.user, Cap.MATERNITY_CATALOGUE),
        "can_correct": has_capability(request.user, Cap.PATIENT_CORRECT)})


def _vaccine_batches(newborn):
    from pharmacy.models import StockBatch
    from django.utils import timezone
    today = timezone.localdate()
    return {v.code: [b for b in StockBatch.objects.filter(medicine__code__iexact=v.code, expiry_date__gte=today)
                     .select_related("medicine")]
            for v in newborn.vaccinations.filter(given_at__isnull=True)}


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def record_newborn_vitals(request, pk):
    newborn = get_object_or_404(Newborn.objects.select_related("delivery__pregnancy"), pk=pk)
    try:
        m.record_newborn_vitals(request.user, newborn, request.POST)
        messages.success(request, "Vitals at birth saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:detail", pk=newborn.delivery.pregnancy_id)


@capability_required(Cap.MATERNITY_RECORD)
def after_birth_report(request, pk):
    from django.http import HttpResponse
    from access.audit_actions import AuditAction
    from core.audit import log_action
    from maternity.report import build_after_birth_report
    pregnancy = get_object_or_404(Pregnancy.objects.select_related("patient"), pk=pk)
    if getattr(pregnancy, "delivery", None) is None:
        messages.error(request, "Record the delivery before making the after-birth report.")
        return redirect("maternity:detail", pk=pregnancy.pk)
    pdf = build_after_birth_report(pregnancy)
    log_action(request.user, AuditAction.AFTER_BIRTH_REPORT_DOWNLOADED, pregnancy.patient,
               {"description": "After-birth report downloaded."})
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="after-birth-{pregnancy.pk}.pdf"'
    return response


@capability_required(Cap.MATERNITY_RECORD)
def labour_board(request):
    stays = LabourStay.objects.filter(status="ACTIVE").select_related("pregnancy__patient", "bed", "encounter")
    beds = LabourBed.objects.filter(active=True)
    occupied = {s.bed_id for s in stays}
    open_encounters = Encounter.objects.filter(status="OPEN").select_related("patient")[:200]
    wards_beds = Bed.objects.filter(status="VACANT", ward__active=True).select_related("ward")
    rows = [{"s": s, "name": _name(s.pregnancy.patient)} for s in stays]
    return render(request, "maternity/labour.html", {
        "rows": rows, "free_beds": [b for b in beds if b.pk not in occupied], "beds": beds,
        "pregnancies": Pregnancy.objects.filter(status="ACTIVE").select_related("patient"),
        "open_encounters": open_encounters, "ward_beds": wards_beds,
        "can_catalogue": has_capability(request.user, Cap.MATERNITY_CATALOGUE)})


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def admit_labour(request):
    pregnancy = get_object_or_404(Pregnancy, pk=request.POST.get("pregnancy"))
    bed = get_object_or_404(LabourBed, pk=request.POST.get("bed"))
    encounter = get_object_or_404(Encounter, pk=request.POST.get("encounter"))
    try:
        m.admit_labour(request.user, pregnancy, bed, encounter)
        messages.success(request, "Admitted to labour.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:labour")


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def move_to_ward(request, pk):
    stay = get_object_or_404(LabourStay, pk=pk)
    bed = get_object_or_404(Bed, pk=request.POST.get("ward_bed"))
    try:
        m.move_to_ward(request.user, stay, bed, request.POST)
        messages.success(request, "Moved to the ward bed.")
    except ValidationError as exc:
        _show(request, exc)
    except PermissionDenied as exc:
        messages.error(request, str(exc) or "Not allowed.")
    return redirect("maternity:labour")


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def request_name_correction(request, pk):
    newborn = get_object_or_404(Newborn, pk=pk)
    try:
        m.request_name_correction(request.user, newborn, request.POST)
        messages.success(request, "Correction sent for approval by a second person.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:detail", pk=newborn.delivery.pregnancy_id)


@require_POST
@capability_required(Cap.PATIENT_CORRECT)
def decide_name_correction(request, pk):
    correction = get_object_or_404(NameCorrection.objects.select_related("newborn__delivery"), pk=pk)
    approve = request.POST.get("decision") == "approve"
    try:
        m.decide_name_correction(request.user, correction, approve, request.POST.get("note", ""))
        messages.success(request, "Correction approved and applied." if approve else "Correction rejected.")
    except (ValidationError, PermissionDenied) as exc:
        if isinstance(exc, ValidationError):
            _show(request, exc)
        else:
            messages.error(request, str(exc) or "Not allowed.")
    return redirect("maternity:detail", pk=correction.newborn.delivery.pregnancy_id)


@require_POST
@capability_required(Cap.MATERNITY_RECORD)
def give_vaccine(request, pk):
    vaccination = get_object_or_404(Vaccination.objects.select_related("newborn__delivery"), pk=pk)
    from pharmacy.models import StockBatch
    batch = get_object_or_404(StockBatch, pk=request.POST.get("batch"))
    try:
        m.give_vaccine(request.user, vaccination, batch, timezone.now())
        messages.success(request, "Vaccine recorded.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("maternity:detail", pk=vaccination.newborn.delivery.pregnancy_id)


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


@capability_required(Cap.MATERNITY_RECORD)
def temporary_children(request):
    """Babies whose name is still temporary, with any correction waiting for a decision."""
    rows = []
    for newborn in m.temporary_children():
        pregnancy = newborn.delivery.pregnancy
        rows.append({"newborn": newborn, "pregnancy": pregnancy, "mother": _name(pregnancy.patient),
                     "pending": newborn.name_corrections.filter(status="PENDING").count()})
    return render(request, "maternity/temporary_children.html", {"rows": rows})
