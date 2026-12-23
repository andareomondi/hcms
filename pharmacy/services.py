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
from django.db.models import Q, Sum
from django.utils import timezone

from billing import services as billing
from billing.services import BillingError
from access.audit_actions import AuditAction
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import Dispense, Medicine, Prescription, StockAdjustment, StockBatch, StockMovement

EXPIRY_WARNING_DAYS = 90
EXTERNAL_NOT_SUPPLIED = "External prescriptions are not supplied or billed by the hospital."


class PharmacyError(ValidationError):
    """A pharmacy rule the user must see. Shown as it is."""


class StockShortError(PharmacyError):
    """The hospital cannot supply the requested quantity. The prescriber may issue an external prescription."""


class UnpricedMedicine(PharmacyError):
    """Refused because the medicine has no price. Carries the medicine so the worklist can link to it."""

    def __init__(self, medicine_pk, message):
        super().__init__(message)
        self.medicine_pk = medicine_pk


def on_hand(batch):
    return batch.movements.aggregate(total=Sum("quantity"))["total"] or 0


def stock_for(medicine):
    """Batches of a medicine that still hold stock, soonest expiry first (FEFO order)."""
    return [b for b in medicine.batches.all().order_by("expiry_date", "received_at") if on_hand(b) > 0]


def total_on_hand(medicine):
    return sum(on_hand(b) for b in medicine.batches.all())


def usable_on_hand(medicine, today=None):
    """Units in batches that have not expired. Only these count as supplyable at prescribing."""
    today = today or timezone.localdate()
    return sum(on_hand(b) for b in medicine.batches.all() if b.expiry_date >= today)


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
    medicine = medicine or Medicine()
    try:
        billing.apply_price(actor, medicine, data.get("price"), data.get("price_reason"))
    except BillingError as exc:
        errors["price"] = exc.messages[0]
    if errors:
        raise ValidationError(errors)
    medicine.code, medicine.generic_name = code, generic
    for field in ("brand_name", "strength", "form", "route"):
        setattr(medicine, field, (data.get(field) or "").strip())
    medicine.unit = (data.get("unit") or "unit").strip() or "unit"
    medicine.controlled = bool(data.get("controlled"))
    medicine.reorder_level = reorder
    medicine.active = bool(data.get("active", True))
    medicine.save()
    log_action(actor, "pharmacy.medicine_saved", None, {"description": f"Saved medicine {code} {generic}."})
    return medicine


# ---------------------------------------------------------------------------
# Prescribing (doctor)
# ---------------------------------------------------------------------------

@transaction.atomic
def allergy_conflicts(patient, medicine):
    """Active allergies that match this medicine by name, brand, or its allergen class."""
    from patients.services import allergy_status
    names = {n.strip().lower() for n in (medicine.generic_name, medicine.brand_name) if n and n.strip()}
    class_names = set()
    if medicine.allergen_class_id:
        class_names = {n.strip().lower() for n in
                       medicine.allergen_class.allergens.filter(active=True).values_list("name", flat=True)}
    hits = []
    for allergy in patient.allergies.all():
        sub = (allergy.substance or "").strip().lower()
        if not sub or allergy_status(allergy) != "ACTIVE":
            continue
        if sub in class_names or any(sub == n or sub in n or n in sub for n in names):
            hits.append(allergy)
    return hits


def interaction_conflicts(patient, medicine):
    """Interactions between this medicine and the patient's recent, not cancelled, prescriptions."""
    from datetime import timedelta
    from .interactions import find_interactions
    since = timezone.now() - timedelta(days=90)
    others = (Prescription.objects.filter(encounter__patient=patient, prescribed_at__gte=since, source="FORMULARY")
              .exclude(status="CANCELLED").exclude(medicine=medicine).select_related("medicine"))
    names = {rx.medicine.generic_name for rx in others}
    return find_interactions(medicine.generic_name, sorted(names))


def prescribe(actor, encounter, medicine, data, *, require_stock=False):
    """
    A formulary prescription. With require_stock (the consultation path), it is refused with StockShortError
    when the hospital cannot supply the quantity from unexpired stock; the prescriber then issues an
    external prescription instead (v1 behaviour). Without it, the prescription is written and may be
    marked out of stock at the worklist.
    """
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
    if require_stock:
        available = usable_on_hand(medicine)
        if quantity > available:
            raise StockShortError(f"Only {available} unit(s) of {medicine} can be prescribed now; "
                                  f"{quantity} are needed.")
    override = (data.get("allergy_override_reason") or "").strip()[:300]
    interaction_override = (data.get("interaction_override_reason") or "").strip()[:300]
    interactions = interaction_conflicts(encounter.patient, medicine)
    if interactions and not interaction_override:
        described = "; ".join(f"{name} ({sev.lower()}: {effect})" for name, sev, effect in interactions)
        raise ValidationError(f"Possible drug interaction with {described}. "
                              "Write an interaction override reason to prescribe anyway.")
    conflicts = allergy_conflicts(encounter.patient, medicine)
    if conflicts and not override:
        names = ", ".join(a.substance for a in conflicts)
        raise ValidationError(f"The patient has a recorded allergy to {names}. "
                              "Write an override reason to prescribe anyway.")
    rx = Prescription.objects.create(
        encounter=encounter, medicine=medicine, dose=dose[:80], frequency=frequency[:80],
        duration_days=min(duration, 365), quantity=quantity,
        instructions=(data.get("instructions") or "").strip(), prescribed_by=actor,
        allergy_override_reason=override if conflicts else "",
        interaction_override_reason=interaction_override if interactions else "")
    if conflicts:
        log_action(actor, "pharmacy.allergy_override", encounter.patient,
                   {"description": f"Allergy override for {medicine} on {encounter.patient.hospital_number}: {override}"})
    log_action(actor, "pharmacy.prescribed", encounter.patient,
               {"description": f"Prescribed {medicine} x{quantity} for {encounter.patient.hospital_number}."})
    return rx


@transaction.atomic
def prescribe_external(actor, encounter, data):
    """
    An external prescription: the patient buys the medicine outside. The hospital never supplies,
    dispenses, stocks or bills it. The prescriber gives the allergy acknowledgement, and a reason if
    the name matches a formulary medicine (v1 rule).
    """
    require(actor, Cap.PHARMACY_PRESCRIBE)
    if encounter.status != "OPEN":
        raise PharmacyError("This visit is closed. Prescriptions cannot be written on it.")
    errors = {}
    name = (data.get("external_name") or "").strip()
    strength = (data.get("external_strength") or "").strip()
    form = (data.get("external_form") or "").strip()
    reason = (data.get("external_reason") or "").strip()
    dose = (data.get("dose") or "").strip()
    frequency = (data.get("frequency") or "").strip()
    if not name:
        errors["external_name"] = "Enter the medicine name."
    if not dose:
        errors["dose"] = "Dose is required."
    if not frequency:
        errors["frequency"] = "Frequency is required."
    duration = _int(data.get("duration_days"), "duration_days", errors)
    if not data.get("allergy_check_acknowledged"):
        errors["allergy_check_acknowledged"] = ("Confirm the allergy check and accept responsibility "
                                                "to issue an external prescription.")
    if errors:
        raise ValidationError(errors)
    matches = Medicine.objects.filter(active=True).filter(
        Q(brand_name__iexact=name) | Q(generic_name__iexact=name)).exists()
    if matches and not reason:
        raise ValidationError({"external_reason": f"'{name}' is in the hospital formulary. Give a reason to "
                                                  "prescribe it as external, or choose it from the formulary."})
    now = timezone.now()
    rx = Prescription.objects.create(
        encounter=encounter, source="EXTERNAL", medicine=None,
        external_name=name[:200], external_strength=strength[:60], external_form=form[:60],
        external_reason=reason[:2000],
        external_acknowledged_by=actor, external_acknowledged_at=now,
        dose=dose[:80], frequency=frequency[:80], duration_days=min(duration, 365),
        quantity=1,  # the hospital does not supply external stock; the field only satisfies the model
        instructions=(data.get("instructions") or "").strip(), prescribed_by=actor,
    )
    log_action(actor, AuditAction.EXTERNAL_PRESCRIPTION_ACKNOWLEDGED, encounter.patient,
               {"description": f"External prescription '{name}' for {encounter.patient.hospital_number}, "
                               f"acknowledged by {actor}. Matched formulary: {matches}. "
                               f"Reason: {reason or 'none'}. {EXTERNAL_NOT_SUPPLIED}"})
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
               {"description": f"Cancelled {rx.label}: {reason}"})
    return rx


# ---------------------------------------------------------------------------
# Stock (pharmacist)
# ---------------------------------------------------------------------------

@transaction.atomic
def receive_stock(actor, medicine, data):
    require(actor, Cap.PHARMACY_RECEIVE)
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
    if (data.get("packs") or "").strip():
        if medicine.stock_unit_id is None:
            errors["packs"] = "This medicine has no stock unit. Enter the quantity in single units."
            quantity = None
        else:
            packs = _int(data.get("packs"), "packs", errors)
            quantity = packs * medicine.stock_unit.units_per_pack if packs else None
    else:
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


def _validated_change(change, kind, reason):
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
    return change, reason


def request_adjustment(actor, batch, change, reason, kind="ADJUST"):
    """A pharmacist asks for a stock change. Nothing changes until a different person approves it."""
    require(actor, Cap.PHARMACY_STOCK)
    change, reason = _validated_change(change, kind, reason)
    if on_hand(batch) + change < 0:
        raise PharmacyError("This change would take the batch below zero. Negative stock is not allowed.")
    adj = StockAdjustment.objects.create(batch=batch, kind=kind, change=change, reason=reason, requested_by=actor)
    log_action(actor, "pharmacy.adjustment_requested", None,
               {"description": f"{kind} {change} requested on {batch.medicine} batch {batch.batch_number}: {reason}"})
    return adj


@transaction.atomic
def decide_adjustment(actor, adj, approve, note=""):
    require(actor, Cap.PHARMACY_APPROVE)
    adj = StockAdjustment.objects.select_for_update().get(pk=adj.pk)
    if adj.status != "PENDING":
        raise PharmacyError("This adjustment has already been decided.")
    if adj.requested_by_id == actor.pk:
        raise ValidationError("The person who asked for the change cannot approve it.")
    note = (note or "").strip()[:300]
    adj.decided_by = actor
    adj.decided_at = timezone.now()
    adj.decision_note = note
    if not approve:
        adj.status = "REJECTED"
        adj.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
        log_action(actor, "pharmacy.adjustment_rejected", None,
                   {"description": f"Rejected {adj.kind} {adj.change} on {adj.batch.medicine}: {note}"})
        return adj
    batch = StockBatch.objects.select_for_update().get(pk=adj.batch_id)
    if on_hand(batch) + adj.change < 0:
        raise PharmacyError("Stock has changed since the request. This would take the batch below zero.")
    movement = StockMovement.objects.create(batch=batch, kind=adj.kind, quantity=adj.change,
                                            reason=adj.reason, actor=adj.requested_by)
    adj.movement = movement
    adj.status = "APPROVED"
    adj.save(update_fields=["status", "decided_by", "decided_at", "decision_note", "movement"])
    log_action(actor, "pharmacy.adjustment_approved", None,
               {"description": f"Approved {adj.kind} {adj.change} on {batch.medicine} batch {batch.batch_number}: {adj.reason}"})
    return adj


def _require_formulary(rx):
    """External prescriptions are never checked, dispensed or charged by the hospital."""
    if rx.source != "FORMULARY" or rx.medicine_id is None:
        raise PharmacyError(EXTERNAL_NOT_SUPPLIED)


@transaction.atomic
def confirm_check(actor, rx):
    """First and second check before dispensing. The same pharmacist must do both."""
    require(actor, Cap.PHARMACY_DISPENSE)
    rx = Prescription.objects.select_for_update().get(pk=rx.pk)
    _require_formulary(rx)
    if rx.status not in Prescription.OPEN_STATES:
        raise PharmacyError("This prescription is not open for dispensing.")
    if rx.check_count >= 2:
        raise PharmacyError("This prescription has already been checked twice. Dispense it or start again.")
    if rx.checked_by_id not in (None, actor.pk):
        raise PharmacyError("Checks must be done by the same pharmacist. Start the checks again.")
    rx.checked_by = actor
    rx.check_count += 1
    rx.save(update_fields=["checked_by", "check_count"])
    log_action(actor, "pharmacy.dispense_checked", rx.encounter.patient,
               {"description": f"Check {rx.check_count} of 2 for {rx.medicine} on {rx.encounter.patient.hospital_number}."})
    return rx


# ---------------------------------------------------------------------------
# Dispensing (pharmacist)
# ---------------------------------------------------------------------------

@transaction.atomic
def dispense(actor, rx, quantity, *, batch=None, patient_instructions="", emergency_reason=""):
    require(actor, Cap.PHARMACY_DISPENSE)
    rx = Prescription.objects.select_for_update(of=("self",)).get(pk=rx.pk)
    _require_formulary(rx)
    if rx.status not in Prescription.OPEN_STATES:
        raise PharmacyError("This prescription is not open for dispensing.")
    if rx.check_count < 2 or rx.checked_by_id != actor.pk:
        raise PharmacyError("Check this prescription twice, as the same pharmacist, before dispensing.")
    dispensed = sum(d.quantity for d in rx.dispenses.all())
    remaining = rx.quantity - dispensed
    if quantity < 1 or quantity > remaining:
        raise ValidationError({"quantity": f"Enter between 1 and {remaining}."})
    medicine = rx.medicine
    emergency_reason = (emergency_reason or "").strip()[:300]
    if medicine.price is None:
        raise UnpricedMedicine(medicine.pk, "This medicine has no price, so it cannot be dispensed. "
                               "Link a price in the medicine catalogue first.")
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
    charge = None
    if emergency_reason:
        log_action(actor, "pharmacy.emergency_dispense", rx.encounter.patient,
                   {"description": f"Emergency dispense without payment: {emergency_reason}"})
    else:
        charge = billing.create_service_charge(
            actor, rx.encounter, price=medicine.price, amount=medicine.price * quantity, item_code=medicine.code,
            description=f"Medicine: {medicine} x{quantity} {medicine.unit} (priced per single unit)")
    record = Dispense.objects.create(prescription=rx, batch=chosen, quantity=quantity, charge=charge,
                                     patient_instructions=(patient_instructions or "").strip()[:2000],
                                     dispensed_by=actor, movement=movement, emergency_reason=emergency_reason)
    rx.status = "DISPENSED" if quantity == remaining else "PARTIAL"
    rx.check_count = 0
    rx.checked_by = None
    rx.save(update_fields=["status", "check_count", "checked_by"])
    log_action(actor, "pharmacy.dispensed", rx.encounter.patient,
               {"description": f"Dispensed {quantity} x {medicine} from batch {chosen.batch_number}."})
    return record