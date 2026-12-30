from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

import rules
from billing import services as billing
from core.pagination import keep_query
from patients import services as patient_services
from patients.models import Patient
from rules import Cap
from staff.decorators import capability_required
from staff.permissions import has_capability

from . import services as s
from .models import Encounter, QueueEntry
from .services import doctors_on_duty

TONES = {3: "red", 2: "amber", 1: "blue"}
# Display threshold only: waits at or above this are flagged at the top of the board. It does not change
# the queue order or any gate. Confirm the value with the nursing lead before go-live.
LONG_WAIT_MINUTES = 30


def _messages_from(exc):
    """Returns (field errors, messages that belong to no field)."""
    if hasattr(exc, "error_dict"):
        return exc.message_dict, []
    return {}, exc.messages


def _name(patient):
    profile = patient_services.current_profile(patient)
    return f"{profile.first_name} {profile.last_name}" if profile else ""


def _minutes_since(moment):
    return max(0, int((timezone.now() - moment).total_seconds() // 60))


def _vital_fields(values, errors):
    return [{"name": name, "label": label, "low": low, "high": high, "required": required,
             "step": "0.1" if places else "1", "value": values.get(name, ""),
             "error": " ".join(errors.get(name, []))}
            for name, (label, low, high, required, places) in rules.triage_vitals().items()]


@capability_required(Cap.ENCOUNTER_OPEN)
def open_visit(request, patient_pk):
    patient = get_object_or_404(Patient, pk=patient_pk)
    open_now = patient.encounters.filter(status="OPEN").first()
    types = [{"code": code, "label": info["label"], "prepay": info["prepay"]}
             for code, info in rules.encounter_types().items()]
    values, errors = {}, {}
    if request.method == "POST" and open_now is None:
        values = request.POST
        try:
            s.open_encounter(request.user, patient, encounter_type=values.get("encounter_type", ""),
                             chief_complaint=values.get("chief_complaint", ""))
            messages.success(request, f"Visit opened for {patient.hospital_number}.")
            return redirect("triage:queue")
        except ValidationError as exc:
            errors, loose = _messages_from(exc)
            for message in loose:
                messages.error(request, message)
    return render(request, "triage/open_visit.html", {
        "patient": patient, "name": _name(patient), "types": types, "values": values, "errors": errors,
        "open_encounter": open_now})


@capability_required(Cap.PATIENT_VIEW)
def queue(request):
    """The live board. Polled every 10 seconds, so only the board fragment is sent to htmx."""
    labels = rules.queue_priorities()
    types = rules.encounter_types()
    awaiting_qs = (Encounter.objects.filter(status="OPEN", queue_entry__isnull=True)
                   .select_related("patient").order_by("opened_at"))
    awaiting = [{"enc": enc, "name": _name(enc.patient), "label": types[enc.encounter_type]["label"],
                 "gated": billing.requires_prepay(enc.encounter_type),
                 "cleared": billing.prepay_cleared(enc)}
                for enc in awaiting_qs]

    columns = {code: [] for code in labels}
    counts = {code: 0 for code in labels}
    awaiting_payment = 0
    waiting = (QueueEntry.objects.filter(status="WAITING").select_related("encounter__patient")
               .order_by("-priority", "joined_at"))
    for entry in waiting:
        state = s.queue_state(entry)
        if state == "AWAITING_PAYMENT":
            awaiting_payment += 1
        counts[entry.priority] = counts.get(entry.priority, 0) + 1
        wait = _minutes_since(entry.joined_at)
        columns.setdefault(entry.priority, []).append({
            "entry": entry, "name": _name(entry.encounter.patient),
            "wait": wait, "state": state, "long": wait >= LONG_WAIT_MINUTES})
    long_wait_total = sum(1 for rows in columns.values() for row in rows if row["long"])
    board_columns = [{"code": code, "label": labels[code], "tone": TONES.get(code, "blue"),
                      "rows": columns.get(code, []), "count": counts.get(code, 0)}
                     for code in sorted(labels, reverse=True)]

    consulting = (QueueEntry.objects.filter(status__in=["IN_CONSULTATION", "ON_HOLD"])
                  .select_related("encounter__patient", "doctor")
                  .order_by("called_at"))
    context = {
        "awaiting": awaiting, "awaiting_total": awaiting_qs.count(), "awaiting_payment": awaiting_payment,
        "long_wait_total": long_wait_total, "long_wait_minutes": LONG_WAIT_MINUTES,
        "board_columns": board_columns, "consulting": [{"entry": e, "name": _name(e.encounter.patient),
                                                        "mine": e.doctor_id == request.user.pk}
                                                       for e in consulting],
        "mine": QueueEntry.objects.filter(doctor=request.user, status="IN_CONSULTATION").first(),
        "can_triage": has_capability(request.user, Cap.TRIAGE_RECORD),
        "can_call": has_capability(request.user, Cap.TRIAGE_CALL),
        "can_cancel": has_capability(request.user, Cap.TRIAGE_CANCEL),
    }
    template = "triage/_board.html" if request.headers.get("HX-Request") else "triage/queue.html"
    return render(request, template, context)


@capability_required(Cap.TRIAGE_RECORD)
def triage_form(request, pk):
    encounter = get_object_or_404(Encounter.objects.select_related("patient"), pk=pk)
    values, errors = {}, {}
    if request.method == "POST":
        values = request.POST
        try:
            s.record_triage(request.user, encounter, request.POST)
            messages.success(request, f"{encounter.patient.hospital_number} is triaged and in the queue.")
            return redirect("triage:queue")
        except ValidationError as exc:
            errors, loose = _messages_from(exc)
            for message in loose:
                messages.error(request, message)
    gated = billing.requires_prepay(encounter.encounter_type)
    return render(request, "triage/triage_form.html", {
        "encounter": encounter, "name": _name(encounter.patient),
        "type_label": rules.encounter_types()[encounter.encounter_type]["label"],
        "gated": gated, "cleared": billing.prepay_cleared(encounter),
        "values": values, "errors": errors, "vitals": _vital_fields(values, errors),
        "priorities": rules.queue_priorities().items(), "last_vitals": encounter.vitals.first(),
        "doctors": doctors_on_duty()})


@require_POST
@capability_required(Cap.TRIAGE_CALL)
def call_next(request):
    try:
        entry = s.call_next(request.user, request.user)
        messages.success(request, f"Called {entry.encounter.patient.hospital_number}.")
    except ValidationError as exc:
        for message in exc.messages:
            messages.info(request, message)
    return redirect("triage:queue")


@require_POST
@capability_required(Cap.TRIAGE_CALL)
def complete(request, pk):
    entry = get_object_or_404(QueueEntry, pk=pk)
    try:
        s.complete(request.user, entry)
        messages.success(request, "Consultation completed.")
    except ValidationError as exc:
        for message in exc.messages:
            messages.error(request, message)
    return redirect("triage:queue")


@require_POST
@capability_required(Cap.TRIAGE_CANCEL)
def cancel(request, pk):
    encounter = get_object_or_404(Encounter, pk=pk)
    try:
        s.cancel_visit(request.user, encounter, reason=request.POST.get("reason", ""),
                       method=request.POST.get("method", ""), reference=request.POST.get("reference", ""))
        messages.success(request, "Visit cancelled.")
    except ValidationError as exc:
        for message in exc.messages:
            messages.error(request, message)
    return redirect("triage:queue")
