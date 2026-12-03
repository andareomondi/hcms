"""
Every pharmacy rule. Views only call these functions.

Dispensing takes stock from the batch chosen, or from the batch expiring soonest that still has stock (FEFO),
inside a transaction with row locks, so two pharmacists cannot dispense the same stock. Negative stock is
refused. Every dispense is billed as a provisional service charge on the visit.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from billing import services as billing
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import Dispense, Medicine, Prescription, StockBatch, StockMovement

EXPIRY_WARNING_DAYS = 90


class PharmacyError(ValidationError):
    """A pharmacy rule the user must see. Shown as it is."""


def on_hand(batch):
    return batch.movements.aggregate(total=Sum("quantity"))["total"] or 0


def stock_for(medicine):
    """Batches of a medicine that still hold stock, soonest expiry first (FEFO order)."""
    return [b for b in medicine.batches.all().order_by("expiry_date", "received_at") if on_hand(b) > 0]


def total_on_hand(medicine):
    return sum(on_hand(b) for b in medicine.batches.all())


def expiry_state(batch, today=None):
    today = today or timezone.localdate()
    if batch.expiry_date < today:
        return "EXPIRED"
    if batch.expiry_date <= today + timedelta(days=EXPIRY_WARNING_DAYS):
        return "EXPIRING"
    return "OK"


def _int(value, label, errors, minimum=1):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        errors[label] = "Enter a whole number."
        return None
    if number < minimum:
        errors[label] = f"Must be at least {minimum}."
        return None
    return number


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

@transaction.atomic
def save_medicine(actor, data, medicine=None):
    require(actor, Cap.PHARMACY_CATALOGUE)
    errors = {}
    code = (data.get("code") or "").strip().upper()
    generic = (data.get("generic_name") or "").strip()
    if not code:
        errors["code"] = "Code is required."
    elif Medicine.objects.filter(code=code).exclude(pk=getattr(medicine, "pk", None)).exists():
        errors["code"] = "Another medicine already uses this code."
    if not generic:
        errors["generic_name"] = "Generic name is required."
    reorder = 0
    raw = str(data.get("reorder_level") or "0").strip()
    if raw.isdigit():
        reorder = int(raw)
    else:
        errors["reorder_level"] = "Enter a whole number, or 0."
    price = None
    price_id = (data.get("price_item") or "").strip()
    if price_id:
        from billing.models import PriceItem
        price = PriceItem.objects.filter(pk=price_id, active=True).first()
        if price is None:
            errors["price_item"] = "Choose an active price, or leave it empty."
    if errors:
        raise ValidationError(errors)
    medicine = medicine or Medicine()
    medicine.code, medicine.generic_name = code, generic
    for field in ("brand_name", "strength", "form", "route"):
        setattr(medicine, field, (data.get(field) or "").strip())
    medicine.unit = (data.get("unit") or "unit").strip() or "unit"
    medicine.controlled = bool(data.get("controlled"))
    medicine.reorder_level = reorder
    medicine.price_item = price
    medicine.active = bool(data.get("active", True))
    medicine.save()
    log_action(actor, "pharmacy.medicine_saved", None, {"description": f"Saved medicine {code} {generic}."})
    return medicine


# ---------------------------------------------------------------------------
# Prescribing (doctor)
# ---------------------------------------------------------------------------

@transaction.atomic
def prescribe(actor, encounter, medicine, data):
    require(actor, Cap.PHARMACY_PRESCRIBE)
    if encounter.status != "OPEN":
        raise PharmacyError("This visit is closed. Prescriptions cannot be written on it.")
    if not medicine.active:
        raise PharmacyError("This medicine is not active in the catalogue.")
    errors = {}
    dose = (data.get("dose") or "").strip()
    frequency = (data.get("frequency") or "").strip()
    if not dose:
        errors["dose"] = "Dose is required."
    if not frequency:
        errors["frequency"] = "Frequency is required."
    duration = _int(data.get("duration_days"), "duration_days", errors)
    quantity = _int(data.get("quantity"), "quantity", errors)
    if errors:
        raise ValidationError(errors)
    rx = Prescription.objects.create(
        encounter=encounter, medicine=medicine, dose=dose[:80], frequency=frequency[:80],
        duration_days=min(duration, 365), quantity=quantity,
        instructions=(data.get("instructions") or "").strip(), prescribed_by=actor)
    log_action(actor, "pharmacy.prescribed", encounter.patient,
               {"description": f"Prescribed {medicine} x{quantity} for {encounter.patient.hospital_number}."})
    return rx


@transaction.atomic
def cancel_prescription(actor, rx, reason):
    require(actor, Cap.PHARMACY_PRESCRIBE)
    if rx.prescribed_by_id != actor.pk:
        raise PermissionDenied
    if rx.status not in Prescription.OPEN_STATES or rx.dispenses.exists():
        raise PharmacyError("Only a prescription with nothing dispensed can be cancelled.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the prescription is cancelled."})
    rx.status, rx.cancel_reason = "CANCELLED", reason
    rx.save(update_fields=["status", "cancel_reason"])
    log_action(actor, "pharmacy.cancelled", rx.encounter.patient,
               {"description": f"Cancelled {rx.medicine}: {reason}"})
    return rx


# ---------------------------------------------------------------------------
# Stock (pharmacist)
# ---------------------------------------------------------------------------

@transaction.atomic
def receive_stock(actor, medicine, data):
    require(actor, Cap.PHARMACY_STOCK)
    errors = {}
    batch_number = (data.get("batch_number") or "").strip()
    if not batch_number:
        errors["batch_number"] = "Batch number is required."
    expiry = None
    try:
        expiry = date.fromisoformat((data.get("expiry_date") or "").strip())
        if expiry <= timezone.localdate():
            errors["expiry_date"] = "Expiry date must be in the future."
    except ValueError:
        errors["expiry_date"] = "Enter a valid expiry date."
    quantity = _int(data.get("quantity"), "quantity", errors)
    if errors:
        raise ValidationError(errors)
    batch, created = StockBatch.objects.get_or_create(
        medicine=medicine, batch_number=batch_number, defaults={"expiry_date": expiry, "received_by": actor})
    if not created and batch.expiry_date != expiry:
        raise ValidationError({"expiry_date": "This batch already exists with a different expiry date."})
    StockMovement.objects.create(batch=batch, kind="RECEIPT", quantity=quantity, actor=actor,
                                 reason="Stock received")
    log_action(actor, "pharmacy.received", None,
               {"description": f"Received {quantity} {medicine.unit} of {medicine} batch {batch_number}."})
    return batch


@transaction.atomic
def adjust_stock(actor, batch, change, reason, kind="ADJUST"):
    require(actor, Cap.PHARMACY_STOCK)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the stock is changed."})
    try:
        change = int(str(change).strip())
    except ValueError:
        raise ValidationError({"quantity": "Enter a whole number."})
    if change == 0:
        raise ValidationError({"quantity": "The change cannot be zero."})
    if kind not in ("ADJUST", "WRITE_OFF"):
        raise PharmacyError("That kind of stock change is not allowed here.")
    if kind == "WRITE_OFF" and change > 0:
        raise ValidationError({"quantity": "A write-off must reduce stock."})
    if on_hand(StockBatch.objects.select_for_update().get(pk=batch.pk)) + change < 0:
        raise PharmacyError("This change would take the batch below zero. Negative stock is not allowed.")
    StockMovement.objects.create(batch=batch, kind=kind, quantity=change, reason=reason, actor=actor)
    log_action(actor, "pharmacy.stock_changed", None,
               {"description": f"{kind} {change} on {batch.medicine} batch {batch.batch_number}: {reason}"})
    return batch


# ---------------------------------------------------------------------------
# Dispensing (pharmacist)
# ---------------------------------------------------------------------------

@transaction.atomic
def dispense(actor, rx, quantity, *, batch=None, patient_instructions=""):
    require(actor, Cap.PHARMACY_DISPENSE)
    rx = Prescription.objects.select_for_update(of=("self",)).get(pk=rx.pk)
    if rx.status not in Prescription.OPEN_STATES:
        raise PharmacyError("This prescription is not open for dispensing.")
    dispensed = sum(d.quantity for d in rx.dispenses.all())
    remaining = rx.quantity - dispensed
    if quantity < 1 or quantity > remaining:
        raise ValidationError({"quantity": f"Enter between 1 and {remaining}."})
    medicine = rx.medicine
    if medicine.price_item_id is None or not medicine.price_item.active:
        raise PharmacyError("This medicine has no price yet. Link a price in the catalogue first.")
    if batch is not None:
        candidates = [StockBatch.objects.select_for_update().get(pk=batch.pk)]
        if candidates[0].medicine_id != medicine.pk:
            raise PharmacyError("That batch is for a different medicine.")
    else:
        candidates = [StockBatch.objects.select_for_update().get(pk=b.pk) for b in stock_for(medicine)]
    chosen = None
    for candidate in candidates:
        if expiry_state(candidate) == "EXPIRED":
            continue
        if on_hand(candidate) >= quantity:
            chosen = candidate
            break
    if chosen is None:
        raise PharmacyError("There is not enough unexpired stock of this medicine to dispense the quantity.")
    movement = StockMovement.objects.create(batch=chosen, kind="DISPENSE", quantity=-quantity, actor=actor,
                                            reason=f"Dispensed for prescription {rx.pk}")
    charge = billing.create_service_charge(
        actor, rx.encounter, price_item=medicine.price_item, amount=medicine.price_item.amount * quantity,
        description=f"Medicine: {medicine} x{quantity}")
    record = Dispense.objects.create(prescription=rx, batch=chosen, quantity=quantity, charge=charge,
                                     patient_instructions=(patient_instructions or "").strip()[:2000],
                                     dispensed_by=actor, movement=movement)
    rx.status = "DISPENSED" if quantity == remaining else "PARTIAL"
    rx.save(update_fields=["status"])
    log_action(actor, "pharmacy.dispensed", rx.encounter.patient,
               {"description": f"Dispensed {quantity} x {medicine} from batch {chosen.batch_number}."})
    return record
