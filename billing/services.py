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

from .models import (BillingAccount, Charge, ConsultationFee, Discount, Payment, PaymentAllocation,
                     ReceiptCounter, Refund, RefundRequest)

ZERO = Decimal("0.00")


def _sum(queryset):
    return queryset.aggregate(total=Sum("amount"))["total"] or ZERO


def discounts_on(charge):
    return _sum(Discount.objects.filter(charge=charge))


def allocated_to(charge):
    return _sum(PaymentAllocation.objects.filter(charge=charge))


def billed(encounter):
    """Approved charges, less any discounts granted on them."""
    gross = _sum(Charge.objects.filter(encounter=encounter, status="APPROVED"))
    discounts = _sum(Discount.objects.filter(charge__encounter=encounter))
    return gross - discounts


def paid(encounter):
    return _sum(Payment.objects.filter(encounter=encounter))


def refunded(encounter):
    return _sum(Refund.objects.filter(encounter=encounter))


def balance(encounter):
    """Positive: the patient owes this. Negative: the hospital owes the patient."""
    return billed(encounter) - paid(encounter) + refunded(encounter)


def awaiting_approval(encounter):
    """Charges the hospital has recorded but billing has not yet posted. They are owed, but not yet
    shown as owing, so gates must treat them as unsettled. Otherwise a bed-day or test could be
    released before anyone posted its price."""
    return Charge.objects.filter(encounter=encounter, status="PROVISIONAL").count()


def is_settled(encounter):
    """True only when every charge is posted and nothing is owing. Discharge uses this for every stay."""
    return balance(encounter) <= ZERO and awaiting_approval(encounter) == 0


def may_release_care(encounter):
    """The lab and imaging gate. Routine visits (prepayment) must be fully posted and paid. Emergency visits
    are not held for posting, so only money already approved and owing is checked for them."""
    if requires_prepay(encounter.encounter_type):
        return is_settled(encounter)
    return balance(encounter) <= ZERO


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


def consultation_fee(encounter_type):
    fee = ConsultationFee.objects.filter(encounter_type=encounter_type, active=True).first()
    if fee is None:
        raise BillingError(f"No active consultation fee is set for {encounter_type}. Set it on the Prices page first.")
    return fee


@transaction.atomic
def create_consultation_charge(actor, encounter):
    """Called when a visit is opened. The charge starts provisional until billing approves it."""
    fee = consultation_fee(encounter.encounter_type)
    return Charge.objects.create(
        encounter=encounter, item_code=f"CONSULT_{encounter.encounter_type}", kind="CONSULTATION",
        description=f"{encounter.encounter_type.replace('_', ' ').title()} consultation",
        amount=fee.price, created_by=actor)


@transaction.atomic
def create_service_charge(actor, encounter, *, price, description, item_code="", amount=None):
    """A billable service during a visit (lab test, imaging, medicine). Starts provisional.
    price is the record's own price; amount defaults to it. Pass a total when the quantity is more than one."""
    if price is None:
        raise BillingError("This service has no price. Set one in its catalogue first.")
    total = price if amount is None else amount
    return Charge.objects.create(
        encounter=encounter, item_code=(item_code or "")[:40], kind="SERVICE",
        description=description[:255], amount=total, created_by=actor)


@transaction.atomic
def approve_charge(actor, charge):
    """Approves one provisional charge (the legacy "Post Charge" step)."""
    require(actor, Cap.BILLING_POST)
    if charge.status != "PROVISIONAL":
        raise BillingError("This charge is not waiting for approval.")
    charge.status, charge.approved_by, charge.approved_at = "APPROVED", actor, timezone.now()
    charge.save(update_fields=["status", "approved_by", "approved_at"])
    refresh_account(charge.encounter.patient)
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
    refresh_account(encounter.patient)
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


def parse_price(raw):
    """A price typed into a form. Empty means no price yet. Raises BillingError for anything else."""
    text = str(raw or "").strip().replace(",", "")
    if not text:
        return None
    try:
        amount = Decimal(text).quantize(Decimal("0.01"))
    except Exception:
        raise BillingError("Enter the price as a number.")
    if amount < ZERO:
        raise BillingError("A price cannot be negative.")
    return amount


@transaction.atomic
def set_price(actor, record, amount, reason):
    """Change the price held by one record (medicine, test, procedure, bed type, delivery, consultation fee).
    Needs the billing prices capability. simple-history keeps the old and new values with who and why."""
    require(actor, Cap.BILLING_PRICES)
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the price is changing.")
    new = parse_price(amount)
    if new is None:
        raise BillingError("Enter the price.")
    if record.price == new:
        raise BillingError("The price is already this amount.")
    record._history_user = actor
    record._change_reason = reason[:100]
    record.price = new
    record.save(update_fields=["price"])
    log_action(actor, "billing.price_changed", None,
               {"description": f"{record} set to KES {new}: {reason}"})
    return record


def apply_price(actor, record, raw, reason=""):
    """Sets the price on a record being saved by its catalogue (not yet saved). Returns nothing; the caller saves.
    Setting the first price needs only the catalogue's own capability. Changing an existing price needs the
    billing prices capability and a reason. simple-history keeps every change."""
    new = parse_price(raw)
    if new == record.price:
        return
    reason = (reason or "").strip()[:100]
    if record.price is not None:
        require(actor, Cap.BILLING_PRICES)
        if not reason:
            raise BillingError("Say why the price is changing.")
    record._history_user = actor
    record._change_reason = reason or "Price set"
    record.price = new


def refresh_account(patient):
    """Recomputes the patient's running balance from every visit. Called after each posting that moves money."""
    from triage.models import Encounter
    total = ZERO
    for encounter in Encounter.objects.filter(patient=patient):
        total += balance(encounter)
    account, _ = BillingAccount.objects.get_or_create(patient=patient)
    account.balance = total
    account.save(update_fields=["balance", "updated_at"])
    return account


def _allocate(payment, encounter, amount):
    """Spreads a payment over the approved patient charges still owing, oldest first."""
    remaining = amount
    charges = Charge.objects.filter(encounter=encounter, status="APPROVED", amount__gt=0) \
        .order_by("approved_at", "created_at")
    for charge in charges:
        if remaining <= ZERO:
            break
        due = charge.amount - discounts_on(charge) - allocated_to(charge)
        if due <= ZERO:
            continue
        take = min(due, remaining)
        PaymentAllocation.objects.create(payment=payment, charge=charge, amount=take)
        remaining -= take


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
    _allocate(payment, encounter, amount)
    refresh_account(encounter.patient)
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
        encounter=charge.encounter, item_code=charge.item_code, kind="REVERSAL",
        description=f"Reversal of {charge.description}", amount=-amount, reversal_of=charge,
        status="APPROVED", reason=reason, created_by=actor, approved_by=actor, approved_at=timezone.now())
    refresh_account(charge.encounter.patient)
    log_action(actor, "billing.charge_reversed", charge.encounter.patient,
               {"description": f"Reversed KES {amount} of {charge.description}: {reason}"})
    return reversal


@transaction.atomic
def request_refund(actor, encounter, *, amount, method, reason, reference=""):
    """Step 1 of a refund: the billing officer asks. Nothing is paid yet."""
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
    if RefundRequest.objects.filter(encounter=encounter, status__in=["PENDING", "APPROVED"]).exists():
        raise BillingError("A refund for this visit is already waiting. Finish or reject it first.")
    req = RefundRequest.objects.create(encounter=encounter, amount=amount, reason=reason, method=method,
                                       reference=reference.strip().upper(), requested_by=actor)
    log_action(actor, "billing.refund_requested", encounter.patient,
               {"description": f"Refund of KES {amount} by {method} requested: {reason}"})
    return req


@transaction.atomic
def decide_refund(actor, req, approve, note=""):
    """Step 2: the billing lead approves or rejects. The requester cannot decide their own request."""
    require(actor, Cap.BILLING_LEAD)
    req = RefundRequest.objects.select_for_update().get(pk=req.pk)
    if req.status != "PENDING":
        raise BillingError("This refund is not waiting for a decision.")
    if actor.pk == req.requested_by_id and not rules.self_approval_allowed():
        raise BillingError("The person who asked for the refund cannot approve it.")
    req.status = "APPROVED" if approve else "REJECTED"
    req.approved_by, req.decided_at, req.decision_note = actor, timezone.now(), (note or "").strip()
    req.save(update_fields=["status", "approved_by", "decided_at", "decision_note"])
    log_action(actor, "billing.refund_decided", req.encounter.patient,
               {"description": f"Refund of KES {req.amount} {req.get_status_display().lower()}."})
    return req


@transaction.atomic
def confirm_refund(actor, req):
    """Step 3: the payout is confirmed. A different person from the requester and approver does this, unless
    Settings > Maker-checker allows the same person to do all three steps."""
    require(actor, Cap.BILLING_REFUND)
    req = RefundRequest.objects.select_for_update().select_related("encounter").get(pk=req.pk)
    if req.status != "APPROVED":
        raise BillingError("This refund has not been approved, or is already paid.")
    if actor.pk in (req.requested_by_id, req.approved_by_id) and not rules.self_approval_allowed():
        raise BillingError("The payout must be confirmed by a third person, not the requester or the approver.")
    refund = _pay_refund(actor, req.encounter, amount=req.amount, method=req.method,
                         reason=req.reason, reference=req.reference)
    req.status, req.paid_by, req.refund = "PAID", actor, refund
    req.save(update_fields=["status", "paid_by", "refund"])
    return req


@transaction.atomic
def grant_discount(actor, charge, *, amount, reason):
    """A discount on an approved charge. Billing lead only. Reason required. Append-only."""
    require(actor, Cap.BILLING_LEAD)
    amount = _money(amount, "Discount")
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the discount is granted.")
    charge = Charge.objects.select_for_update().get(pk=charge.pk)
    if charge.status != "APPROVED" or charge.amount <= ZERO:
        raise BillingError("A discount can only be given on an approved patient charge.")
    left = charge.amount - discounts_on(charge)
    if amount > left:
        raise BillingError(f"Only KES {left} of this charge can still be discounted.")
    discount = Discount.objects.create(charge=charge, amount=amount, reason=reason, granted_by=actor)
    refresh_account(charge.encounter.patient)
    log_action(actor, "billing.discount_granted", charge.encounter.patient,
               {"description": f"Discount KES {amount} on {charge.description}: {reason}"})
    return discount


def _pay_refund(actor, encounter, *, amount, method, reason, reference=""):
    """The payout itself. Only confirm_refund calls this, after the two-person checks."""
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
    refresh_account(encounter.patient)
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


@transaction.atomic
def unwind_cancelled_visit(actor, encounter, *, reason, method="", reference=""):
    """
    Called when triage cancels a visit. The caller has already checked triage.cancel, so this does not
    check billing capabilities itself. Unapproved charges are voided. Approved charges are reversed in
    full, and the originals stay. Money the patient paid that is still owed back is put into a refund
    request, which a billing lead must approve and a second person must pay out, as usual.
    """
    reason = (reason or "").strip()
    if not reason:
        raise BillingError("Say why the visit is being cancelled.")
    charges = (Charge.objects.select_for_update().filter(encounter=encounter)
               .exclude(status="VOIDED").exclude(kind="REVERSAL").order_by("created_at"))
    for charge in charges:
        if charge.status == "PROVISIONAL":
            charge.status = "VOIDED"
            charge.reason = f"Visit cancelled: {reason}"
            charge.save(update_fields=["status", "reason"])
            continue
        already = _sum(Charge.objects.filter(reversal_of=charge, status="APPROVED"))  # negative amounts
        remaining = charge.amount + already
        if remaining > ZERO:
            Charge.objects.create(
                encounter=encounter, item_code=charge.item_code, kind="REVERSAL",
                description=f"Reversal of {charge.description}", amount=-remaining, reversal_of=charge,
                status="APPROVED", reason=f"Visit cancelled: {reason}", created_by=actor,
                approved_by=actor, approved_at=timezone.now())
    refresh_account(encounter.patient)
    owed = owed_back(encounter)
    refund = None
    if owed > ZERO:
        if method not in dict(Refund.METHOD):
            raise BillingError("Choose cash or M-Pesa to pay back the money on this visit.")
        if method == "MPESA" and not (reference or "").strip():
            raise BillingError("Enter the M-Pesa transaction code.")
        if RefundRequest.objects.filter(encounter=encounter, status__in=["PENDING", "APPROVED"]).exists():
            raise BillingError("A refund for this visit is already waiting. Finish or reject it first.")
        refund = RefundRequest.objects.create(
            encounter=encounter, amount=owed, reason=f"Visit cancelled: {reason}", method=method,
            reference=(reference or "").strip().upper(), requested_by=actor)
        log_action(actor, "billing.refund_requested", encounter.patient,
                   {"description": f"Refund of KES {owed} by {method} requested after cancellation: {reason}"})
    log_action(actor, "billing.visit_unwound", encounter.patient,
               {"description": f"Charges on the cancelled visit voided or reversed: {reason}"})
    return refund
