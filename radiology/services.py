"""
Every radiology rule. Views only call these functions.

Order -> arrived -> performed -> reported -> verified by a DIFFERENT radiologist -> released to the doctor.
An amendment after verification adds a new report version and must be verified again.
A consultation cannot be completed while an imaging order is open (see outstanding()).
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from billing import services as billing
from core.audit import log_action
from patients.services import require
from notifications.services import notify
from rules import Cap, NotifKind, Role

from .models import ImagingOrder, ImagingProcedure, ImagingReport, ImagingStudy

UNREPORTED_HOURS = 4


class RadiologyError(ValidationError):
    """A radiology rule the user must see. Shown as it is."""


def outstanding(encounter):
    return ImagingOrder.objects.filter(encounter=encounter, status__in=ImagingOrder.OPEN_STATES)


def current_report(order):
    return order.reports.order_by("-version").first()


@transaction.atomic
def save_procedure(actor, data, procedure=None):
    require(actor, Cap.RADIOLOGY_CATALOGUE)
    errors = {}
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    modality = (data.get("modality") or "").strip()
    if not code:
        errors["code"] = "Code is required."
    elif ImagingProcedure.objects.filter(code=code).exclude(pk=getattr(procedure, "pk", None)).exists():
        errors["code"] = "Another procedure already uses this code."
    if not name:
        errors["name"] = "Name is required."
    if modality not in dict(ImagingProcedure.MODALITY):
        errors["modality"] = "Choose a modality."
    price = None
    if (data.get("price_item") or "").strip():
        from billing.models import PriceItem
        price = PriceItem.objects.filter(pk=data["price_item"], active=True).first()
        if price is None:
            errors["price_item"] = "Choose an active price, or leave it empty."
    if errors:
        raise ValidationError(errors)
    procedure = procedure or ImagingProcedure()
    procedure.code, procedure.name, procedure.modality = code, name, modality
    procedure.body_part = (data.get("body_part") or "").strip()
    procedure.price_item = price
    procedure.active = bool(data.get("active", True))
    procedure.save()
    log_action(actor, "radiology.procedure_saved", None,
               {"description": f"Saved imaging procedure {code} {name}."})
    return procedure


@transaction.atomic
def order_imaging(actor, encounter, procedure, data):
    require(actor, Cap.RADIOLOGY_ORDER)
    if encounter.status != "OPEN":
        raise RadiologyError("This visit is closed. Imaging cannot be ordered on it.")
    if not procedure.active:
        raise RadiologyError("This procedure is not active in the catalogue.")
    indication = (data.get("indication") or "").strip()
    if not indication:
        raise ValidationError({"indication": "Give the clinical reason for the scan."})
    priority = data.get("priority") or "ROUTINE"
    if priority not in dict(ImagingOrder.PRIORITY):
        raise ValidationError({"priority": "Choose a priority."})
    if procedure.price_item is None or not procedure.price_item.active:
        raise RadiologyError("This procedure has no price yet. Link a price in the imaging catalogue first.")
    charge = billing.create_service_charge(actor, encounter, price_item=procedure.price_item,
                                           description=f"Imaging: {procedure.name}")
    order = ImagingOrder.objects.create(
        encounter=encounter, procedure=procedure, charge=charge, priority=priority, indication=indication[:2000],
        body_side=(data.get("body_side") or "").strip()[:40], ordered_by=actor)
    log_action(actor, "radiology.ordered", encounter.patient,
               {"description": f"Ordered {procedure.name} ({priority}) for {encounter.patient.hospital_number}."})
    return order


def _advance(actor, order, cap, expect, new):
    require(actor, cap)
    if order.status != expect:
        raise RadiologyError("This order is not at the step for this action.")
    order.status = new
    return order


@transaction.atomic
def arrive(actor, order):
    require(actor, Cap.RADIOLOGY_PERFORM)
    if not billing.may_release_care(order.encounter) and order.credit_approved_at is None:
        raise RadiologyError("This visit has an unpaid balance or charges waiting for billing approval. Take "
                             "payment, or approve credit with a reason, before the patient is scanned.")
    _advance(actor, order, Cap.RADIOLOGY_PERFORM, "ORDERED", "ARRIVED")
    order.arrived_at = timezone.now()
    order.save(update_fields=["status", "arrived_at"])
    log_action(actor, "radiology.arrived", order.encounter.patient,
               {"description": f"Patient arrived for {order.procedure.name}."})
    return order


@transaction.atomic
def perform(actor, order):
    _advance(actor, order, Cap.RADIOLOGY_PERFORM, "ARRIVED", "PERFORMED")
    order.performed_by, order.performed_at = actor, timezone.now()
    order.save(update_fields=["status", "performed_by", "performed_at"])
    log_action(actor, "radiology.performed", order.encounter.patient,
               {"description": f"{order.procedure.name} performed."})
    return order


@transaction.atomic
def report(actor, order, data):
    require(actor, Cap.RADIOLOGY_REPORT)
    if order.status != "PERFORMED":
        raise RadiologyError("The study must be performed before it can be reported.")
    findings = (data.get("findings") or "").strip()
    impression = (data.get("impression") or "").strip()
    errors = {}
    if not findings:
        errors["findings"] = "Findings are required."
    if not impression:
        errors["impression"] = "Impression is required."
    if errors:
        raise ValidationError(errors)
    ImagingReport.objects.create(order=order, version=1, findings=findings, impression=impression,
                                 critical=data.get("critical") in (True, "on", "1", "true"), reported_by=actor)
    order.status = "REPORTED"
    order.save(update_fields=["status"])
    log_action(actor, "radiology.reported", order.encounter.patient,
               {"description": f"Report written for {order.procedure.name}."})
    return order


@transaction.atomic
def verify(actor, order, reason=""):
    """A different radiologist verifies. If the same radiologist is the only one on duty, they may verify
    their own report only with a stated reason; the report is then marked self-verified for audit."""
    require(actor, Cap.RADIOLOGY_VERIFY)
    if order.status != "REPORTED":
        raise RadiologyError("Only a reported study can be verified.")
    latest = current_report(order)
    self_verified = latest.reported_by_id == actor.pk
    reason = (reason or "").strip()
    if self_verified and not reason:
        raise RadiologyError("You wrote this report. To verify it yourself, give the reason no other radiologist is available.")
    latest.verified_by, latest.verified_at = actor, timezone.now()
    latest.self_verified, latest.verify_reason = self_verified, reason[:500]
    latest.save(update_fields=["verified_by", "verified_at", "self_verified", "verify_reason"])
    order.status = "VERIFIED"
    order.save(update_fields=["status"])
    log_action(actor, "radiology.verified", order.encounter.patient,
               {"description": f"Verified report for {order.procedure.name}."
                               + (f" Self-verified: {reason}" if self_verified else "")})
    return order


@transaction.atomic
def release(actor, order):
    require(actor, Cap.RADIOLOGY_VERIFY)
    _advance(actor, order, Cap.RADIOLOGY_VERIFY, "VERIFIED", "RELEASED")
    order.released_at = timezone.now()
    order.save(update_fields=["status", "released_at"])
    log_action(actor, "radiology.released", order.encounter.patient,
               {"description": f"Released {order.procedure.name} report to the doctor."})
    report = current_report(order)
    if report and report.critical:
        notify([order.ordered_by], NotifKind.CRITICAL_RESULT,
               f"Critical imaging report: {order.procedure.name} for "
               f"{order.encounter.patient.hospital_number}. Acknowledge it.")
    return order


@transaction.atomic
def amend(actor, order, data):
    require(actor, Cap.RADIOLOGY_REPORT)
    if order.status not in ("VERIFIED", "RELEASED"):
        raise RadiologyError("Only a verified or released report can be amended.")
    reason = (data.get("reason") or "").strip()
    findings = (data.get("findings") or "").strip()
    impression = (data.get("impression") or "").strip()
    errors = {}
    if not reason:
        errors["reason"] = "Say why the report is amended."
    if not findings or not impression:
        errors["findings"] = "Findings and impression are required."
    if errors:
        raise ValidationError(errors)
    latest = current_report(order)
    ImagingReport.objects.create(
        order=order, version=latest.version + 1, findings=findings, impression=impression,
        critical=data.get("critical") in (True, "on", "1", "true"), amend_reason=reason, reported_by=actor)
    order.status, order.released_at = "REPORTED", None
    order.save(update_fields=["status", "released_at"])
    log_action(actor, "radiology.amended", order.encounter.patient,
               {"description": f"Amended report for {order.procedure.name}: {reason}"})
    return order


def radiologists_on_duty():
    """Radiologists clocked in right now. Used for the unreported-scan alert."""
    from clocking.models import ShiftSession
    seen, users = set(), []
    for session in (ShiftSession.objects.filter(status="OPEN", role=Role.RADIOLOGIST)
                    .select_related("staff__user").order_by("started_at")):
        if session.staff.user_id not in seen:
            seen.add(session.staff.user_id)
            users.append(session.staff.user)
    return users


@transaction.atomic
def approve_credit(actor, order, reason):
    """Billing lets a scan go ahead before payment. The reason is kept on the order."""
    require(actor, Cap.BILLING_CREDIT)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why credit is given for this scan."})
    if order.status == "CANCELLED":
        raise RadiologyError("This order was cancelled.")
    order.credit_reason = reason[:300]
    order.credit_approved_by = actor
    order.credit_approved_at = timezone.now()
    order.save(update_fields=["credit_reason", "credit_approved_by", "credit_approved_at"])
    log_action(actor, "radiology.credit_approved", order.encounter.patient,
               {"description": f"Credit approved for {order.procedure.name}: {reason}"})
    return order


@transaction.atomic
def cancel_order(actor, order, reason):
    """Cancels a scan that has not been performed. A reason is required. Approved charges must be reversed in billing."""
    require(actor, Cap.RADIOLOGY_ORDER)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the scan is cancelled."})
    if order.status not in ("ORDERED", "ARRIVED"):
        raise RadiologyError("Only scans that have not been performed can be cancelled.")
    if order.charge_id:
        order.charge.refresh_from_db(fields=["status"])  # the caller may hold a copy from before approval
    if order.charge_id and order.charge.status == "APPROVED":
        raise RadiologyError("The charge for this scan is already approved. Reverse it in billing first.")
    order.status = "CANCELLED"
    order.cancel_reason = reason[:300]
    order.cancelled_by = actor
    order.cancelled_at = timezone.now()
    order.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at"])
    log_action(actor, "radiology.cancelled", order.encounter.patient,
               {"description": f"{order.procedure.name} cancelled: {reason}"})
    return order


@transaction.atomic
def add_study(actor, order, dicom_reference=""):
    """Records that images were taken, with a link or study UID to the imaging system. The images are not stored here."""
    require(actor, Cap.RADIOLOGY_PERFORM)
    if order.status not in ("ARRIVED", "PERFORMED", "REPORTED", "VERIFIED", "RELEASED"):
        raise RadiologyError("The scan has not started yet.")
    ref = (dicom_reference or "").strip()
    if len(ref) > 300 or any(ch.isspace() for ch in ref):
        raise ValidationError({"dicom_reference": "Enter the link or study UID with no spaces (300 characters at most)."})
    study = ImagingStudy.objects.create(order=order, modality=order.procedure.modality, dicom_reference=ref,
                                        recorded_by=actor)
    log_action(actor, "radiology.study_recorded", order.encounter.patient,
               {"description": f"Study recorded for {order.procedure.name}."})
    return study


def unreported_alerts(now=None):
    """Tells radiologists on duty once for each performed scan with no report after 4 hours. Returns how many."""
    from datetime import timedelta
    now = now or timezone.now()
    cutoff = now - timedelta(hours=UNREPORTED_HOURS)
    due = ImagingOrder.objects.filter(status="PERFORMED", performed_at__lte=cutoff, unreported_alerted_at__isnull=True)
    recipients = radiologists_on_duty()
    sent = 0
    for order in due:
        if recipients:
            notify(recipients, kind=NotifKind.UNREPORTED_SCAN,
                   message=f"{order.procedure.name} for {order.encounter.patient.hospital_number} has no report after {UNREPORTED_HOURS} hours.")
        order.unreported_alerted_at = now
        order.save(update_fields=["unreported_alerted_at"])
        sent += 1
    return sent

