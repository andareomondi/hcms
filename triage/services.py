"""
Every triage and queue rule. Views only call these functions.

Queue order: the highest priority first, then the earliest arrival. The triage nurse assigns each patient to a
doctor on duty (clocked in as a doctor). A doctor calls only their own patients, the first one whose payment
allows it.
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

import rules
from billing import services as billing
from core.audit import log_action
from patients import services as patient_services
from patients.services import require
from rules import Cap, NotifKind, Role
from access.audit_actions import AuditAction
from clocking.models import ShiftSession

from .models import Encounter, QueueEntry, TriageVitals


class FlowError(ValidationError):
    """A queue or visit rule the user must see. Shown as it is."""


def open_encounter(actor, patient, *, encounter_type, chief_complaint):
    """Reception opens a visit and the consultation charge is created as provisional."""
    require(actor, Cap.ENCOUNTER_OPEN)
    if encounter_type not in rules.encounter_types():
        raise FlowError("Choose a visit type.")
    if encounter_type == "WARD_STAY":
        raise FlowError("A ward stay opens only when a doctor admits the patient.")
    if patient_services.current_status(patient) != "ACTIVE":
        raise FlowError("This patient's record is not active. A visit cannot be opened.")
    complaint = (chief_complaint or "").strip()
    if not complaint:
        raise FlowError("Write the reason for the visit.")
    with transaction.atomic():
        encounter = Encounter.objects.create(patient=patient, encounter_type=encounter_type,
                                             chief_complaint=complaint[:2000], opened_by=actor)
        billing.create_consultation_charge(actor, encounter)
        log_action(actor, "visit.opened", patient,
                   {"description": f"Visit opened for {patient.hospital_number}: "
                                   f"{rules.encounter_types()[encounter_type]['label']}."})
    return encounter


def clean_vitals(data, priority):
    """
    Checks every triage field. Returns (clean_values, errors). errors maps field name to a message, so the
    form can show each problem beside the field it belongs to.
    """
    clean, errors = {}, {}
    for field, (label, low, high, required, places) in rules.triage_vitals().items():
        raw = (data.get(field) or "").strip()
        if not raw:
            clean[field] = None
            if required:
                errors[field] = f"{label} is required."
            continue
        try:
            number = Decimal(raw) if places else Decimal(raw)
            if not places and number != number.to_integral_value():
                raise InvalidOperation
        except InvalidOperation:
            errors[field] = f"{label} must be a number" + ("" if places else " without decimals") + "."
            continue
        if number < Decimal(str(low)) or number > Decimal(str(high)):
            errors[field] = f"{label} must be between {low} and {high}."
            continue
        clean[field] = number.quantize(Decimal("0.1")) if places == 1 else number
    systolic, diastolic = clean.get("systolic_mmhg"), clean.get("diastolic_mmhg")
    if systolic is not None and diastolic is not None and diastolic >= systolic:
        errors["diastolic_mmhg"] = "Diastolic pressure must be lower than systolic."
    if str(priority) not in {str(k) for k in rules.queue_priorities()} and priority not in rules.queue_priorities():
        errors["priority"] = "Choose a priority."
    clean["notes"] = (data.get("notes") or "").strip()[:2000]
    return clean, errors


def doctors_on_duty():
    """Doctors clocked in right now. The triage nurse assigns a patient to one of them."""
    seen, users = set(), []
    sessions = (ShiftSession.objects.filter(status="OPEN", role=Role.DOCTOR)
                .select_related("staff__user").order_by("started_at"))
    for session in sessions:
        if session.staff.user_id not in seen:
            seen.add(session.staff.user_id)
            users.append(session.staff.user)
    return users


def on_duty_as_doctor(user):
    return ShiftSession.objects.filter(staff__user=user, status="OPEN", role=Role.DOCTOR).exists()


@transaction.atomic
def record_triage(actor, encounter, data):
    """Nurse records vitals and priority, and the visit joins the queue. Nothing is taken on trust:
    every field is checked first, and a minor needs consent on record."""
    require(actor, Cap.TRIAGE_RECORD)
    if encounter.status != "OPEN":
        raise FlowError("This visit is closed.")
    if hasattr(encounter, "queue_entry"):
        raise FlowError("This patient has already been triaged.")
    priority_raw = data.get("priority")
    try:
        priority = int(priority_raw)
    except (TypeError, ValueError):
        priority = None
    clean, errors = clean_vitals(data, priority)
    if priority not in rules.queue_priorities():
        errors["priority"] = "Choose a priority."
    doctor = {str(u.pk): u for u in doctors_on_duty()}.get((data.get("doctor") or "").strip())
    if doctor is None:
        errors["doctor"] = "Choose a doctor who is on duty."
    if errors:
        raise ValidationError(errors)
    patient_services.require_triage_consent(encounter.patient)
    TriageVitals.objects.create(
        encounter=encounter, recorded_by=actor,
        **{k: v for k, v in clean.items() if k != "notes"}, notes=clean["notes"])
    entry = QueueEntry.objects.create(encounter=encounter, priority=priority, doctor=doctor)
    from notifications.services import notify
    notify([doctor], kind=NotifKind.PATIENT_ASSIGNED,
           message=f"Patient {encounter.patient.hospital_number} has been assigned to you "
                   f"as {rules.queue_priorities()[priority]}.",
           link=reverse("doctors_portal:consultation", args=[encounter.pk]))
    log_action(actor, "triage.recorded", encounter.patient,
               {"description": f"Triaged {encounter.patient.hospital_number} as "
                               f"{rules.queue_priorities()[priority]}."})
    return entry


@transaction.atomic
def call_next(actor, doctor_user):
    """
    The doctor takes the next patient in queue order. A patient whose payment is not cleared is skipped
    (they stay in the queue), so the doctor is never handed someone who cannot be seen yet.
    """
    require(actor, Cap.TRIAGE_CALL)
    if not on_duty_as_doctor(actor):
        raise FlowError("Clock in as a doctor before calling patients.")
    if QueueEntry.objects.filter(doctor=actor, status="IN_CONSULTATION").exists():
        raise FlowError("Complete the current consultation before calling the next patient.")
    waiting = (QueueEntry.objects.select_for_update(of=("self",))
               .filter(status="WAITING", doctor=actor)
               .select_related("encounter__patient").order_by("-priority", "joined_at"))
    for entry in waiting:
        if billing.prepay_cleared(entry.encounter):
            entry.status = "IN_CONSULTATION"
            entry.doctor = actor
            entry.called_at = timezone.now()
            entry.save(update_fields=["status", "doctor", "called_at"])
            log_action(actor, "queue.called", entry.encounter.patient,
                       {"description": f"Called {entry.encounter.patient.hospital_number}."})
            return entry
    if waiting.exists():
        raise FlowError("Your waiting patients are still awaiting payment at the billing desk.")
    raise FlowError("No patients are waiting for you.")


@transaction.atomic
def complete(actor, entry):
    require(actor, Cap.TRIAGE_CALL)
    if entry.doctor_id != actor.pk:
        raise PermissionDenied
    if entry.status != "IN_CONSULTATION":
        raise FlowError("This consultation is not in progress.")
    entry.status = "COMPLETED"
    entry.completed_at = timezone.now()
    entry.save(update_fields=["status", "completed_at"])
    encounter = entry.encounter
    encounter.status = "CLOSED"
    encounter.closed_at = timezone.now()
    encounter.save(update_fields=["status", "closed_at"])
    log_action(actor, "queue.completed", encounter.patient,
               {"description": f"Consultation completed for {encounter.patient.hospital_number}."})
    return entry


def open_patients_for(user):
    """Queue entries still assigned to this doctor: waiting, in consultation, or paused for results."""
    return QueueEntry.objects.filter(doctor=user, status__in=["WAITING", "IN_CONSULTATION", "ON_HOLD"])


def open_results_on(encounter):
    """Lab and imaging orders on this visit that have no released result yet."""
    from lab import services as lab_services
    from radiology import services as radiology_services
    return (lab_services.outstanding(encounter).count()
            + radiology_services.outstanding(encounter).count())


@transaction.atomic
def pause_for_results(actor, entry):
    """
    The doctor sets the consultation aside while a lab test or scan is pending, so they can take the next
    patient. The patient keeps their place and the doctor keeps them assigned.
    """
    require(actor, Cap.TRIAGE_CALL)
    if entry.doctor_id != actor.pk:
        raise PermissionDenied
    if entry.status != "IN_CONSULTATION":
        raise FlowError("Only the consultation in progress can be paused.")
    if not open_results_on(entry.encounter):
        raise FlowError("Pause only while a lab test or scan is pending. Otherwise keep going or complete the visit.")
    entry.status = "ON_HOLD"
    entry.held_at = timezone.now()
    entry.results_ready_at = None
    entry.save(update_fields=["status", "held_at", "results_ready_at"])
    log_action(actor, AuditAction.QUEUE_PAUSED, entry.encounter.patient,
               {"description": f"Consultation for {entry.encounter.patient.hospital_number} paused for results."})
    return entry


@transaction.atomic
def results_returned(actor, encounter):
    """
    Called after a lab result or scan report is released. When the last pending item on a paused visit is
    back, the doctor is told to resume. Nothing is resumed automatically.
    """
    from notifications.services import notify
    entry = QueueEntry.objects.select_for_update().filter(encounter=encounter, status="ON_HOLD").first()
    if entry is None or open_results_on(encounter):
        return None
    entry.results_ready_at = timezone.now()
    entry.save(update_fields=["results_ready_at"])
    notify([entry.doctor], kind=NotifKind.RESULTS_READY,
           message=f"Results are back for {encounter.patient.hospital_number}. Resume the consultation.",
           link=reverse("doctors_portal:consultation", args=[encounter.pk]))
    log_action(actor, AuditAction.QUEUE_RESULTS_READY, encounter.patient,
               {"description": f"All results back for {encounter.patient.hospital_number}; doctor notified."})
    return entry


@transaction.atomic
def resume(actor, entry):
    require(actor, Cap.TRIAGE_CALL)
    if entry.doctor_id != actor.pk:
        raise PermissionDenied
    entry = QueueEntry.objects.select_for_update().get(pk=entry.pk)
    if entry.status != "ON_HOLD":
        raise FlowError("This consultation is not paused.")
    if open_results_on(entry.encounter):
        raise FlowError("Results are still pending for this patient.")
    if QueueEntry.objects.filter(doctor=actor, status="IN_CONSULTATION").exists():
        raise FlowError("Complete the current consultation before resuming this one.")
    entry.status = "IN_CONSULTATION"
    entry.save(update_fields=["status"])
    log_action(actor, AuditAction.QUEUE_RESUMED, entry.encounter.patient,
               {"description": f"Consultation for {entry.encounter.patient.hospital_number} resumed."})
    return entry


def queue_state(entry):
    """What the queue shows for a waiting patient: ready to call, or waiting for payment."""
    return "READY" if billing.prepay_cleared(entry.encounter) else "AWAITING_PAYMENT"


PRIORITY_ALERT_MIN_LEVEL = 2  # emergency, maternity and resuscitation (see rules.encounter_types)
LONG_WAIT_MINUTES = 30


def long_wait_alerts(now=None):
    """Tells the doctors on duty once when a priority patient has waited over 30 minutes. Returns how many were sent."""
    from datetime import timedelta
    from notifications.services import notify
    from rules import NotifKind
    now = now or timezone.now()
    cutoff = now - timedelta(minutes=LONG_WAIT_MINUTES)
    waiting = QueueEntry.objects.filter(status="WAITING", priority__gte=PRIORITY_ALERT_MIN_LEVEL,
                                        joined_at__lte=cutoff, wait_alerted_at__isnull=True)
    sent = 0
    recipients = doctors_on_duty()
    for entry in waiting:
        if recipients:
            notify(recipients, kind=NotifKind.LONG_WAIT,
                   message=f"A priority patient has waited over {LONG_WAIT_MINUTES} minutes in the queue.")
        entry.wait_alerted_at = now
        entry.save(update_fields=["wait_alerted_at"])
        sent += 1
    return sent



CANCEL_BLOCKERS = [
    ("lab_orders", "lab orders"), ("imaging_orders", "imaging orders"), ("prescriptions", "prescriptions"),
    ("admissions", "a ward stay"), ("labour_stays", "a labour stay"),
]


@transaction.atomic
def cancel_visit(actor, encounter, *, reason, method="", reference=""):
    """
    Cancels a visit that has not started its consultation. Needs triage.cancel and a reason. Charges are
    voided or reversed by billing. Money paid back goes into a refund request for approval. A visit with
    clinical orders, a ward stay, or a consultation in progress is refused and must be handled first.
    """
    require(actor, Cap.TRIAGE_CANCEL)
    reason = (reason or "").strip()
    if not reason:
        raise FlowError("Say why the visit is being cancelled.")
    encounter = Encounter.objects.select_for_update().select_related("patient").get(pk=encounter.pk)
    if encounter.status != "OPEN":
        raise FlowError("This visit is already closed or cancelled.")
    entry = QueueEntry.objects.select_for_update().filter(encounter=encounter).first()
    if entry and entry.status not in ("WAITING", "ON_HOLD"):
        raise FlowError("This patient is in consultation. Complete the consultation before cancelling.")
    for relation, label in CANCEL_BLOCKERS:
        if getattr(encounter, relation).exists():
            raise FlowError(f"This visit already has {label}, so it cannot be cancelled here.")
    refund = billing.unwind_cancelled_visit(actor, encounter, reason=reason, method=method,
                                            reference=reference)
    now = timezone.now()
    encounter.status = "CANCELLED"
    encounter.closed_at = now
    encounter.cancelled_at = now
    encounter.cancelled_by = actor
    encounter.cancel_reason = reason
    encounter.save(update_fields=["status", "closed_at", "cancelled_at", "cancelled_by", "cancel_reason"])
    if entry:
        entry.status = "CANCELLED"
        entry.save(update_fields=["status"])
    log_action(actor, AuditAction.VISIT_CANCELLED, encounter.patient,
               {"description": f"Visit cancelled: {reason}"
                               + (f" Refund of KES {refund.amount} awaiting approval." if refund else "")})
    return encounter
