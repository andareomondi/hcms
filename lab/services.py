"""
Every laboratory rule. Views only call these functions.

Flow of one test: ordered by the doctor (charge created, provisional) -> collected -> received at the lab ->
result entered -> verified by a DIFFERENT person -> released. Only released results reach the doctor.
An amendment after release adds a new version and the result must be verified and released again.
A consultation cannot be completed while any order is still open (see outstanding()).
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from billing import services as billing
from core.audit import log_action
from patients.services import require
from notifications.services import notify
from rules import Cap, NotifKind

from .models import LabOrder, LabPanel, LabResult, TestCatalogue

MAX_ABS = Decimal("999999999")


class LabError(ValidationError):
    """A laboratory rule the user must see. Shown as it is."""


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
    if not code:
        errors["code"] = "Code is required."
    elif TestCatalogue.objects.filter(code=code).exclude(pk=getattr(test, "pk", None)).exists():
        errors["code"] = "Another test already uses this code."
    if not name:
        errors["name"] = "Name is required."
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
    price_id = (data.get("price_item") or "").strip()
    price = None
    if price_id:
        from billing.models import PriceItem
        price = PriceItem.objects.filter(pk=price_id, active=True).first()
        if price is None:
            errors["price_item"] = "Choose an active price, or leave it empty."
    if errors:
        raise ValidationError(errors)
    if test is None:
        test = TestCatalogue()
    test.code, test.name = code, name
    test.specimen = (data.get("specimen") or "").strip()
    test.unit = (data.get("unit") or "").strip()
    test.ref_low, test.ref_high = lo, hi
    test.critical_low, test.critical_high = clo, chi
    test.price_item = price
    test.active = bool(data.get("active", True))
    test.save()
    log_action(actor, "lab.test_saved", None, {"description": f"Saved lab test {code} {name}."})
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
    if test.price_item is None or not test.price_item.active:
        raise LabError("This test has no price yet. Ask the catalogue holder to link a price first.")
    charge = billing.create_service_charge(actor, encounter, price_item=test.price_item,
                                           description=f"Lab: {test.name}")
    order = LabOrder.objects.create(encounter=encounter, test=test, charge=charge, ordered_by=actor,
                                    indication=indication[:500])
    log_action(actor, "lab.ordered", encounter.patient,
               {"description": f"Ordered {test.name} for {encounter.patient.hospital_number}."})
    return order


# ---------------------------------------------------------------------------
# Lab steps
# ---------------------------------------------------------------------------

def _advance(actor, order, cap, expect, new, stamp):
    require(actor, cap)
    if order.status != expect:
        raise LabError("This order is not at the step for this action.")
    order.status = new
    setattr(order, f"{stamp}_by", actor)
    setattr(order, f"{stamp}_at", timezone.now())
    order.save(update_fields=["status", f"{stamp}_by", f"{stamp}_at"])
    log_action(actor, f"lab.{stamp}", order.encounter.patient,
               {"description": f"{order.test.name} {stamp} for {order.encounter.patient.hospital_number}."})
    return order


def collect(actor, order):
    require(actor, Cap.LAB_COLLECT)
    if order.status == "ORDERED" and not billing.may_release_care(order.encounter):
        raise LabError("This visit has an unpaid balance or charges waiting for billing approval. "
                       "Settle it before the sample is collected.")
    return _advance(actor, order, Cap.LAB_COLLECT, "ORDERED", "COLLECTED", "collected")


def receive(actor, order):
    return _advance(actor, order, Cap.LAB_RECEIVE, "COLLECTED", "RECEIVED", "received")


@transaction.atomic
def enter_result(actor, order, value_text):
    require(actor, Cap.LAB_ENTER_RESULT)
    if order.status != "RECEIVED":
        raise LabError("Receive the specimen before entering a result.")
    value_text = (value_text or "").strip()
    if not value_text:
        raise ValidationError({"value": "Enter the result."})
    if len(value_text) > 255:
        raise ValidationError({"value": "Result is too long (255 characters at most)."})
    number = _number(value_text)
    LabResult.objects.create(order=order, version=1, value_text=value_text, value_number=number,
                             flag=compute_flag(order.test, number, order.encounter.patient), entered_by=actor)
    order.status = "RESULTED"
    order.save(update_fields=["status"])
    log_action(actor, "lab.result_entered", order.encounter.patient,
               {"description": f"Result entered for {order.test.name}."})
    return order


@transaction.atomic
def verify(actor, order):
    require(actor, Cap.LAB_VERIFY)
    if order.status != "RESULTED":
        raise LabError("Only a result that has been entered can be verified.")
    result = current_result(order)
    if result.entered_by_id == actor.pk:
        raise LabError("A different person must verify this result.")
    result.verified_by, result.verified_at = actor, timezone.now()
    result.save(update_fields=["verified_by", "verified_at"])
    order.status = "VERIFIED"
    order.save(update_fields=["status"])
    log_action(actor, "lab.verified", order.encounter.patient,
               {"description": f"Verified {order.test.name}."})
    return order


def release(actor, order):
    order = _advance(actor, order, Cap.LAB_VERIFY, "VERIFIED", "RELEASED", "released")
    result = current_result(order)
    if result and result.flag in ("CRITICAL_LOW", "CRITICAL_HIGH"):
        notify([order.ordered_by], NotifKind.CRITICAL_RESULT,
               f"Critical {result.get_flag_display().lower()} result: {order.test.name} for "
               f"{order.encounter.patient.hospital_number}. Acknowledge it.")
    return order


@transaction.atomic
def amend(actor, order, value_text, reason):
    """Adds a new version after release. The earlier versions stay on record."""
    require(actor, Cap.LAB_AMEND)
    if order.status not in ("VERIFIED", "RELEASED"):
        raise LabError("Only a verified or released result can be amended.")
    reason = (reason or "").strip()
    value_text = (value_text or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the result is amended."})
    if not value_text:
        raise ValidationError({"value": "Enter the corrected result."})
    latest = current_result(order)
    number = _number(value_text)
    LabResult.objects.create(order=order, version=latest.version + 1, value_text=value_text,
                             value_number=number, flag=compute_flag(order.test, number, order.encounter.patient),
                             amend_reason=reason, entered_by=actor)
    order.status, order.released_by, order.released_at = "RESULTED", None, None
    order.save(update_fields=["status", "released_by", "released_at"])
    log_action(actor, "lab.amended", order.encounter.patient,
               {"description": f"Amended {order.test.name}: {reason}"})
    return order


@transaction.atomic
def order_panel(actor, encounter, panel, indication=""):
    """Orders every active test in the panel. The panel is billed once, on the first order."""
    require(actor, Cap.LAB_ORDER)
    if encounter.status != "OPEN":
        raise LabError("This visit is closed. Tests cannot be ordered on it.")
    if not panel.active:
        raise LabError("This panel is not active.")
    if panel.price_item is None or not panel.price_item.active:
        raise LabError("This panel has no price yet. Link a price in the catalogue first.")
    tests = list(panel.tests.filter(active=True).order_by("name"))
    if not tests:
        raise LabError("This panel has no active tests.")
    charge = billing.create_service_charge(actor, encounter, price_item=panel.price_item,
                                           description=f"Lab panel: {panel.name}")
    orders = []
    for index, test in enumerate(tests):
        orders.append(LabOrder.objects.create(encounter=encounter, test=test, panel=panel, indication=indication[:500],
                                              charge=charge if index == 0 else None, ordered_by=actor))
    log_action(actor, "lab.panel_ordered", encounter.patient,
               {"description": f"Ordered panel {panel.name} ({len(tests)} tests) for {encounter.patient.hospital_number}."})
    return orders
