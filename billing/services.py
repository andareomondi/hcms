"""
Every billing rule. Views only call these functions. Money is only ever added as new rows.

Balance of an encounter = approved charges - payments + refunds. A positive balance is owed by the patient,
a negative balance is owed back to the patient (an overpayment, usually after a reversal).
"""
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

import rules
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import Charge, PriceItem, PriceRevision, Payment, ReceiptCounter, Refund

ZERO = Decimal("0.00")


def _sum(queryset):
    return queryset.aggregate(total=Sum("amount"))["total"] or ZERO


def billed(encounter):
    return _sum(Charge.objects.filter(encounter=encounter, status="APPROVED"))


def paid(encounter):
    return _sum(Payment.objects.filter(encounter=encounter))


def refunded(encounter):
    return _sum(Refund.objects.filter(encounter=encounter))


def balance(encounter):
    """Positive: the patient owes this. Negative: the hospital owes the patient."""
    return billed(encounter) - paid(encounter) + refunded(encounter)


def owed_back(encounter):
    return max(ZERO, -balance(encounter))


def requires_prepay(encounter_type):
    entry = rules.encounter_types().get(encounter_type)
    return bool(entry and entry["prepay"])


def prepay_cleared(encounter):
    """
    The payment gate. A visit that needs prepayment is cleared once its consultation charge is approved and
    nothing is owing. Emergency and resuscitation visits are never held here.
    """
    if not requires_prepay(encounter.encounter_type):
        return True
    consultation_approved = Charge.objects.filter(
        encounter=encounter, kind="CONSULTATION", status="APPROVED").exists()
    return consultation_approved and balance(encounter) <= ZERO


def current_price(code):
    item = PriceItem.objects.filter(code=code, active=True).first()
    if item is None:
        raise BillingError(f"No active price is set for {code}. Set it on the Prices page first.")
    return item


@transaction.atomic
def create_consultation_charge(actor, encounter):
    """Called when a visit is opened. The charge starts provisional until billing approves it."""
    item = current_price(f"CONSULT_{encounter.encounter_type}")
    return Charge.objects.create(
        encounter=encounter, price_item=item, kind="CONSULTATION", description=item.name,
        amount=item.amount, created_by=actor)


@transaction.atomic
def create_service_charge(actor, encounter, *, price_item, description, amount=None):
    """A billable service during a visit (lab test, imaging, medicine). Starts provisional.
    amount defaults to the price item amount; pass a total when the quantity is more than one."""
    if price_item is None or not price_item.active:
        raise BillingError("This service has no active price. Set one on the Prices page first.")
    total = price_item.amount if amount is None else amount
    return Charge.objects.create(
        encounter=encounter, price_item=price_item, kind="SERVICE", description=description[:255],
        amount=total, created_by=actor)


@transaction.atomic
def approve_charge(actor, charge):
    """Approves one provisional charge (the legacy "Post Charge" step)."""
    require(actor, Cap.BILLING_POST)
    if charge.status != "PROVISIONAL":
        raise BillingError("This charge is not waiting for approval.")
    charge.status, charge.approved_by, charge.approved_at = "APPROVED", actor, timezone.now()
    charge.save(update_fields=["status", "approved_by", "approved_at"])
    log_action(actor, "billing.approved", charge.encounter.patient,
               {"description": f"Approved {charge.description} (KES {charge.amount})."})
    return charge


@transaction.atomic
def approve_charges(actor, encounter):
    require(actor, Cap.BILLING_POST)
    pending = Charge.objects.select_for_update().filter(encounter=encounter, status="PROVISIONAL")
    count = pending.count()
    if count == 0:
        raise BillingError("Nothing is waiting for approval on this visit.")
    pending.update(status="APPROVED", approved_by=actor, approved_at=timezone.now())
    log_action(actor, "billing.approved", encounter.patient,
               {"description": f"Approved {count} charge(s) on {encounter.patient.hospital_number}."})
    return count


@transaction.atomic
def void_charge(actor, charge, reason):
    require(actor, Cap.BILLING_POST)
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the charge is voided.")
    if charge.status != "PROVISIONAL":
        raise BillingError("Only a charge that is not yet approved can be voided. Reverse it instead.")
    charge.status = "VOIDED"
    charge.reason = reason
    charge.save(update_fields=["status", "reason"])
    log_action(actor, "billing.voided", charge.encounter.patient,
               {"description": f"Voided {charge.description}: {reason}"})
    return charge


@transaction.atomic
def set_price(actor, item, amount, reason):
    """Admin, superuser and billing officers can change a price. Every change is kept in the history."""
    require(actor, Cap.BILLING_PRICES)
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the price is changing.")
    try:
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except Exception:
        raise BillingError("Enter the price as a number.")
    if amount < ZERO:
        raise BillingError("A price cannot be negative.")
    if amount == item.amount:
        raise BillingError("The price is already this amount.")
    PriceRevision.objects.create(item=item, amount=amount, reason=reason, changed_by=actor)
    item.amount = amount
    item.save(update_fields=["amount", "updated_at"])
    log_action(actor, "billing.price_changed", None,
               {"description": f"{item.name} set to KES {amount}: {reason}"})
    return item


def create_price_item(actor, code, name, amount, reason):
    """Create a service price (for example X-ray or CT) from the Prices page. The first history row records why."""
    require(actor, Cap.BILLING_PRICES)
    code = (code or "").strip().upper()
    name = (name or "").strip()
    reason = (reason or "").strip()
    if not code or len(code) > 40:
        raise BillingError("Enter a code of up to 40 characters, for example XRAY-CHEST.")
    if not name or len(name) > 120:
        raise BillingError("Enter the service name, up to 120 characters.")
    if not reason:
        raise BillingError("Say why this price is being added.")
    try:
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except Exception:
        raise BillingError("Enter the price as a number.")
    if amount < ZERO:
        raise BillingError("A price cannot be negative.")
    if PriceItem.objects.filter(code=code).exists():
        raise BillingError(f"The code {code} is already used. Choose another code.")
    with transaction.atomic():
        item = PriceItem.objects.create(code=code, name=name, amount=amount)
        PriceRevision.objects.create(item=item, amount=amount, reason=f"Added: {reason}", changed_by=actor)
        log_action(actor, "billing.price_created", None,
                   {"description": f"Price {code} '{name}' added at KES {amount}: {reason}"})
    return item


def _next_receipt():
    ReceiptCounter.objects.get_or_create(key="receipts")
    counter = ReceiptCounter.objects.select_for_update().get(key="receipts")
    counter.value += 1
    counter.save(update_fields=["value"])
    return f"RCT-{counter.value:07d}"


@transaction.atomic
def record_payment(actor, encounter, *, amount, method, reference="", payer_type="SELF", payer_name="",
                   payer_relationship="", payer_id_number="", payer_phone=""):
    require(actor, Cap.BILLING_PAY)
    amount = _money(amount, "Amount")
    if method not in dict(Payment.METHOD):
        raise BillingError("Choose cash or M-Pesa.")
    if method == "MPESA" and not reference.strip():
        raise BillingError("Enter the M-Pesa transaction code.")
    if payer_type not in dict(Payment.PAYER):
        raise BillingError("Say who is paying.")
    if payer_type == "OTHER" and not all(v.strip() for v in (payer_name, payer_relationship, payer_id_number)):
        raise BillingError("For another adult, enter their full name, relationship and ID number.")
    if payer_type == "SELF":
        payer_name = payer_relationship = payer_id_number = ""
    owing = balance(encounter)
    if owing <= ZERO:
        raise BillingError("Nothing is owing on this visit.")
    if amount > owing:
        raise BillingError(f"The patient owes KES {owing}. Enter no more than that.")
    payment = Payment.objects.create(
        receipt_number=_next_receipt(), encounter=encounter, amount=amount, method=method,
        reference=reference.strip().upper(), payer_type=payer_type, payer_name=payer_name.strip(),
        payer_relationship=payer_relationship.strip(), payer_id_number=payer_id_number.strip(),
        payer_phone=payer_phone.strip(), recorded_by=actor)
    log_action(actor, "billing.payment_recorded", encounter.patient,
               {"description": f"{payment.receipt_number}: KES {amount} by {method}."})
    return payment


@transaction.atomic
def reverse_charge(actor, charge, *, amount, reason):
    """
    Partial or full correction of an approved charge. The original stays. A negative charge is added that
    points back at it. Only the billing officer, admin or superuser can do this.
    """
    require(actor, Cap.BILLING_REFUND)
    amount = _money(amount, "Amount")
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the charge is being reversed.")
    if charge.status != "APPROVED" or charge.kind == "REVERSAL":
        raise BillingError("Only an approved charge can be reversed.")
    already = _sum(Charge.objects.filter(reversal_of=charge, status="APPROVED"))  # negative amounts
    remaining = charge.amount + already
    if amount > remaining:
        raise BillingError(f"Only KES {remaining} of this charge can still be reversed.")
    reversal = Charge.objects.create(
        encounter=charge.encounter, price_item=charge.price_item, kind="REVERSAL",
        description=f"Reversal of {charge.description}", amount=-amount, reversal_of=charge,
        status="APPROVED", reason=reason, created_by=actor, approved_by=actor, approved_at=timezone.now())
    log_action(actor, "billing.charge_reversed", charge.encounter.patient,
               {"description": f"Reversed KES {amount} of {charge.description}: {reason}"})
    return reversal


@transaction.atomic
def pay_refund(actor, encounter, *, amount, method, reason, reference=""):
    """Pays money back to the patient. Only possible for money the patient has overpaid."""
    require(actor, Cap.BILLING_REFUND)
    amount = _money(amount, "Refund amount")
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the money is being paid back.")
    if method not in dict(Refund.METHOD):
        raise BillingError("Choose cash or M-Pesa.")
    if method == "MPESA" and not reference.strip():
        raise BillingError("Enter the M-Pesa transaction code.")
    due = owed_back(encounter)
    if due <= ZERO:
        raise BillingError("Nothing is owed back on this visit.")
    if amount > due:
        raise BillingError(f"At most KES {due} can be paid back on this visit.")
    refund = Refund.objects.create(encounter=encounter, amount=amount, reason=reason, method=method,
                                   reference=reference.strip(), paid_by=actor)
    log_action(actor, "billing.refund_paid", encounter.patient,
               {"description": f"Paid back KES {amount} by {method}: {reason}"})
    return refund


def _money(value, label):
    try:
        number = Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        raise BillingError(f"{label} must be a number.")
    if number <= ZERO:
        raise BillingError(f"{label} must be more than zero.")
    return number


class BillingError(ValidationError):
    """A billing rule the officer must see. Shown as it is."""
