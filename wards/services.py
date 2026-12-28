"""
Every ward, bed and admission rule. Views only call these functions.

A bed is taken and released under a row lock, so two admissions cannot take one bed. A discharged bed goes to
cleaning and only becomes vacant when someone marks it ready. Out-of-service beds carry a reason.
"""
import secrets
from datetime import date, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from billing import services as billing
from billing.services import BillingError
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import Admission, Bed, BedDay, BedStatusLog, BedType, Transfer, Ward


# Encounter type for a ward stay. Opened only by admission, never by reception (see triage.services).
WARD_STAY_TYPE = "WARD_STAY"

# The written reason for admission. Doctors' legacy form and every admission route use this one rule.
ADMISSION_REASON_MIN = 100


class WardError(ValidationError):
    """A ward or bed rule the user must see. Shown as it is."""


def _log(actor, bed, to_status, reason=""):
    BedStatusLog.objects.create(bed=bed, from_status=bed.status, to_status=to_status, reason=reason, actor=actor)
    bed.status = to_status
    bed.save(update_fields=["status", "updated_at"])


@transaction.atomic
def save_ward(actor, data, ward=None):
    require(actor, Cap.WARD_CONFIGURE)
    errors = {}
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    if not code:
        errors["code"] = "Code is required."
    elif Ward.objects.filter(code=code).exclude(pk=getattr(ward, "pk", None)).exists():
        errors["code"] = "Another ward uses this code."
    if not name:
        errors["name"] = "Name is required."
    if errors:
        raise ValidationError(errors)
    ward = ward or Ward()
    new_active = bool(data.get("active", True))
    if ward.pk and ward.active and not new_active and _occupied_count(ward):
        raise WardError("Move or discharge the patients on this ward before deactivating it.")
    ward.code, ward.name, ward.active = code, name, new_active
    interval = (str(data.get("observation_interval_hours") or "").strip())
    if interval and not interval.isdigit() or (interval and not 1 <= int(interval) <= 24):
        raise ValidationError({"observation_interval_hours": "Enter 1 to 24 hours, or leave empty."})
    ward.observation_interval_hours = int(interval) if interval else None
    ward.save()
    log_action(actor, "wards.ward_saved", None, {"description": f"Saved ward {code} {name}."})
    return ward


def _occupied_count(ward):
    return Admission.objects.filter(bed__ward=ward, status__in=Admission.ACTIVE).count()


@transaction.atomic
def set_ward_active(actor, ward, active):
    """Activate or deactivate a ward. A ward with patients in it cannot be deactivated."""
    require(actor, Cap.WARD_CONFIGURE)
    ward = Ward.objects.select_for_update().get(pk=ward.pk)
    active = bool(active)
    if ward.active == active:
        return ward
    if not active and _occupied_count(ward):
        raise WardError("Move or discharge the patients on this ward before deactivating it.")
    ward.active = active
    ward.save(update_fields=["active"])
    log_action(actor, "wards.ward_activation", None,
               {"description": f"{ward.code} {ward.name} is now {'active' if active else 'inactive'}."})
    return ward


@transaction.atomic
def update_bed(actor, bed, data):
    """Rename a bed or change its isolation flag. Its status and type are changed elsewhere."""
    require(actor, Cap.WARD_CONFIGURE)
    bed = Bed.objects.select_for_update().get(pk=bed.pk)
    label = (data.get("label") or "").strip()
    if not label:
        raise ValidationError({"label": "Label is required."})
    if Bed.objects.filter(ward=bed.ward, label=label).exclude(pk=bed.pk).exists():
        raise ValidationError({"label": "Another bed on this ward already has this label."})
    before = (bed.label, bed.isolation)
    bed.label = label[:20]
    bed.isolation = bool(data.get("isolation"))
    bed.save(update_fields=["label", "isolation", "updated_at"])
    if before != (bed.label, bed.isolation):
        log_action(actor, "wards.bed_updated", None,
                   {"description": f"{bed.ward.code} bed {before[0]} is now {bed.label}"
                                   f"{', isolation' if bed.isolation else ''}."})
    return bed


@transaction.atomic
def add_bed(actor, ward, data):
    require(actor, Cap.WARD_CONFIGURE)
    label = (data.get("label") or "").strip()
    if not label:
        raise ValidationError({"label": "Bed label is required."})
    if not ward.active:
        raise WardError("This ward is not active.")
    if Bed.objects.filter(ward=ward, label=label).exists():
        raise ValidationError({"label": "This ward already has a bed with that label."})
    bed = Bed.objects.create(ward=ward, label=label, isolation=bool(data.get("isolation")))
    log_action(actor, "wards.bed_added", None, {"description": f"Added bed {label} to {ward}."})
    return bed


# Bed status moves by hand only along these transitions. OCCUPIED changes only through admission and discharge.
TRANSITIONS = {
    "VACANT": {"ISOLATED", "OUT_OF_SERVICE"},
    "CLEANING": {"VACANT", "ISOLATED", "OUT_OF_SERVICE"},   # VACANT here = cleaning signed off
    "ISOLATED": {"VACANT", "OUT_OF_SERVICE"},
    "OUT_OF_SERVICE": {"VACANT", "CLEANING"},
    "OCCUPIED": set(),
}
REASON_REQUIRED = {"ISOLATED", "OUT_OF_SERVICE"}
CONFIRM_MINUTES = 5


@transaction.atomic
def set_bed_status(actor, bed, to_status, reason=""):
    require(actor, Cap.BED_MANAGE)
    bed = Bed.objects.select_for_update().get(pk=bed.pk)
    reason = (reason or "").strip()
    if to_status == bed.status:
        raise WardError("The bed is already in that state.")
    if to_status not in TRANSITIONS.get(bed.status, set()):
        if bed.status == "OCCUPIED":
            raise WardError("An occupied bed changes only through discharge or transfer.")
        raise WardError(f"A bed that is {bed.get_status_display().lower()} cannot be set to "
                        f"{dict(Bed.STATUS).get(to_status, to_status).lower()} here.")
    if to_status in REASON_REQUIRED and not reason:
        raise ValidationError({"reason": "Say why the bed is being taken out of use."})
    _log(actor, bed, to_status, reason)
    log_action(actor, "wards.bed_status", None,
               {"description": f"{bed} is now {bed.get_status_display()}. {reason}".strip()})
    return bed


@transaction.atomic
def admit(actor, encounter, bed, data):
    require(actor, Cap.CLINICAL_ADMIT)
    if encounter.status != "OPEN":
        raise WardError("This visit is closed. Admit from an open visit.")
    # Only the doctor consulting on this visit admits it, and only during the consultation.
    from triage.models import QueueEntry
    entry = QueueEntry.objects.filter(encounter=encounter).first()
    if entry is None or entry.doctor_id != actor.pk:
        raise PermissionDenied
    if entry.status != "IN_CONSULTATION":
        raise WardError("Admit from a consultation that is in progress.")
    if Admission.objects.filter(patient=encounter.patient, status__in=Admission.ACTIVE).exists():
        raise WardError("This patient is already admitted.")
    bed = Bed.objects.select_for_update(of=("self",)).select_related("ward", "bed_type").get(pk=bed.pk)
    if not bed.ward.active:
        raise WardError("This ward is not active.")
    if bed.status != "VACANT":
        raise WardError("That bed is not vacant. Choose another bed.")
    if bed.bed_type is None or bed.bed_type.price is None:
        raise WardError("This bed has no bed type with a bed-day price. Set it up in ward setup first.")
    errors = {}
    admission_type = data.get("admission_type") or ""
    if admission_type not in dict(Admission.TYPE):
        errors["admission_type"] = "Choose an admission type."
    reason = (data.get("reason") or "").strip()
    diagnosis = (data.get("diagnosis") or "").strip()
    if len(reason) < ADMISSION_REASON_MIN:
        errors["reason"] = f"The reason for admission must be at least {ADMISSION_REASON_MIN} characters."
    if not diagnosis:
        errors["diagnosis"] = "Diagnosis is required."
    expected = None
    if (data.get("expected_discharge") or "").strip():
        try:
            expected = date.fromisoformat(data["expected_discharge"].strip())
            if expected < timezone.localdate():
                errors["expected_discharge"] = "Expected discharge cannot be in the past."
        except ValueError:
            errors["expected_discharge"] = "Enter a valid date."
    if errors:
        raise ValidationError(errors)
    try:
        with transaction.atomic():
            # The stay is its own encounter, so bed-days and the discharge balance do not mix with the visit's.
            from triage.models import Encounter
            stay = Encounter.objects.create(patient=encounter.patient, encounter_type=WARD_STAY_TYPE,
                                            chief_complaint=f"Ward stay: {diagnosis[:200]}", opened_by=actor)
            admission = Admission.objects.create(
                patient=encounter.patient, encounter=encounter, stay=stay, bed=bed, admission_type=admission_type,
                reason=reason[:2000], diagnosis=diagnosis[:2000], expected_discharge=expected, admitted_by=actor)
    except IntegrityError:
        raise WardError("This patient or bed was just admitted by someone else. Refresh and try again.")
    _log(actor, bed, "OCCUPIED", f"Admitted: {admission.get_admission_type_display()}")
    log_action(actor, "wards.admitted", encounter.patient,
               {"description": f"Admitted to {bed} ({admission.get_admission_type_display()})."})
    return admission


@transaction.atomic
def transfer(actor, admission, to_bed, reason):
    require(actor, Cap.ADMISSION_TRANSFER)
    admission = Admission.objects.select_for_update().get(pk=admission.pk)
    if admission.status != "ADMITTED":
        raise WardError("Only an admitted patient can be transferred.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the patient is transferred."})
    to_bed = Bed.objects.select_for_update().select_related("ward").get(pk=to_bed.pk)
    if to_bed.pk == admission.bed_id:
        raise WardError("The patient is already in that bed.")
    if to_bed.status != "VACANT" or not to_bed.ward.active:
        raise WardError("The destination bed is not vacant.")
    from_bed = Bed.objects.select_for_update().get(pk=admission.bed_id)
    Transfer.objects.create(admission=admission, from_bed=from_bed, to_bed=to_bed, reason=reason,
                            transferred_by=actor)
    admission.bed = to_bed
    admission.save(update_fields=["bed"])
    _log(actor, from_bed, "CLEANING", f"Transferred to {to_bed}")
    _log(actor, to_bed, "OCCUPIED", f"Transferred from {from_bed}")
    log_action(actor, "wards.transferred", admission.patient,
               {"description": f"Transferred from {from_bed} to {to_bed}: {reason}"})
    return admission


class DischargeConfirmationRequired(WardError):
    """The admitting doctor is approving their own patient's discharge. Confirm again with this one-time token."""

    def __init__(self, token):
        super().__init__("You admitted this patient. Confirm again to approve their discharge.")
        self.token = token


@transaction.atomic
def request_discharge(actor, admission):
    """Ward staff ask for a discharge. The bed stays occupied until a doctor approves."""
    require(actor, Cap.ADMISSION_TRANSFER)
    adm = Admission.objects.select_for_update().get(pk=admission.pk)
    if adm.status == "DISCHARGE_REQUESTED":
        raise WardError("A discharge is already waiting for a doctor's approval.")
    if adm.status != "ADMITTED":
        raise WardError("This patient has already been discharged.")
    adm.status = "DISCHARGE_REQUESTED"
    adm.discharge_requested_at = timezone.now()
    adm.discharge_requested_by = actor
    adm.save(update_fields=["status", "discharge_requested_at", "discharge_requested_by"])
    log_action(actor, "wards.discharge_requested", adm.patient,
               {"description": f"Discharge requested for bed {adm.bed}."})
    return adm


def _discharge_fields(data):
    errors = {}
    summary = (data.get("discharge_summary") or "").strip()
    destination = (data.get("discharge_destination") or "").strip()
    if not summary:
        errors["discharge_summary"] = "A discharge summary is required before discharge."
    if not destination:
        errors["discharge_destination"] = "Say where the patient is going."
    if errors:
        raise ValidationError(errors)
    return summary[:5000], destination[:120], (data.get("follow_up") or "").strip()[:2000]


def _issue_or_check_token(admission_pk, token):
    """Own transaction, committed before any exception is raised, so the token survives the second call."""
    with transaction.atomic():
        adm = Admission.objects.select_for_update().get(pk=admission_pk)
        now = timezone.now()
        valid = bool(token and adm.discharge_confirm_token and adm.discharge_confirm_expires
                     and secrets.compare_digest(token, adm.discharge_confirm_token)
                     and now <= adm.discharge_confirm_expires)
        if valid:
            return None
        adm.discharge_confirm_token = secrets.token_urlsafe(16)
        adm.discharge_confirm_expires = now + timedelta(minutes=CONFIRM_MINUTES)
        adm.save(update_fields=["discharge_confirm_token", "discharge_confirm_expires"])
        return adm.discharge_confirm_token


def approve_discharge(actor, admission, data, token=""):
    """
    A doctor approves a requested discharge, with the summary and destination.
    If the doctor also admitted the patient, the first call raises DischargeConfirmationRequired and the second call
    must send the token back within CONFIRM_MINUTES. Invalid summary fields are refused before any token is issued.
    """
    require(actor, Cap.CLINICAL_ADMIT)
    summary, destination, follow_up = _discharge_fields(data)
    if admission.admitted_by_id == actor.pk:
        issued = _issue_or_check_token(admission.pk, token)
        if issued:
            raise DischargeConfirmationRequired(issued)
    return _complete_discharge(actor, admission.pk, summary, destination, follow_up)


def _open_clinical_items(encounter):
    """Things on the visit that must be finished before the patient leaves: orders not yet released,
    surgical cases still open, and prescriptions not yet dispensed or cancelled."""
    from lab import services as lab_services
    from pharmacy.models import Prescription
    from radiology import services as radiology_services
    from surgery import services as surgery_services

    items = []
    checks = [
        (lab_services.outstanding(encounter).count(), "lab order(s) not yet released"),
        (radiology_services.outstanding(encounter).count(), "imaging order(s) not yet released"),
        (surgery_services.outstanding(encounter).count(), "surgical case(s) still open"),
        (Prescription.objects.filter(encounter=encounter, source="FORMULARY", status__in=Prescription.OPEN_STATES).count(),
         "prescription(s) not yet dispensed or cancelled"),
    ]
    for count, label in checks:
        if count:
            items.append(f"{count} {label}")
    return items


@transaction.atomic
def _complete_discharge(actor, admission_pk, summary, destination, follow_up):
    adm = Admission.objects.select_for_update().select_related("encounter", "patient").get(pk=admission_pk)
    if adm.status == "DISCHARGED":
        raise WardError("This patient has already been discharged.")
    if adm.status != "DISCHARGE_REQUESTED":
        raise WardError("Ward staff must request the discharge first.")
    open_items = _open_clinical_items(adm.encounter)
    if open_items:
        raise WardError("The patient cannot be discharged yet: " + "; ".join(open_items) + ".")
    if not billing.is_settled(adm.billing_encounter):
        unposted = billing.awaiting_approval(adm.billing_encounter)
        if unposted:
            raise WardError(f"{unposted} charge(s) on this stay are still waiting for billing approval. "
                            "Billing must post them before discharge.")
        owed = billing.balance(adm.billing_encounter)
        raise WardError(f"KES {owed} is still owed on this stay. Settle it before discharge.")
    now = timezone.now()
    adm.status = "DISCHARGED"
    adm.discharged_by, adm.discharged_at = actor, now
    adm.discharge_summary, adm.discharge_destination, adm.follow_up = summary, destination, follow_up
    adm.discharge_confirm_token, adm.discharge_confirm_expires = "", None
    adm.save()
    if adm.stay_id:
        adm.stay.status, adm.stay.closed_at = "CLOSED", now
        adm.stay.save(update_fields=["status", "closed_at"])
    bed = Bed.objects.select_for_update().get(pk=adm.bed_id)
    _log(actor, bed, "CLEANING", "Patient discharged. Needs cleaning before reuse.")
    log_action(actor, "wards.discharged", adm.patient,
               {"description": f"Discharged from {bed} to {destination}."})
    return adm


@transaction.atomic
def save_bed_type(actor, data, bed_type=None):
    require(actor, Cap.WARD_CONFIGURE)
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationError({"name": "Name is required."})
    if BedType.objects.filter(name=name).exclude(pk=getattr(bed_type, "pk", None)).exists():
        raise ValidationError({"name": "A bed type with this name already exists."})
    bed_type = bed_type or BedType()
    try:
        billing.apply_price(actor, bed_type, data.get("price"), data.get("price_reason"))
    except BillingError as exc:
        raise ValidationError({"price": exc.messages[0]})
    bed_type.name = name
    bed_type.active = bool(data.get("active", True))
    bed_type.save()
    log_action(actor, "wards.bed_type_saved", None, {"description": f"Saved bed type {name}."})
    return bed_type


@transaction.atomic
def set_bed_type(actor, bed, bed_type):
    require(actor, Cap.WARD_CONFIGURE)
    if bed.status == "OCCUPIED":
        raise WardError("Change the bed type when the bed is not occupied.")
    bed.bed_type = bed_type
    bed.save(update_fields=["bed_type", "updated_at"])
    return bed


def post_bed_days(actor, today=None):
    """Posts one provisional bed-day per admitted patient for each calendar day in the stay, up to today.
    The discharge day is not charged. Safe to run more than once: a day is charged only once."""
    require(actor, Cap.BEDDAY_POST)
    today = today or timezone.localdate()
    posted = 0
    for admission in Admission.objects.select_related("bed__bed_type", "encounter", "patient") \
            .filter(status__in=Admission.ACTIVE).select_related("bed"):
        bed_type = admission.bed.bed_type if admission.bed.bed_type_id else None
        if bed_type is None or bed_type.price is None:
            continue
        start = timezone.localtime(admission.admitted_at).date()
        day = start
        while day <= today:
            if not BedDay.objects.filter(admission=admission, day=day).exists():
                with transaction.atomic():
                    charge = billing.create_service_charge(
                        actor, admission.billing_encounter, price=bed_type.price, item_code=f"BED:{bed_type.name}"[:40],
                        description=f"Bed-day {day:%d %b %Y}: {admission.bed}")
                    BedDay.objects.create(admission=admission, day=day, charge=charge)
                posted += 1
            day += timedelta(days=1)
    log_action(actor, "wards.bed_days_run", None, {"description": f"Bed-day run: {posted} charge(s) posted."})
    return posted
