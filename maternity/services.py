"""
Every maternity rule. Views only call these functions.

A pregnancy belongs to one female patient at a time. Delivery closes the pregnancy. Clinical values are
checked only for plausibility (a number must be possible), never against clinical thresholds: those
belong to the hospital's approved protocols, which are not built into the software.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import rules

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from access.audit_actions import AuditAction
from core.audit import log_action
from patients import services as patient_services
from patients.services import require
from rules import Cap

from datetime import timedelta

from billing import services as billing
from billing.services import BillingError
from triage.models import Encounter

from .models import (ANCVisit, Delivery, DeliveryPrice, LabourBed, LabourStay, NameCorrection, Newborn, Pregnancy,
                     Vaccination)
from .schedule import schedule_for

EDD_DAYS = 280  # Naegele: LMP + 280 days, used only when the clinician left the due date blank


def _int(value, label, errors, low, high, required=False):
    raw = str(value if value is not None else "").strip()
    if raw == "":
        if required:
            errors[label] = "Required."
        return None
    if not raw.isdigit():
        errors[label] = "Enter a whole number."
        return None
    number = int(raw)
    if not low <= number <= high:
        errors[label] = f"Must be between {low} and {high}."
        return None
    return number


def _decimal(value, label, errors, low, high, places=1):
    raw = str(value if value is not None else "").strip()
    if raw == "":
        return None
    try:
        number = Decimal(raw)
    except (InvalidOperation, ValueError):
        errors[label] = "Enter a number."
        return None
    if not number.is_finite() or not low <= number <= high:
        errors[label] = f"Must be between {low} and {high}."
        return None
    return round(number, places)


@transaction.atomic
def open_pregnancy(actor, patient, data):
    require(actor, Cap.MATERNITY_RECORD)
    profile = patient_services.current_profile(patient)
    if profile is None or profile.sex != "F":
        raise PermissionDenied("A pregnancy record can only be opened for a female patient.")
    if Pregnancy.objects.filter(patient=patient, status="ACTIVE").exists():
        raise ValidationError("This patient already has an active pregnancy record.")
    errors = {}
    gravida = _int(data.get("gravida"), "gravida", errors, 1, 30, required=True)
    parity = _int(data.get("parity"), "parity", errors, 0, 30, required=True)
    if gravida and parity is not None and parity > gravida:
        errors["parity"] = "Parity cannot be more than gravida."
    lmp = _date(data.get("lmp"), "lmp", errors)
    edd = _date(data.get("edd"), "edd", errors)
    if lmp and lmp > timezone.localdate():
        errors["lmp"] = "The last menstrual period cannot be in the future."
    if lmp and edd and edd < lmp:
        errors["edd"] = "The due date cannot be before the last menstrual period."
    if lmp and not edd:
        edd = lmp + timedelta(days=EDD_DAYS)
    if errors:
        raise ValidationError(errors)
    try:
        with transaction.atomic():
            return Pregnancy.objects.create(
                patient=patient, gravida=gravida, parity=parity, lmp=lmp, edd=edd,
                risk_factors=(data.get("risk_factors") or "").strip()[:4000], opened_by=actor)
    except IntegrityError:
        raise ValidationError("This patient already has an active pregnancy record.")


def _date(value, label, errors):
    raw = (value or "").strip() if isinstance(value, str) or value is None else str(value)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        errors[label] = "Enter a valid date."
        return None


@transaction.atomic
def record_anc(actor, pregnancy, data):
    require(actor, Cap.MATERNITY_RECORD)
    if pregnancy.status != "ACTIVE":
        raise ValidationError("This pregnancy is closed. Antenatal visits cannot be added.")
    errors = {}
    visit_date = _date(data.get("visit_date") or timezone.localdate().isoformat(), "visit_date", errors)
    if visit_date and visit_date > timezone.localdate():
        errors["visit_date"] = "The visit cannot be in the future."
    weeks = _int(data.get("gestation_weeks"), "gestation_weeks", errors, 0, 45)
    weight = _decimal(data.get("weight_kg"), "weight_kg", errors, 20, 250)
    systolic = _int(data.get("systolic_mmhg"), "systolic_mmhg", errors, 40, 300)
    diastolic = _int(data.get("diastolic_mmhg"), "diastolic_mmhg", errors, 20, 200)
    if (systolic is None) != (diastolic is None) and not errors:
        errors["diastolic_mmhg"] = "Enter both blood pressure values, or neither."
    if errors:
        raise ValidationError(errors)
    visit = ANCVisit.objects.create(
        pregnancy=pregnancy, visit_date=visit_date, gestation_weeks=weeks, weight_kg=weight,
        systolic_mmhg=systolic, diastolic_mmhg=diastolic, notes=(data.get("notes") or "").strip()[:4000],
        recorded_by=actor)
    log_action(actor, "maternity.anc_recorded", pregnancy.patient,
               {"description": f"Antenatal visit recorded on {visit_date}."})
    return visit


@transaction.atomic
def record_delivery(actor, pregnancy, data):
    require(actor, Cap.MATERNITY_RECORD)
    if pregnancy.status != "ACTIVE":
        raise ValidationError("This pregnancy already has a delivery.")
    errors = {}
    try:
        delivered_at = datetime.fromisoformat(data.get("delivered_at") or "")
        if timezone.is_naive(delivered_at):
            delivered_at = timezone.make_aware(delivered_at)
        if delivered_at > timezone.now():
            errors["delivered_at"] = "The delivery time cannot be in the future."
    except ValueError:
        errors["delivered_at"] = "Enter the date and time of birth."
        delivered_at = None
    delivery_type = data.get("delivery_type") or ""
    if delivery_type not in dict(Delivery.TYPE):
        errors["delivery_type"] = "Choose the delivery type."
    outcome = data.get("outcome") or ""
    if outcome not in dict(Delivery.OUTCOME):
        errors["outcome"] = "Choose the outcome."
    attendant = (data.get("attendant") or "").strip()
    if not attendant:
        errors["attendant"] = "Name the attendant."
    encounter = None
    price = DeliveryPrice.objects.filter(
        delivery_type=delivery_type, active=True).first() if delivery_type in dict(Delivery.TYPE) else None
    if delivery_type in dict(Delivery.TYPE) and (price is None or price.price is None):
        errors["delivery_type"] = "This delivery type has no price yet. Set it in the maternity catalogue first."
    if price is not None:
        encounter = Encounter.objects.filter(pk=data.get("encounter") or None, patient=pregnancy.patient).first() \
            if data.get("encounter") else None
        if encounter is None or encounter.status != "OPEN":
            errors["encounter"] = "Choose the open visit for this delivery, so the charge can be recorded."
    if errors:
        raise ValidationError(errors)
    charge = None
    if price is not None:
        charge = billing.create_service_charge(actor, encounter, price=price.price,
                                               item_code=f"DEL_{price.delivery_type}",
                                               description=f"Delivery: {price.get_delivery_type_display()}")
    delivery = Delivery.objects.create(
        pregnancy=pregnancy, delivered_at=delivered_at, delivery_type=delivery_type,
        outcome=outcome, attendant=attendant[:120], complications=(data.get("complications") or "").strip()[:4000],
        encounter=encounter, charge=charge, recorded_by=actor)
    LabourStay.objects.filter(pregnancy=pregnancy, status__in=["ACTIVE", "TO_WARD"]).update(
        status="DELIVERED", left_at=timezone.now())
    pregnancy.status = "DELIVERED"
    pregnancy.save(update_fields=["status"])
    log_action(actor, "maternity.delivery_recorded", pregnancy.patient,
               {"description": f"Delivery recorded ({delivery.get_delivery_type_display()})."})
    return delivery


# Plausibility limits for vitals at birth, copied from v1 (main: maternity/services.py VITAL_RANGES).
# They only reject impossible numbers. Clinical thresholds belong to the approved protocols and
# still need clinician review before go-live.
VITAL_RANGES = {
    "heart_rate_bpm": ("Heart rate (bpm)", 40, 250),
    "respiratory_rate": ("Respiratory rate (breaths/min)", 10, 120),
    "temperature_c": ("Temperature (°C)", 30, 43),
    "spo2_percent": ("Oxygen saturation (%)", 50, 100),
    "bp_systolic": ("Systolic blood pressure (mmHg)", 30, 200),
    "bp_diastolic": ("Diastolic blood pressure (mmHg)", 15, 150),
    "birth_length_cm": ("Length (cm)", 25, 70),
    "head_circumference_cm": ("Head circumference (cm)", 20, 45),
}
_DECIMAL_VITALS = {"temperature_c", "birth_length_cm", "head_circumference_cm"}


def _vitals_from(data, errors):
    """Parses and range-checks the vitals in `data`. Blank means not recorded."""
    values = {}
    for field, (label, low, high) in VITAL_RANGES.items():
        if field in _DECIMAL_VITALS:
            values[field] = _decimal(data.get(field), field, errors, Decimal(low), Decimal(high), 1)
        else:
            values[field] = _int(data.get(field), field, errors, low, high)
    if (values["bp_systolic"] is None) != (values["bp_diastolic"] is None) and "bp_diastolic" not in errors:
        errors["bp_diastolic"] = "Enter both blood pressure values, or neither."
    return values


@transaction.atomic
def record_newborn_vitals(actor, newborn, data):
    """Records or corrects a newborn's vitals. A value that was already recorded and changes needs a reason.
    The previous version is kept by simple-history, and the change is audited."""
    require(actor, Cap.MATERNITY_RECORD)
    newborn = Newborn.objects.select_for_update().select_related("delivery__pregnancy__patient").get(pk=newborn.pk)
    errors = {}
    values = _vitals_from(data, errors)
    reason = (data.get("reason") or "").strip()[:2000]
    changed = [f for f, v in values.items() if getattr(newborn, f) != v]
    already_recorded = any(getattr(newborn, f) is not None for f in VITAL_RANGES)
    if changed and already_recorded and not reason:
        errors["reason"] = "Say why a value that was already recorded is being changed."
    if errors:
        raise ValidationError(errors)
    if not changed:
        return newborn
    for field, value in values.items():
        setattr(newborn, field, value)
    newborn.save(update_fields=list(VITAL_RANGES))
    names = ", ".join(VITAL_RANGES[f][0] for f in changed)
    target = newborn.patient or newborn.delivery.pregnancy.patient
    log_action(actor, AuditAction.NEWBORN_VITALS_RECORDED, target,
               {"description": f"Vitals at birth recorded for newborn {newborn.temporary_name}: {names}.",
                "reason": reason})
    return newborn


@transaction.atomic
def add_newborn(actor, delivery, data):
    require(actor, Cap.MATERNITY_RECORD)
    errors = {}
    name = (data.get("temporary_name") or "").strip()
    if not name:
        errors["temporary_name"] = "Give a temporary name."
    sex = data.get("sex") or ""
    if sex not in dict(Newborn.SEX):
        errors["sex"] = "Choose male or female."
    order = _int(data.get("birth_order"), "birth_order", errors, 1, 20, required=True)
    weight = _decimal(data.get("birth_weight_kg"), "birth_weight_kg", errors, Decimal("0.2"), Decimal("9"), 2)
    apgar_1 = _int(data.get("apgar_1"), "apgar_1", errors, 0, 10)
    apgar_5 = _int(data.get("apgar_5"), "apgar_5", errors, 0, 10)
    vitals = _vitals_from(data, errors)
    if order and delivery.newborns.filter(birth_order=order).exists():
        errors["birth_order"] = "A newborn with this birth order is already recorded."
    if errors:
        raise ValidationError(errors)
    mother = delivery.pregnancy.patient
    profile = patient_services.current_profile(mother)
    mother_name = f"{profile.first_name} {profile.last_name}" if profile else mother.hospital_number
    # The newborn is registered as a full patient at birth. The mother is the consenting guardian.
    baby = patient_services.create_patient(
        actor, first_name=name[:100], last_name=profile.last_name if profile else "Baby", sex=sex,
        date_of_birth=timezone.localtime(delivery.delivered_at).date(),
        consent={"given_by_name": mother_name, "relationship": "MOTHER",
                 "identification": mother.hospital_number},
        registration_cap=Cap.MATERNITY_RECORD)
    newborn = Newborn.objects.create(
        delivery=delivery, patient=baby, birth_order=order, temporary_name=name[:120], sex=sex,
        birth_weight_kg=weight, apgar_1=apgar_1, apgar_5=apgar_5, recorded_by=actor, **vitals)
    birth_date = timezone.localtime(delivery.delivered_at).date()
    for code, vaccine, route, due in schedule_for(birth_date):
        Vaccination.objects.create(newborn=newborn, code=code, name=vaccine, route=route, due_date=due)
    log_action(actor, "maternity.newborn_recorded", delivery.pregnancy.patient,
               {"description": f"Newborn {name} recorded (birth order {order})."})
    return newborn



# ---------------------------------------------------------------------------
# Catalogue

@transaction.atomic
def save_delivery_price(actor, data, price=None):
    require(actor, Cap.MATERNITY_CATALOGUE)
    kind = data.get("delivery_type") or ""
    if kind not in dict(Delivery.TYPE):
        raise ValidationError({"delivery_type": "Choose a delivery type."})
    if DeliveryPrice.objects.filter(delivery_type=kind).exclude(pk=getattr(price, "pk", None)).exists():
        raise ValidationError({"delivery_type": "This delivery type already has a price."})
    price = price or DeliveryPrice()
    try:
        billing.apply_price(actor, price, data.get("price"), data.get("price_reason"))
    except BillingError as exc:
        raise ValidationError({"price": exc.messages[0]})
    if price.price is None:
        raise ValidationError({"price": "Enter the price."})
    price.delivery_type = kind
    price.active = bool(data.get("active", True))
    price.save()
    log_action(actor, "maternity.price_saved", None, {"description": f"Delivery price set for {kind}."})
    return price


@transaction.atomic
def save_labour_bed(actor, data, bed=None):
    require(actor, Cap.MATERNITY_CATALOGUE)
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationError({"name": "Name the labour bed."})
    if LabourBed.objects.filter(name=name).exclude(pk=getattr(bed, "pk", None)).exists():
        raise ValidationError({"name": "A labour bed with this name already exists."})
    bed = bed or LabourBed()
    bed.name, bed.active = name[:40], bool(data.get("active", True))
    bed.save()
    return bed


# ---------------------------------------------------------------------------
# Labour ward

@transaction.atomic
def admit_labour(actor, pregnancy, bed, encounter):
    require(actor, Cap.MATERNITY_RECORD)
    if pregnancy.status != "ACTIVE":
        raise ValidationError("This pregnancy is closed.")
    if encounter is None or encounter.status != "OPEN" or encounter.patient_id != pregnancy.patient_id:
        raise ValidationError("Admit to labour from an open visit for this patient.")
    if LabourStay.objects.filter(pregnancy=pregnancy, status="ACTIVE").exists():
        raise ValidationError("This patient is already in a labour bed.")
    bed = LabourBed.objects.select_for_update().get(pk=bed.pk)
    if not bed.active:
        raise ValidationError("That labour bed is not in use.")
    if LabourStay.objects.filter(bed=bed, status="ACTIVE").exists():
        raise ValidationError("That labour bed is occupied.")
    stay = LabourStay.objects.create(pregnancy=pregnancy, encounter=encounter, bed=bed, recorded_by=actor)
    log_action(actor, "maternity.labour_admitted", pregnancy.patient,
               {"description": f"Admitted to labour bed {bed.name}."})
    return stay


@transaction.atomic
def move_to_ward(actor, stay, ward_bed, data):
    """Moves a patient from labour to a ward bed through the ward admission rules (a doctor admits)."""
    require(actor, Cap.MATERNITY_RECORD)
    stay = LabourStay.objects.select_for_update().get(pk=stay.pk)
    if stay.status != "ACTIVE":
        raise ValidationError("This patient is not in a labour bed.")
    from wards import services as ward_services
    from wards.services import WardError
    try:
        admission = ward_services.admit(actor, stay.encounter, ward_bed, {
            "admission_type": "MATERNITY", "reason": (data.get("reason") or "Maternity: after delivery").strip(),
            "diagnosis": (data.get("diagnosis") or "").strip()})
    except WardError as exc:
        raise ValidationError(exc.messages)
    except PermissionDenied:
        raise ValidationError("Only a doctor can admit a patient from labour to a ward bed.")
    stay.status, stay.left_at, stay.admission = "TO_WARD", timezone.now(), admission
    stay.save(update_fields=["status", "left_at", "admission"])
    log_action(actor, "maternity.moved_to_ward", stay.pregnancy.patient,
               {"description": "Moved from labour to a ward bed."})
    return admission


# ---------------------------------------------------------------------------
# Newborn name correction (two people) and vaccinations

@transaction.atomic
def request_name_correction(actor, newborn, data):
    require(actor, Cap.MATERNITY_RECORD)
    if newborn.patient_id is None:
        raise ValidationError("This newborn has no patient record to correct.")
    first = (data.get("first_name") or "").strip()
    last = (data.get("last_name") or "").strip()
    reason = (data.get("reason") or "").strip()
    errors = {}
    if not first:
        errors["first_name"] = "Enter the corrected first name."
    if not last:
        errors["last_name"] = "Enter the corrected last name."
    if not reason:
        errors["reason"] = "Say why the name is being corrected."
    if NameCorrection.objects.filter(newborn=newborn, status="PENDING").exists():
        errors["first_name"] = "A correction is already waiting for approval."
    if errors:
        raise ValidationError(errors)
    correction = NameCorrection.objects.create(newborn=newborn, first_name=first[:100], last_name=last[:100],
                                               reason=reason[:2000], requested_by=actor)
    log_action(actor, "maternity.name_correction_requested", newborn.patient,
               {"description": "Name correction requested for a newborn; waiting for a second person."})
    return correction


@transaction.atomic
def decide_name_correction(actor, correction, approve, note=""):
    """A different person from the requester decides. Approval applies the change to the patient record."""
    correction = NameCorrection.objects.select_for_update(of=("self",)).select_related("newborn__patient").get(
        pk=correction.pk)
    if correction.status != "PENDING":
        raise ValidationError("This correction has already been decided.")
    if actor.pk == correction.requested_by_id and not rules.self_approval_allowed():
        raise ValidationError("The person who asked for the correction cannot approve it.")
    require(actor, Cap.PATIENT_CORRECT)
    if approve:
        profile = patient_services.current_profile(correction.newborn.patient)
        patient_services.correct_profile(actor, correction.newborn.patient, first_name=correction.first_name,
                                         last_name=correction.last_name, sex=profile.sex,
                                         date_of_birth=profile.date_of_birth,
                                         reason=f"Newborn name correction: {correction.reason}")
        correction.status = "APPLIED"
    else:
        correction.status = "REJECTED"
    correction.decided_by, correction.decided_at = actor, timezone.now()
    correction.decision_note = (note or "").strip()[:2000]
    correction.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
    log_action(actor, "maternity.name_correction_decided", correction.newborn.patient,
               {"description": f"Name correction {correction.get_status_display().lower()}."})
    return correction


@transaction.atomic
def give_vaccine(actor, vaccination, batch, given_at):
    """Records a vaccine given, drawing one dose from a pharmacy batch of the same vaccine code."""
    from pharmacy.services import PharmacyError, draw_doses, plan_draw
    require(actor, Cap.MATERNITY_RECORD)
    vaccination = Vaccination.objects.select_for_update().get(pk=vaccination.pk)
    if vaccination.given_at is not None:
        raise ValidationError("This vaccine has already been given.")
    batch = type(batch).objects.select_for_update().select_related("medicine").get(pk=batch.pk)
    if batch.medicine.code.upper() != vaccination.code:
        raise ValidationError({"batch": "That stock batch is not this vaccine."})
    if batch.expiry_date < timezone.localdate():
        raise ValidationError({"batch": "That batch has expired."})
    try:
        plan = plan_draw(batch.medicine, 1, batch=batch)
    except PharmacyError:
        raise ValidationError({"batch": "No doses left in that batch."})
    for pack, take in plan:
        draw_doses(actor, pack, take, reason=f"Vaccination {vaccination.code} for newborn")
    vaccination.given_at, vaccination.batch, vaccination.given_by = given_at, batch, actor
    vaccination.save(update_fields=["given_at", "batch", "given_by"])
    log_action(actor, "maternity.vaccine_given", vaccination.newborn.patient,
               {"description": f"{vaccination.name} given."})
    return vaccination


def temporary_children():
    """Newborns still registered under their temporary name: no name correction has been applied yet."""
    return (Newborn.objects.filter(patient__isnull=False)
            .exclude(name_corrections__status="APPLIED")
            .select_related("delivery__pregnancy__patient", "patient")
            .order_by("delivery__delivered_at", "birth_order"))
