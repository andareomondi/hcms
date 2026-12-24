"""
Nursing rules. Views only call these functions.

Observations: each reading is a new row (history is never overwritten). Values are checked only for
plausibility; no clinical thresholds are built in. Administration: a dose can be recorded as GIVEN only for a
prescription that has been dispensed; every other outcome needs a reason.
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from core.audit import log_action
from patients.services import require
from pharmacy.models import Dispense, Prescription
from rules import Cap

from .models import Administration, Observation
from wards.models import Admission

OBS_LIMITS = {
    "temperature_c": (Decimal("30"), Decimal("45"), "Temperature"),
    "pulse_bpm": (20, 250, "Pulse"),
    "respiratory_rate": (4, 80, "Respiratory rate"),
    "systolic_mmhg": (40, 300, "Systolic pressure"),
    "diastolic_mmhg": (20, 200, "Diastolic pressure"),
    "spo2_percent": (50, 100, "SpO2"),
    "pain_score": (0, 10, "Pain score"),
}


def overdue(admission, now=None):
    """True when the ward has set an observation interval and the last reading is older than it."""
    interval = admission.bed.ward.observation_interval_hours
    if not interval:
        return None
    last = admission.observations.first()
    now = now or timezone.now()
    if last is None:
        return True
    return (now - last.recorded_at).total_seconds() > interval * 3600


@transaction.atomic
def record_observation(actor, admission, data):
    require(actor, Cap.NURSE_ADMINISTER)
    if admission.status not in Admission.ACTIVE:
        raise ValidationError("This patient is no longer admitted.")
    errors, values = {}, {}
    for field, (low, high, label) in OBS_LIMITS.items():
        raw = str(data.get(field) or "").strip()
        if raw == "":
            continue
        try:
            number = Decimal(raw) if field == "temperature_c" else int(raw)
        except (InvalidOperation, ValueError):
            errors[field] = f"{label}: enter a number."
            continue
        if field != "temperature_c" and number != int(number):
            errors[field] = f"{label}: whole numbers only."
            continue
        if not low <= number <= high:
            errors[field] = f"{label} must be between {low} and {high}."
            continue
        values[field] = number
    if (("systolic_mmhg" in values) != ("diastolic_mmhg" in values)) and "systolic_mmhg" not in errors:
        errors["diastolic_mmhg"] = "Enter both blood pressure values, or neither."
    if not values and not errors:
        errors["temperature_c"] = "Enter at least one observation."
    if errors:
        raise ValidationError(errors)
    obs = Observation.objects.create(admission=admission, recorded_by=actor,
                                     notes=(data.get("notes") or "").strip()[:2000], **values)
    log_action(actor, "nursing.observation_recorded", admission.patient,
               {"description": "Observations recorded."})
    return obs


@transaction.atomic
def record_administration(actor, admission, prescription, outcome, dose_given="", reason=""):
    require(actor, Cap.NURSE_ADMINISTER)
    if admission.status not in Admission.ACTIVE:
        raise ValidationError("This patient is no longer admitted.")
    prescription = Prescription.objects.select_for_update().get(pk=prescription.pk)
    if prescription.encounter_id != admission.encounter_id:
        raise ValidationError("This prescription belongs to a different visit.")
    if prescription.status == "CANCELLED":
        raise ValidationError("This prescription was cancelled.")
    if prescription.source != "FORMULARY":
        raise ValidationError("External prescriptions are not supplied or administered by the hospital.")
    if outcome not in dict(Administration.OUTCOME):
        raise ValidationError({"outcome": "Choose the outcome."})
    dose_given = (dose_given or "").strip()[:80]
    reason = (reason or "").strip()[:2000]
    if outcome == "GIVEN":
        if not prescription.dispenses.exists():
            raise ValidationError("This medicine has not been dispensed yet, so it cannot be recorded as given.")
        if not dose_given:
            raise ValidationError({"dose_given": "Record the dose given."})
    elif not reason:
        raise ValidationError({"reason": "Say why the dose was not given."})
    record = Administration.objects.create(admission=admission, prescription=prescription, outcome=outcome,
                                           dose_given=dose_given, reason=reason, recorded_by=actor)
    log_action(actor, "nursing.administration_recorded", admission.patient,
               {"description": f"{prescription.medicine}: {record.get_outcome_display()}."})
    return record


def prescriptions_waiting_to_give():
    """
    Formulary prescriptions that have been dispensed but for which no nursing administration is recorded as
    GIVEN. Read-only: it reports the gap and changes nothing. Routes are not classified here.
    """
    dispensed = Dispense.objects.filter(prescription=OuterRef("pk"))
    given = Administration.objects.filter(prescription=OuterRef("pk"), outcome="GIVEN")
    return (Prescription.objects.filter(source="FORMULARY")
            .filter(Exists(dispensed)).exclude(Exists(given))
            .exclude(status="CANCELLED")
            .select_related("encounter__patient", "medicine")
            .order_by("prescribed_at"))
