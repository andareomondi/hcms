"""
Every maternity rule. Views only call these functions.

A pregnancy belongs to one female patient at a time. Delivery closes the pregnancy. Clinical values are
checked only for plausibility (a number must be possible), never against clinical thresholds: those
belong to the hospital's approved protocols, which are not built into the software.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.audit import log_action
from patients import services as patient_services
from patients.services import require
from rules import Cap

from .models import ANCVisit, Delivery, Newborn, Pregnancy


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
    if errors:
        raise ValidationError(errors)
    delivery = Delivery.objects.create(
        pregnancy=pregnancy, delivered_at=delivered_at, delivery_type=delivery_type,
        outcome=outcome, attendant=attendant[:120], complications=(data.get("complications") or "").strip()[:4000],
        recorded_by=actor)
    pregnancy.status = "DELIVERED"
    pregnancy.save(update_fields=["status"])
    log_action(actor, "maternity.delivery_recorded", pregnancy.patient,
               {"description": f"Delivery recorded ({delivery.get_delivery_type_display()})."})
    return delivery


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
        birth_weight_kg=weight, apgar_1=apgar_1, apgar_5=apgar_5, recorded_by=actor)
    log_action(actor, "maternity.newborn_recorded", delivery.pregnancy.patient,
               {"description": f"Newborn {name} recorded (birth order {order})."})
    return newborn

