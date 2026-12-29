import html
import json
from datetime import timedelta
from types import SimpleNamespace

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

import rules
from billing import services as billing
from billing.models import Charge
from core.pagination import keep_query, paginate
from patients import services as patient_services
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability
from lab import services as lab
from lab.models import LabPanel
from pharmacy import services as pharmacy
from pharmacy.models import Medicine, Prescription
from pharmacy.services import StockShortError
from radiology import services as radiology
from radiology.models import ImagingOrder, ImagingProcedure
from surgery.models import SurgicalCase, SurgicalProcedure, Theatre
from wards import services as ward_services
from wards.services import ADMISSION_REASON_MIN
from wards.models import Admission, Bed, Ward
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
    current = (
        QueueEntry.objects.filter(doctor=request.user, status="IN_CONSULTATION")
        .select_related("encounter__patient")
        .first()
    )
    waiting_qs = (
        QueueEntry.objects.filter(doctor=request.user, status="WAITING")
        .select_related("encounter__patient")
        .order_by("-priority", "joined_at")
    )
    waiting = paginate(request, waiting_qs)
    waiting.object_list = [
        {
            "entry": e,
            "name": _name(e.encounter.patient),
            "wait": int((now - e.joined_at).total_seconds() // 60),
            "ready": billing.prepay_cleared(e.encounter),
        }
        for e in waiting.object_list
    ]
    return render(
        request,
        "doctors_portal/dashboard.html",
        {
            "on_shift": on_shift,
            "current": current,
            "current_name": _name(current.encounter.patient) if current else "",
            "held": [
                {"entry": e, "name": _name(e.encounter.patient), "ready": e.results_ready_at is not None}
                for e in QueueEntry.objects.filter(doctor=request.user, status="ON_HOLD")
                .select_related("encounter__patient").order_by("held_at")
            ],
            "waiting": waiting,
            "keep": keep_query(request),
            "priorities": rules.queue_priorities(),
            "can_call": on_shift and current is None,
        },
    )


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def pause(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    try:
        triage.pause_for_results(request.user, entry)
    except ValidationError as exc:
        _show(request, exc)
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    messages.success(request, "Consultation paused. It is kept for you and you will be told when results are back.")
    return redirect("doctors_portal:dashboard")


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def resume(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    try:
        triage.resume(request.user, entry)
    except ValidationError as exc:
        _show(request, exc)
        return redirect("doctors_portal:dashboard")
    return redirect("doctors_portal:consultation", pk=encounter.pk)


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


def _mode(encounter, entry):
    if encounter.status != "OPEN":
        return "CLOSED"
    if entry is None:
        return "NO_QUEUE"
    if entry.status == "WAITING":
        return "WAITING"
    if entry.status == "IN_CONSULTATION":
        return "ACTIVE"
    if entry.status == "ON_HOLD":
        return "PAUSED"
    return "READ_ONLY"


def _patient_header(patient):
    """The legacy header fields, read from the current profile and contact rows."""
    profile = patient_services.current_profile(patient)
    contact = patient_services.current_contacts(patient).first()
    sex = profile.sex if profile else ""
    return SimpleNamespace(
        id=patient.pk,
        hospital_number=patient.hospital_number,
        first_name=profile.first_name if profile else "",
        last_name=profile.last_name if profile else "",
        sex=sex,
        get_sex_display={"M": "Male", "F": "Female"}.get(sex, sex),
        date_of_birth=profile.date_of_birth if profile else None,
        phone=contact.value if contact else "",
    )


@capability_required(Cap.CLINICAL_CONSULT)
def consultation(request, pk):
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    mode = _mode(encounter, entry)
    can_act = mode == "ACTIVE"
    pending_results = triage.open_results_on(encounter)
    notes = paginate(
        request,
        d.search_notes(
            encounter.clinical_notes.select_related("author").prefetch_related(
                "addenda__author"
            ),
            request.GET.get("q", ""),
        ).order_by("-created_at"),
        "notes_page",
    )
    allergies = [
        a
        for a in encounter.patient.allergies.order_by("-recorded_at")
        if patient_services.allergy_status(a) == "ACTIVE"
    ]
    previous = (
        Encounter.objects.filter(patient=encounter.patient)
        .exclude(pk=encounter.pk)
        .order_by("-opened_at")[:10]
    )
    vitals = list(
        encounter.vitals.select_related("recorded_by").order_by("-recorded_at")[:10]
    )
    admission = (
        Admission.objects.filter(patient=encounter.patient, status__in=Admission.ACTIVE)
        .select_related("bed__ward")
        .first()
    )
    scans = list(
        encounter.imaging_orders.select_related("procedure", "charge").order_by(
            "ordered_at"
        )
    )
    lab_orders = list(
        encounter.lab_orders.select_related("test").order_by("ordered_at")
    )
    for lo in lab_orders:
        lo.result = lab.current_result(lo) if lo.status == "RELEASED" else None
    for order in scans:
        order.study_list = list(order.studies.order_by("recorded_at"))
        order.latest_study = order.study_list[-1] if order.study_list else None
        order.can_cancel = (
            can_act
            and order.status in ("ORDERED", "ARRIVED")
            and not (order.charge and order.charge.status == "APPROVED")
        )
    procedures = list(
        ImagingProcedure.objects.filter(active=True, price__isnull=False).order_by(
            "name"
        )
    )
    for p in procedures:
        p.label = f"{p.name} ({p.get_modality_display()})"
    provisional = (
        Charge.objects.filter(encounter=encounter, status="PROVISIONAL").aggregate(
            t=Sum("amount")
        )["t"]
        or 0
    )
    return render(
        request,
        "doctors_portal/consultation.html",
        {
            "encounter": encounter,
            "pending_results": pending_results,
            "can_pause": can_act and pending_results > 0,
            "entry": entry,
            "patient": _patient_header(encounter.patient),
            "name": _name(encounter.patient),
            "mode": mode,
            "can_act": can_act,
            "in_progress": mode == "ACTIVE",
            "type_label": rules.encounter_types()[encounter.encounter_type]["label"],
            "active_admission": admission,
            "allergies": allergies,
            "previous_encounters": previous,
            "contrast_allergies": [
                a
                for a in allergies
                if any(k in a.substance.lower() for k in ("contrast", "iodin"))
            ],
            "latest_vitals": vitals[0] if vitals else None,
            "vitals": vitals,
            "latest": vitals[0] if vitals else None,
            "clinical_notes": notes,
            "notes": notes,
            "keep": keep_query(request),
            "search_q": request.GET.get("q", ""),
            "note_templates": d.note_templates(),
            "medication_orders": encounter.prescriptions.select_related(
                "medicine"
            ).order_by("prescribed_at"),
            "prescriptions": encounter.prescriptions.select_related(
                "medicine"
            ).order_by("prescribed_at"),
            "prefill": request.session.pop("prefill_external", None),
            "medicines": Medicine.objects.filter(
                active=True, price__isnull=False
            ).order_by("generic_name"),
            "scan_orders": scans,
            "imaging_rows": [
                {"order": o, "report": radiology.current_report(o)} for o in scans
            ],
            "procedures": procedures,
            "lab_orders": lab_orders,
            "abnormal_lab": [
                lo for lo in lab_orders if lo.result and lo.result.flag != "NORMAL"
            ],
            "lab_tests": TestCatalogue.objects.filter(
                active=True, price__isnull=False
            ).order_by("name"),
            "tests": TestCatalogue.objects.filter(
                active=True, price__isnull=False
            ).order_by("name"),
            "panels": LabPanel.objects.filter(
                active=True, price__isnull=False
            ).order_by("name"),
            "show_lab_report": _any_cap(request.user, Cap.FULL_RECORD),
            "show_finance": _any_cap(
                request.user, Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND
            ),
            "tally": {
                "provisional": provisional,
                "paid": billing.paid(encounter),
                "outstanding": billing.balance(encounter),
            },
            "balance": billing.balance(encounter),
            "cleared": billing.prepay_cleared(encounter),
            "surgery_rows": [
                {"case": c, "record": getattr(c, "record", None)}
                for c in SurgicalCase.objects.filter(encounter=encounter)
                .select_related("procedure", "theatre")
                .order_by("-booked_at")
            ],
            "surgery_procedures": SurgicalProcedure.objects.filter(
                active=True, price__isnull=False
            ).order_by("name"),
            "theatres": Theatre.objects.filter(active=True).order_by("name"),
            "can_book_surgery": has_capability(request.user, Cap.SURGERY_BOOK),
            "wards": Ward.objects.filter(active=True)
            .prefetch_related("beds")
            .order_by("name"),
            "vacant_beds": Bed.objects.filter(
                status="VACANT", ward__active=True
            ).select_related("ward"),
            "admission_types": Admission.TYPE,
            "referral_doctors": [
                u for u in triage.doctors_on_duty() if u.pk != request.user.pk
            ],
            "referrals": encounter.referrals.select_related("from_doctor", "to_doctor")[
                :10
            ],
            "can_admit": has_capability(request.user, Cap.CLINICAL_ADMIT),
        },
    )


def _any_cap(user, *caps):
    return any(has_capability(user, cap) for cap in caps)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def order_lab(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    p = request.POST
    indication = (p.get("indication") or "").strip()
    if p.get("panel"):
        panel = LabPanel.objects.filter(pk=p.get("panel")).first()
        if panel is None:
            messages.error(request, "Choose a panel from the list.")
            return redirect("doctors_portal:consultation", pk=encounter.pk)
        try:
            d.order_panel(request.user, entry, panel, indication=indication)
            messages.success(request, f"{panel.name} ordered as one bill.")
        except ValidationError as exc:
            _show(request, exc)
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    test_ids = [t for t in p.getlist("test_ids") if t] or (
        [p.get("test")] if p.get("test") else []
    )
    if not test_ids:
        messages.error(request, "Choose at least one test.")
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    if "test_ids" in p and not indication:
        messages.error(request, "Give a clinical indication for the tests.")
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    for test_id in test_ids:
        test = _lookup(TestCatalogue, test_id)
        if test is None:
            messages.error(request, "Choose a test from the list.")
            continue
        try:
            d.order_lab(request.user, entry, test, indication=indication)
            messages.success(
                request, f"{test.name} ordered. It is added to the bill as provisional."
            )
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
    p = request.POST
    route = (p.get("route") or "").strip()
    dose = p.get("dose") or p.get("dose_text", "")
    frequency = p.get("frequency", "")
    duration = p.get("duration_days", "")
    if p.get("source") == "EXTERNAL":
        data = {
            "external_name": p.get("external_name", ""),
            "external_strength": p.get("external_strength", ""),
            "external_form": p.get("external_form", ""),
            "external_reason": p.get("external_reason", ""),
            "dose": dose,
            "frequency": frequency,
            "duration_days": duration,
            "instructions": f"Route: {route}" if route else "",
            "allergy_check_acknowledged": p.get("allergy_check_acknowledged") == "1",
        }
        try:
            d.prescribe_external(request.user, entry, data)
            messages.success(
                request,
                f"External prescription recorded for {data['external_name'].strip()}. "
                "Not supplied or billed by the hospital.",
            )
        except ValidationError as exc:
            _show(request, exc)
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    medicine = _lookup(Medicine, p.get("medication_id") or p.get("medicine"))
    if medicine is None:
        messages.error(request, "Choose a medicine from the list.")
    else:
        data = {
            "dose": dose,
            "frequency": frequency,
            "duration_days": duration,
            "quantity": p.get("quantity", ""),
            "instructions": f"Route: {route}" if route else p.get("instructions", ""),
            "allergy_override_reason": p.get("allergy_override_reason", ""),
            "interaction_override_reason": p.get("interaction_override_reason", ""),
        }
        try:
            d.prescribe(request.user, entry, medicine, data)
            messages.success(
                request, f"{medicine} prescribed. Pharmacy will dispense it."
            )
        except StockShortError as exc:
            # v1: the hospital cannot supply it, so the prescriber's entries are kept and the external form is pre-filled.
            request.session["prefill_external"] = {
                "external_name": medicine.brand_name or medicine.generic_name,
                "external_strength": medicine.strength,
                "external_form": medicine.form,
                "external_reason": (
                    f"Hospital stock not available at prescribing: {exc} "
                    "Prescribed as external to avoid a delay."
                ),
                "route": route,
                "frequency": frequency,
                "dose_text": dose,
                "duration_days": duration,
            }
            messages.error(
                request,
                f"{exc} The hospital cannot supply this prescription. The external "
                "prescription is filled in below. Review it, confirm the allergy check, "
                "and issue it.",
            )
        except ValidationError as exc:
            _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def order_imaging(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    p = request.POST
    procedure = _lookup(ImagingProcedure, p.get("procedure") or p.get("imaging_type"))
    if procedure is None:
        messages.error(request, "Choose an imaging procedure from the list.")
    else:
        data = {
            "priority": p.get("priority") or "ROUTINE",
            "body_side": p.get("body_side") or p.get("body_part", ""),
            "indication": p.get("indication") or p.get("clinical_indication", ""),
        }
        try:
            d.order_imaging(request.user, entry, procedure, data)
            messages.success(
                request,
                f"{procedure.name} ordered. It is added to the bill as provisional.",
            )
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
        d.add_note(
            request.user,
            entry,
            complaint=p.get("presenting_complaint"),
            examination=p.get("examination") or p.get("examination_notes"),
            diagnosis=p.get("diagnosis"),
            plan=p.get("plan") or p.get("treatment_plan"),
        )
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

    to_user = (
        get_user_model().objects.filter(pk=request.POST.get("to_doctor", "")).first()
    )
    if to_user is None:
        messages.error(request, "Choose a doctor to refer to.")
        return redirect("doctors_portal:consultation", pk=pk)
    try:
        d.refer(request.user, entry, to_user, request.POST.get("reason", ""))
        messages.success(
            request, "Patient referred. The visit now waits for that doctor."
        )
        return redirect("doctors_portal:dashboard")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("doctors_portal:consultation", pk=pk)


@capability_required(Cap.CLINICAL_CONSULT)
def handover(request):
    return render(
        request, "doctors_portal/handover.html", {"rows": d.handover_rows(request.user)}
    )


@capability_required(Cap.CLINICAL_CONSULT)
def note_pdf(request, pk):
    """A single clinical note as PDF, for the treating team. Same access as the consultation room."""
    import io
    from django.http import HttpResponse
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from core.audit import log_action

    note = get_object_or_404(
        ClinicalNote.objects.select_related("encounter__patient", "author"), pk=pk
    )
    d.assigned_entry(request.user, note.encounter)
    patient = note.encounter.patient
    styles = getSampleStyleSheet()
    from xml.sax.saxutils import escape as esc

    story = [
        Paragraph("Clinical note", styles["Title"]),
        Paragraph(
            f"Patient {esc(patient.hospital_number)} · visit {esc(note.encounter.opened_at.strftime('%d %b %Y %H:%M'))}",
            styles["Normal"],
        ),
        Paragraph(
            f"Written by {esc(note.author.get_full_name() or note.author.email)} on {esc(note.created_at.strftime('%d %b %Y %H:%M'))}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]
    for label, value in [
        ("Presenting complaint", note.presenting_complaint),
        ("Examination", note.examination),
        ("Diagnosis", note.diagnosis),
        ("Treatment plan", note.plan),
    ]:
        if value:
            story += [
                Paragraph(f"<b>{label}:</b> {esc(value)}", styles["Normal"]),
                Spacer(1, 6),
            ]
    for add in note.addenda.select_related("author"):
        story.append(
            Paragraph(
                f"<i>Addendum {esc(add.created_at.strftime('%d %b %Y %H:%M'))} by {esc(add.author.email)}:</i> {esc(add.text)}",
                styles["Normal"],
            )
        )
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title="Clinical note").build(story)
    log_action(
        request.user,
        "clinical.note_exported",
        patient,
        {
            "description": f"Clinical note exported as PDF for {patient.hospital_number}."
        },
    )
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="note-{patient.hospital_number}.pdf"'
    )
    return response


@capability_required(Cap.CLINICAL_CONSULT)
def formulary_search(request, pk):
    """Live formulary search for the prescribe form. Returns HTML rows; picking one fills the hidden medication field."""
    encounter = get_object_or_404(Encounter, pk=pk)
    d.assigned_entry(request.user, encounter)
    q = (request.GET.get("q") or "").strip()
    if len(q) < 2:
        return HttpResponse(
            '<p class="p-3 text-xs text-slate-400 italic text-center">Type at least two letters to search.</p>'
        )
    meds = (
        Medicine.objects.filter(active=True, price__isnull=False)
        .filter(Q(generic_name__icontains=q) | Q(brand_name__icontains=q))
        .order_by("generic_name")[:15]
    )
    rows = []
    for m in meds:
        stock = sum(pharmacy.on_hand(b) for b in m.batches.all())
        label = m.brand_name or m.generic_name
        rows.append(
            '<button type="button" class="w-full text-left p-3 hover:bg-indigo-50 text-sm" '
            f'@click="pick({html.escape(json.dumps(str(m.pk)))}, {html.escape(json.dumps(label))}, '
            f'{html.escape(json.dumps(m.strength))}, {stock})">'
            f'<span class="font-bold">{html.escape(label)}</span> '
            f'<span class="text-xs text-slate-500">{html.escape(m.strength)} · {html.escape(m.form)} · stock {stock}</span></button>'
        )
    if not rows:
        return HttpResponse(
            '<p class="p-3 text-xs text-slate-400 italic text-center">No formulary medicine matches.</p>'
        )
    return HttpResponse("".join(rows))


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def cancel_scan(request, pk):
    order = get_object_or_404(ImagingOrder.objects.select_related("encounter"), pk=pk)
    entry = d.assigned_entry(request.user, order.encounter)
    d.require_in_consultation(entry)
    try:
        radiology.cancel_order(request.user, order, request.POST.get("reason", ""))
        messages.success(request, "Scan cancelled.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=order.encounter_id)


@require_POST
@capability_required(Cap.CLINICAL_CONSULT)
def admit(request, pk):
    """Legacy admit form: reason (100 characters at least), bed, planned days. Diagnosis comes from the latest note."""
    encounter = get_object_or_404(Encounter, pk=pk)
    entry = d.assigned_entry(request.user, encounter)
    d.require_in_consultation(entry)
    p = request.POST
    reason = (p.get("reason") or "").strip()
    if len(reason) < ADMISSION_REASON_MIN:
        messages.error(
            request,
            f"The reason for admission must be at least {ADMISSION_REASON_MIN} characters.",
        )
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    note = (
        ClinicalNote.objects.filter(encounter=encounter).order_by("-created_at").first()
    )
    if note is None or not note.diagnosis.strip():
        messages.error(
            request, "Write a clinical note with a diagnosis before admitting."
        )
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    bed = _lookup(Bed, p.get("bed_id"))
    if bed is None:
        messages.error(request, "Choose a vacant bed.")
        return redirect("doctors_portal:consultation", pk=encounter.pk)
    try:
        days = min(max(int(p.get("planned_days") or 1), 1), 365)
    except ValueError:
        days = 1
    data = {
        "admission_type": p.get("admission_type", ""),
        "reason": reason,
        "diagnosis": note.diagnosis,
        "expected_discharge": (timezone.localdate() + timedelta(days=days)).isoformat(),
    }
    try:
        ward_services.admit(request.user, encounter, bed, data)
        messages.success(request, f"Admitted to {bed.ward.name}, bed {bed.label}.")
    except ValidationError as exc:
        _show(request, exc)
    return redirect("doctors_portal:consultation", pk=encounter.pk)
