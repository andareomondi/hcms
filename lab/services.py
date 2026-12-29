"""
Every laboratory rule. Views only call these functions.

Flow of one test: ordered by the doctor (charge created, provisional) -> collected -> received at the lab ->
result entered -> written report (at least REPORT_MIN_CHARS) -> verified by a DIFFERENT person -> released.
Only released results reach the doctor. An amendment after release adds a new version (the earlier versions
stay on record), and the corrected result must be verified and released again.
A test can be cancelled only before collection; a paid or approved charge is not voided here.
A consultation cannot be completed while any order is still open (see outstanding()).
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from access.audit_actions import AuditAction
from billing import services as billing
from billing.services import BillingError
from core.audit import log_action
from notifications.services import notify
from patients.services import require
from rules import Cap, NotifKind
from staff.permissions import has_capability

from .models import LabOrder, LabResult, TestCatalogue

MAX_ABS = Decimal("999999999")
REPORT_MIN_CHARS = 100
CRITICAL_FLAGS = ("CRITICAL_LOW", "CRITICAL_HIGH")


class LabError(ValidationError):
    """A laboratory rule the user must see. Shown as it is."""


def _lock(order):
    """Locks the order's row for the current transaction, then reloads the caller's own copy, so the caller
    always works on the current state and one step can follow another on the same object.
    Must be called inside a transaction."""
    list(LabOrder.objects.select_for_update().filter(pk=order.pk).values_list("pk", flat=True))
    order.refresh_from_db()
    return order


def second_verifier_required():
    """Settings: whether a lab result must be verified by someone other than the person who entered it."""
    import rules
    return rules.current_section("VERIFICATION")["lab_second_verifier"]


def outstanding(encounter):
    """Orders that must be released before the visit can be completed."""
    return LabOrder.objects.filter(encounter=encounter, status__in=LabOrder.OPEN_STATES)


def current_result(order):
    return order.results.order_by("-version").first()


def reference_range_for(test, patient):
    """The sex and age band that applies to this patient, or None when the test's own limits apply."""
    from patients.services import current_profile
    if patient is None or test.pk is None:
        return None
    profile = current_profile(patient)
    if profile is None or profile.date_of_birth is None:
        return None
    today = timezone.localdate()
    dob = profile.date_of_birth
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    for band in test.reference_ranges.all():
        if band.sex in ("ANY", profile.sex) and band.age_min_years <= age <= band.age_max_years:
            return band
    return None


def compute_flag(test, number, patient=None):
    """Flags come only from the limits configured on the test, or on the matching sex and age band."""
    if number is None:
        return "NONE"
    band = reference_range_for(test, patient)
    source = band or test
    if source.critical_low is not None and number < source.critical_low:
        return "CRITICAL_LOW"
    if source.critical_high is not None and number > source.critical_high:
        return "CRITICAL_HIGH"
    if source.ref_low is None and source.ref_high is None:
        return "NONE"
    if source.ref_low is not None and number < source.ref_low:
        return "LOW"
    if source.ref_high is not None and number > source.ref_high:
        return "HIGH"
    return "NORMAL"


def compute_text_flag(test, value):
    """Positive/negative tests flag their own answer. Free text is abnormal only when it differs from the
    configured reference text. A test with no reference text is never flagged."""
    if test.result_type == "POSITIVE_NEGATIVE":
        return value.upper()
    if not test.reference_text.strip():
        return "NONE"
    return "NORMAL" if value.strip().lower() == test.reference_text.strip().lower() else "ABNORMAL"


def _number(text):
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or abs(value) > MAX_ABS:
        return None
    return value


def _decimal_field(data, key, label, errors):
    raw = (data.get(key) or "").strip() if data.get(key) is not None else ""
    if raw == "":
        return None
    value = _number(raw)
    if value is None:
        errors[key] = f"{label} must be a number."
    return value


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

@transaction.atomic
def save_test(actor, data, test=None):
    """Creates or updates a test. Changing limits does not change flags already recorded on results."""
    require(actor, Cap.LAB_CATALOGUE)
    errors = {}
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    result_type = (data.get("result_type") or "NUMERIC").strip().upper()
    if not code:
        errors["code"] = "Code is required."
    elif TestCatalogue.objects.filter(code=code).exclude(pk=getattr(test, "pk", None)).exists():
        errors["code"] = "Another test already uses this code."
    if not name:
        errors["name"] = "Name is required."
    if result_type not in dict(TestCatalogue.RESULT_TYPES):
        errors["result_type"] = "Choose how the result is recorded."
    limits = {key: _decimal_field(data, key, label, errors) for key, label in [
        ("ref_low", "Reference low"), ("ref_high", "Reference high"),
        ("critical_low", "Critical low"), ("critical_high", "Critical high")]}
    lo, hi = limits["ref_low"], limits["ref_high"]
    if lo is not None and hi is not None and lo > hi:
        errors["ref_high"] = "Reference high must be at least the reference low."
    clo, chi = limits["critical_low"], limits["critical_high"]
    if clo is not None and lo is not None and clo > lo:
        errors["critical_low"] = "Critical low must not be above the reference low."
    if chi is not None and hi is not None and chi < hi:
        errors["critical_high"] = "Critical high must not be below the reference high."
    if test is None:
        test = TestCatalogue()
    try:
        billing.apply_price(actor, test, data.get("price"), data.get("price_reason"))
    except BillingError as exc:
        errors["price"] = exc.messages[0]
    if errors:
        raise ValidationError(errors)
    test.code, test.name = code, name
    test.specimen = (data.get("specimen") or "").strip()
    test.unit = (data.get("unit") or "").strip()
    test.result_type = result_type
    test.reference_text = (data.get("reference_text") or "").strip()[:120]
    test.ref_low, test.ref_high = lo, hi
    test.critical_low, test.critical_high = clo, chi
    test.active = bool(data.get("active", True))
    test.save()
    log_action(actor, AuditAction.LAB_TEST_SAVED, None,
               {"description": f"Saved lab test {code} {name}."})
    return test


# ---------------------------------------------------------------------------
# Ordering (doctor, during a consultation)
# ---------------------------------------------------------------------------

@transaction.atomic
def order_test(actor, encounter, test, indication=""):
    require(actor, Cap.LAB_ORDER)
    if encounter.status != "OPEN":
        raise LabError("This visit is closed. Tests cannot be ordered on it.")
    if not test.active:
        raise LabError("This test is not active in the catalogue.")
    if test.price is None:
        raise LabError("This test has no price yet. Ask the catalogue holder to set a price first.")
    charge = billing.create_service_charge(actor, encounter, price=test.price, item_code=test.code,
                                           description=f"Lab: {test.name}")
    order = LabOrder.objects.create(encounter=encounter, test=test, charge=charge, ordered_by=actor,
                                    indication=indication[:500])
    log_action(actor, AuditAction.LAB_TEST_ORDERED, encounter.patient,
               {"description": f"Ordered {test.name} for {encounter.patient.hospital_number}."})
    return order


# ---------------------------------------------------------------------------
# Lab steps
# ---------------------------------------------------------------------------

def _advance(actor, order, cap, expect, new, stamp, audit, **extra):
    require(actor, cap)
    order = _lock(order)
    if order.status != expect:
        raise LabError("This order is not at the step for this action.")
    order.status = new
    setattr(order, f"{stamp}_by", actor)
    setattr(order, f"{stamp}_at", timezone.now())
    for field, value in extra.items():
        setattr(order, field, value)
    order.save(update_fields=["status", f"{stamp}_by", f"{stamp}_at", *extra])
    log_action(actor, audit, order.encounter.patient,
               {"description": f"{order.test.name} {stamp} for {order.encounter.patient.hospital_number}."})
    return order


@transaction.atomic
def collect(actor, order):
    require(actor, Cap.LAB_COLLECT)
    if order.status == "ORDERED" and not billing.may_release_care(order.encounter):
        raise LabError("This visit has an unpaid balance or charges waiting for billing approval. "
                       "Settle it before the sample is collected.")
    return _advance(actor, order, Cap.LAB_COLLECT, "ORDERED", "COLLECTED", "collected",
                    AuditAction.LAB_SPECIMEN_COLLECTED)


def _clean_barcode(order, barcode):
    barcode = (barcode or "").strip().upper()
    if not barcode:
        return None
    if len(barcode) > 64:
        raise ValidationError({"barcode": "The sample barcode is at most 64 characters."})
    if LabOrder.objects.filter(sample_barcode=barcode).exclude(pk=order.pk).exists():
        raise ValidationError({"barcode": "This sample barcode is already used on another test."})
    return barcode


@transaction.atomic
def receive(actor, order, barcode=""):
    """The lab receives the specimen. The barcode is optional, as in v1, and must be unique when given."""
    require(actor, Cap.LAB_RECEIVE)
    order = _lock(order)
    extra = {}
    clean = _clean_barcode(order, barcode)
    if clean:
        extra["sample_barcode"] = clean
    return _advance(actor, order, Cap.LAB_RECEIVE, "COLLECTED", "RECEIVED", "received",
                    AuditAction.LAB_SPECIMEN_RECEIVED, **extra)


@transaction.atomic
def enter_result(actor, order, value_text):
    require(actor, Cap.LAB_ENTER_RESULT)
    order = _lock(order)
    if order.status != "RECEIVED":
        raise LabError("Receive the specimen before entering a result.")
    test = order.test
    value_text = (value_text or "").strip()
    if not value_text:
        raise ValidationError({"value": "Enter the result."})
    if len(value_text) > 255:
        raise ValidationError({"value": "Result is too long (255 characters at most)."})
    if test.result_type == "NUMERIC":
        number = _number(value_text)
        if number is None:
            raise ValidationError({"value": f"{test.name}: enter a number."})
        flag = compute_flag(test, number, order.encounter.patient)
    elif test.result_type == "POSITIVE_NEGATIVE":
        if value_text.upper() not in ("POSITIVE", "NEGATIVE"):
            raise ValidationError({"value": f"{test.name}: choose Positive or Negative."})
        number, value_text = None, value_text.upper()
        flag = compute_text_flag(test, value_text)
    else:
        number = None
        flag = compute_text_flag(test, value_text)
    LabResult.objects.create(order=order, version=1, value_text=value_text, value_number=number,
                             flag=flag, entered_by=actor)
    order.status = "RESULTED"
    order.save(update_fields=["status"])
    log_action(actor, AuditAction.LAB_RESULT_ENTERED, order.encounter.patient,
               {"description": f"Result entered for {test.name}."})
    if flag in CRITICAL_FLAGS:
        # v1 notifies the ordering doctor at once, before verification, so the result is not held back.
        notify([order.ordered_by], NotifKind.CRITICAL_RESULT,
               f"Critical {dict(LabResult.FLAG)[flag].lower()} result: {test.name} for "
               f"{order.encounter.patient.hospital_number}. Acknowledge it.")
    return order


@transaction.atomic
def submit_report(actor, order, text):
    """Written interpretation, required before verification. Refused once the result is verified."""
    require(actor, Cap.LAB_ENTER_RESULT)
    order = _lock(order)
    if order.status != "RESULTED":
        raise LabError("Enter the result before writing the report.")
    text = (text or "").strip()
    if len(text) < REPORT_MIN_CHARS:
        raise ValidationError({"report": f"The report must be at least {REPORT_MIN_CHARS} characters. "
                                         f"It is {len(text)} now."})
    order.report, order.report_by, order.report_at = text, actor, timezone.now()
    order.save(update_fields=["report", "report_by", "report_at"])
    log_action(actor, AuditAction.LAB_REPORT_SUBMITTED, order.encounter.patient,
               {"description": f"Report written for {order.test.name}."})
    return order


@transaction.atomic
def verify(actor, order):
    require(actor, Cap.LAB_VERIFY)
    order = _lock(order)
    if order.status != "RESULTED":
        raise LabError("Only a result that has been entered can be verified.")
    if len(order.report.strip()) < REPORT_MIN_CHARS:
        raise LabError("The written report is needed before verification.")
    result = current_result(order)
    if second_verifier_required() and actor.pk in (result.entered_by_id, order.report_by_id):
        raise LabError("A different person must verify this result. You entered the result or wrote the report.")
    result.verified_by, result.verified_at = actor, timezone.now()
    result.save(update_fields=["verified_by", "verified_at"])
    order.status = "VERIFIED"
    order.save(update_fields=["status"])
    log_action(actor, AuditAction.LAB_RESULT_VERIFIED, order.encounter.patient,
               {"description": f"Verified {order.test.name}."})
    return order


@transaction.atomic
def release(actor, order):
    order = _advance(actor, order, Cap.LAB_VERIFY, "VERIFIED", "RELEASED", "released",
                     AuditAction.LAB_RESULT_RELEASED)
    notify([order.ordered_by], NotifKind.RESULT_RELEASED,
           f"Lab result released: {order.test.name} for {order.encounter.patient.hospital_number}. "
           "Review it from the visit.")
    from triage.services import results_returned
    results_returned(actor, order.encounter)
    return order


@transaction.atomic
def amend(actor, order, value_text, reason):
    """Adds a new version after release. The earlier versions stay on record. The person who entered the
    result being corrected cannot make the correction; the corrected version needs verifying again."""
    require(actor, Cap.LAB_AMEND)
    order = _lock(order)
    if order.status not in ("VERIFIED", "RELEASED"):
        raise LabError("Only a verified or released result can be amended.")
    reason = (reason or "").strip()
    value_text = (value_text or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the result is amended."})
    if not value_text:
        raise ValidationError({"value": "Enter the corrected result."})
    latest = current_result(order)
    if second_verifier_required() and latest.entered_by_id == actor.pk:
        raise LabError("The person who entered this result cannot amend it. A different person must correct it.")
    test = order.test
    if test.result_type == "NUMERIC":
        number = _number(value_text)
        if number is None:
            raise ValidationError({"value": f"{test.name}: enter a number."})
        flag = compute_flag(test, number, order.encounter.patient)
    elif test.result_type == "POSITIVE_NEGATIVE":
        if value_text.upper() not in ("POSITIVE", "NEGATIVE"):
            raise ValidationError({"value": f"{test.name}: choose Positive or Negative."})
        number, value_text = None, value_text.upper()
        flag = compute_text_flag(test, value_text)
    else:
        number = None
        flag = compute_text_flag(test, value_text)
    LabResult.objects.create(order=order, version=latest.version + 1, value_text=value_text,
                             value_number=number, flag=flag, amend_reason=reason, entered_by=actor)
    order.status, order.released_by, order.released_at = "RESULTED", None, None
    order.save(update_fields=["status", "released_by", "released_at"])
    log_action(actor, AuditAction.LAB_RESULT_AMENDED, order.encounter.patient,
               {"description": f"Amended {test.name}: {reason}"})
    notify([order.ordered_by], NotifKind.RESULT_CORRECTED,
           f"Lab result corrected: {test.name} for {order.encounter.patient.hospital_number}. "
           "It must be verified and released again.")
    return order


@transaction.atomic
def cancel(actor, order, reason):
    """Cancels a test that has not been collected. Only the ordering doctor or lab staff may cancel.
    A paid or approved charge is not touched here: billing must void it first."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Give a reason for cancelling the test."})
    order = _lock(order)
    is_orderer = actor.pk == order.ordered_by_id and has_capability(actor, Cap.LAB_ORDER)
    if not is_orderer:
        require(actor, Cap.LAB_ENTER_RESULT)
    if order.status != "ORDERED":
        raise LabError("Only a test that has not been collected can be cancelled.")
    if order.panel_id and order.charge_id:
        siblings = LabOrder.objects.filter(encounter=order.encounter, panel_id=order.panel_id) \
            .exclude(pk=order.pk).exclude(status="CANCELLED")
        if siblings.exists():
            raise LabError("This test carries the charge for its panel. Cancel the other panel tests first.")
    if order.charge_id:
        charge = order.charge
        if billing.allocated_to(charge) > 0:
            raise LabError("This test has been paid for. Refund it through billing before cancelling.")
        if charge.status == "PROVISIONAL":
            # Voiding money is billing's authority. Lab and doctors cannot void a charge themselves.
            if not has_capability(actor, Cap.BILLING_POST):
                raise LabError("Billing must void this test's charge before it is cancelled. Ask billing to do so.")
            billing.void_charge(actor, charge, reason)
        elif charge.status != "VOIDED":
            raise LabError("This charge is already approved. Billing must reverse it before the test is cancelled.")
    order.status = "CANCELLED"
    order.cancel_reason, order.cancelled_by, order.cancelled_at = reason, actor, timezone.now()
    order.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])
    log_action(actor, AuditAction.LAB_TEST_CANCELLED, order.encounter.patient,
               {"description": f"Cancelled {order.test.name}: {reason}"})
    from triage.services import results_returned
    results_returned(actor, order.encounter)
    return order


@transaction.atomic
def order_panel(actor, encounter, panel, indication=""):
    """Orders every active test in the panel. The panel is billed once, on the first order."""
    require(actor, Cap.LAB_ORDER)
    if encounter.status != "OPEN":
        raise LabError("This visit is closed. Tests cannot be ordered on it.")
    if not panel.active:
        raise LabError("This panel is not active.")
    if panel.price is None:
        raise LabError("This panel has no price yet. Set a price in the catalogue first.")
    tests = list(panel.tests.filter(active=True).order_by("name"))
    if not tests:
        raise LabError("This panel has no active tests.")
    charge = billing.create_service_charge(actor, encounter, price=panel.price, item_code=panel.code,
                                           description=f"Lab panel: {panel.name}")
    orders = []
    for index, test in enumerate(tests):
        orders.append(LabOrder.objects.create(encounter=encounter, test=test, panel=panel, indication=indication[:500],
                                              charge=charge if index == 0 else None, ordered_by=actor))
    log_action(actor, AuditAction.LAB_PANEL_ORDERED, encounter.patient,
               {"description": f"Ordered panel {panel.name} ({len(tests)} tests) for {encounter.patient.hospital_number}."})
    return orders
