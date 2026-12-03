from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

import rules
from billing import services as billing
from core.pagination import keep_query, paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability
from lab import services as lab
from lab.models import LabPanel
from pharmacy import services as pharmacy
from pharmacy.models import Medicine, Prescription
from radiology import services as radiology
from radiology.models import ImagingOrder, ImagingProcedure
from surgery.models import SurgicalCase, SurgicalProcedure, Theatre
from wards.models import Admission, Bed
from lab.models import TestCatalogue
from triage import services as triage
from triage.models import Encounter, QueueEntry
from triage.services import on_duty_as_doctor

from . import services as d
from .models import ClinicalNote


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _show(request, exc):
    for message in exc.messages:
        messages.error(request, message)


@capability_required(Cap.CLINICAL_CONSULT)
def dashboard(request):
    """My patients: the consultation in progress, then the patients assigned to me who are waiting."""
    now = timezone.now()
    on_shift = on_duty_as_doctor(request.user)
    current = (QueueEntry.objects.filter(doctor=request.user, status="IN_CONSULTATION")
               .select_related("encounter__patient").first())
    waiting_qs = (QueueEntry.objects.filter(doctor=request.user, status="WAITING")
                  .select_related("encounter__patient").order_by("-priority", "joined_at"))
    waiting = paginate(request, waiting_qs)
    waiting.object_list = [{"entry": e, "name": _name(e.encounter.patient),
                            "wait": int((now - e.joined_at).total_seconds() // 60),
                            "ready": billing.prepay_cleared(e.encounter)}
                           for e in waiting.object_list]
    return render(request, "doctors_portal/dashboard.html", {
        "on_shift": on_shift, "current": current,
        "current_name": _name(current.encounter.patient) if current else "",
        "waiting": waiting, "keep": keep_query(request),
        "priorities": rules.queue_priorities(), "can_call": on_shift and current is None})


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def call_next(request):
    try:
        entry = triage.call_next(request.user, request.user)
    except ValidationError as exc:
        _show(request, exc)
        return redirect("doctors_portal:dashboard")
    messages.success(request, f"Called {entry.encounter.patient.hospital_number}.")
    return redirect("doctors_portal:consultation", pk=entry.encounter.pk)


@capability_required(Cap.CLINICAL_CONSULT)
def consultation(request, pk):
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    notes = paginate(request, d.search_notes(encounter.clinical_notes.select_related("author")
                     .prefetch_related("addenda__author"), request.GET.get("q", "")).order_by("-created_at"), "notes_page")
    allergies = [a for a in encounter.patient.allergies.order_by("-recorded_at")
                 if patient_services.allergy_status(a) == "ACTIVE"]
    previous = (Encounter.objects.filter(patient=encounter.patient).exclude(pk=encounter.pk)
                .order_by("-opened_at")[:10])
    vitals = list(encounter.vitals.order_by("-recorded_at")[:10])
    return render(request, "doctors_portal/consultation.html", {
        "encounter": encounter, "entry": entry, "name": _name(encounter.patient),
        "type_label": rules.encounter_types()[encounter.encounter_type]["label"],
        "vitals": vitals, "latest": vitals[0] if vitals else None,
        "notes": notes, "keep": keep_query(request),
        "in_progress": entry.status == "IN_CONSULTATION",
        "balance": billing.balance(encounter), "cleared": billing.prepay_cleared(encounter),
        "lab_rows": [{"order": o, "result": lab.current_result(o) if o.status == "RELEASED" else None}
                     for o in encounter.lab_orders.select_related("test").order_by("ordered_at")],
        "tests": TestCatalogue.objects.filter(active=True, price_item__isnull=False).order_by("name"),
        "medicines": Medicine.objects.filter(active=True, price_item__isnull=False).order_by("generic_name"),
        "prescriptions": encounter.prescriptions.select_related("medicine").order_by("prescribed_at"),
        "procedures": ImagingProcedure.objects.filter(active=True, price_item__isnull=False).order_by("name"),
        "surgery_rows": [{"case": c, "record": getattr(c, "record", None)} for c in
                         SurgicalCase.objects.filter(encounter=encounter).select_related("procedure", "theatre").order_by("-booked_at")],
        "surgery_procedures": SurgicalProcedure.objects.filter(active=True, price_item__active=True).order_by("name"),
        "theatres": Theatre.objects.filter(active=True).order_by("name"),
        "can_book_surgery": has_capability(request.user, Cap.SURGERY_BOOK),
        "imaging_rows": [{"order": o, "report": radiology.current_report(o)} for o in
                         encounter.imaging_orders.select_related("procedure").order_by("ordered_at")],
        "admission": Admission.objects.filter(patient=encounter.patient, status__in=Admission.ACTIVE).first(),
        "vacant_beds": Bed.objects.filter(status="VACANT", ward__active=True).select_related("ward"),
        "admission_types": Admission.TYPE,
        "allergies": allergies, "previous_encounters": previous, "search_q": request.GET.get("q", ""),
        "contrast_allergies": [a for a in allergies if any(k in a.substance.lower() for k in ("contrast", "iodin"))],
        "note_templates": d.note_templates(),
        "panels": LabPanel.objects.filter(active=True, price_item__isnull=False).order_by("name"),
        "referral_doctors": [u for u in triage.doctors_on_duty() if u.pk != request.user.pk],
        "referrals": encounter.referrals.select_related("from_doctor", "to_doctor")[:10],
        "can_admit": has_capability(request.user, Cap.CLINICAL_ADMIT)})


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def order_lab(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    if request.POST.get("panel"):
        panel = LabPanel.objects.filter(pk=request.POST.get("panel")).first()
        if panel is None:
            messages.error(request, "Choose a panel from the list.")
            return redirect("doctors_portal:consultation", pk=encounter.pk)
        try:
            d.order_panel(request.user, entry, panel)
            messages.success(request, f"{panel.name} ordered as one bill.")
        except ValidationError as exc:
            _show(request, exc)
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    try:
        test = TestCatalogue.objects.get(pk=request.POST.get("test", ""))
    except (TestCatalogue.DoesNotExist, ValueError, ValidationError):
        messages.error(request, "Choose a test from the list.")
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    try:
        d.order_lab(request.user, entry, test)
        messages.success(request, f"{test.name} ordered. It is added to the bill as provisional.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


def _lookup(model, value):
    try:
        return model.objects.get(pk=value)
    except (model.DoesNotExist, ValueError, ValidationError):
        return None


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def prescribe(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    medicine = _lookup(Medicine, request.POST.get("medicine"))
    if medicine is None:
        messages.error(request, "Choose a medicine from the list.")
    else:
        try:
            d.prescribe(request.user, entry, medicine, request.POST)
            messages.success(request, f"{medicine} prescribed. Pharmacy will dispense it.")
        except ValidationError as exc:
            _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def order_imaging(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    procedure = _lookup(ImagingProcedure, request.POST.get("procedure"))
    if procedure is None:
        messages.error(request, "Choose an imaging procedure from the list.")
    else:
        try:
            d.order_imaging(request.user, entry, procedure, request.POST)
            messages.success(request, f"{procedure.name} ordered. It is added to the bill as provisional.")
        except ValidationError as exc:
            _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def add_note(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    p = request.POST
    try:
        d.add_note(request.user, entry, complaint=p.get("presenting_complaint"),
                   examination=p.get("examination"), diagnosis=p.get("diagnosis"), plan=p.get("plan"))
        messages.success(request, "Clinical note saved.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def add_addendum(request, pk):
    note = get_object_or_404(ClinicalNote.objects.select_related("encounter"), pk=pk)
    entry = d.assigned_entry(request.user, note.encounter)
    try:
        d.add_addendum(request.user, entry, note, request.POST.get("text"))
        messages.success(request, "Addendum added. The note itself is unchanged.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=note.encounter_id)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def complete(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    try:
        d.complete(request.user, entry)
    except ValidationError as exc:
        _show(request, exc)
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    messages.success(request, "Visit completed. The bill is with the billing desk.")
    return redirect("doctors_portal:dashboard")


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def refer(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    from django.contrib.auth import get_user_model
    to_user = get_user_model().objects.filter(pk=request.POST.get("to_doctor", "")).first()
    if to_user is None:
        messages.error(request, "Choose a doctor to refer to.")
        return redirect("doctors_portal:consultation", pk=pk)
    try:
        d.refer(request.user, entry, to_user, request.POST.get("reason", ""))
        messages.success(request, "Patient referred. The visit now waits for that doctor.")
        return redirect("doctors_portal:dashboard")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("doctors_portal:consultation", pk=pk)


@capability_required(Cap.CLINICAL_CONSULT)
def handover(request):
    return render(request, "doctors_portal/handover.html", {"rows": d.handover_rows(request.user)})


@capability_required(Cap.CLINICAL_CONSULT)
def note_pdf(request, pk):
    """A single clinical note as PDF, for the treating team. Same access as the consultation room."""
    import io
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from core.audit import log_action

    note = get_object_or_404(ClinicalNote.objects.select_related("encounter__patient", "author"), pk=pk)
    d.assigned_entry(request.user, note.encounter)
    patient = note.encounter.patient
    styles = getSampleStyleSheet()
    from xml.sax.saxutils import escape as esc
    story = [Paragraph("Clinical note", styles["Title"]),
             Paragraph(f"Patient {esc(patient.hospital_number)} · visit {esc(note.encounter.opened_at.strftime('%d %b %Y %H:%M'))}", styles["Normal"]),
             Paragraph(f"Written by {esc(note.author.get_full_name() or note.author.email)} on {esc(note.created_at.strftime('%d %b %Y %H:%M'))}", styles["Normal"]),
             Spacer(1, 12)]
    for label, value in [("Presenting complaint", note.presenting_complaint), ("Examination", note.examination),
                         ("Diagnosis", note.diagnosis), ("Treatment plan", note.plan)]:
        if value:
            story += [Paragraph(f"<b>{label}:</b> {esc(value)}", styles["Normal"]), Spacer(1, 6)]
    for add in note.addenda.select_related("author"):
        story.append(Paragraph(f"<i>Addendum {esc(add.created_at.strftime('%d %b %Y %H:%M'))} by {esc(add.author.email)}:</i> {esc(add.text)}", styles["Normal"]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title="Clinical note").build(story)
    log_action(request.user, "clinical.note_exported", patient,
               {"description": f"Clinical note exported as PDF for {patient.hospital_number}."})
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="note-{patient.hospital_number}.pdf"'
    return response

