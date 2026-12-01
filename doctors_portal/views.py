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
    notes = paginate(request, encounter.clinical_notes.select_related("author")
                     .prefetch_related("addenda__author").order_by("-created_at"), "notes_page")
    vitals = list(encounter.vitals.order_by("-recorded_at")[:10])
    return render(request, "doctors_portal/consultation.html", {
        "encounter": encounter, "entry": entry, "name": _name(encounter.patient),
        "type_label": rules.encounter_types()[encounter.encounter_type]["label"],
        "vitals": vitals, "latest": vitals[0] if vitals else None,
        "notes": notes, "keep": keep_query(request),
        "in_progress": entry.status == "IN_CONSULTATION",
        "balance": billing.balance(encounter), "cleared": billing.prepay_cleared(encounter)})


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
