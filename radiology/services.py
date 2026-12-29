"""
Every radiology rule. Views only call these functions.

Order -> arrived -> performed -> reported -> verified by a DIFFERENT radiologist -> released to the doctor.
An amendment after verification adds a new report version and must be verified again.
A consultation cannot be completed while an imaging order is open (see outstanding()).
"""
import hashlib
import io
import os

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image

from access.audit_actions import AuditAction
from billing import services as billing
from billing.services import BillingError
from core.audit import log_action
from patients.services import require
from notifications.services import notify
from rules import Cap, NotifKind, Role
from staff.permissions import has_capability

from .models import ImagingOrder, ImagingProcedure, ImagingReport, ImagingStudy

UNREPORTED_HOURS = 4
# The largest scan file one upload may be. Larger files are refused before anything is stored.
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
# Who may look at scan files. The same radiology roles that work the worklist.
VIEW_CAPS = (Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_VERIFY)
DICOM_PREAMBLE_OFFSET = 128
PREVIEW_MAX_PIXELS = 2048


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
    target = ImagingProcedure() if procedure is None else procedure
    try:
        billing.apply_price(actor, target, data.get("price"), data.get("price_reason"))
    except BillingError as exc:
        errors["price"] = exc.messages[0]
    if errors:
        raise ValidationError(errors)
    procedure = target
    procedure.code, procedure.name, procedure.modality = code, name, modality
    procedure.body_part = (data.get("body_part") or "").strip()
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
    if procedure.price is None:
        raise RadiologyError("This procedure has no price yet. Set a price in the imaging catalogue first.")
    charge = billing.create_service_charge(actor, encounter, price=procedure.price, item_code=procedure.code,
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


def _sniff(handle):
    """The kind of scan file from its first bytes: PDF, PNG, JPEG or DICOM. None when it matches none of them."""
    handle.seek(0)
    head = handle.read(DICOM_PREAMBLE_OFFSET + 4)
    handle.seek(0)
    if head.startswith(b"%PDF"):
        return "PDF"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if head.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if head[DICOM_PREAMBLE_OFFSET:DICOM_PREAMBLE_OFFSET + 4] == b"DICM":
        return "DICOM"
    return None


def _is_image(handle, kind):
    """Pillow must open the file and agree it is the claimed format."""
    handle.seek(0)
    try:
        with Image.open(handle) as image:
            image.verify()
            fmt = image.format
    except Exception:  # Pillow raises several types for a damaged image; all mean it is refused
        return False
    finally:
        handle.seek(0)
    return fmt == kind


def check_upload(upload):
    """Validates a scan upload without storing it. Returns (kind, sha256 hex).

    Limits: at most MAX_UPLOAD_BYTES (500 MB). Allowed: DICOM (the bytes DICM at offset 128), PDF (starts with
    %PDF), PNG or JPEG (verified with Pillow). Anything else raises RadiologyError. The SHA-256 is computed
    while streaming the file in chunks, so large files are never held in memory.
    """
    if upload.size == 0:
        raise RadiologyError("The file is empty.")
    if upload.size > MAX_UPLOAD_BYTES:
        raise RadiologyError(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    kind = _sniff(upload)
    if kind is None or (kind in ("PNG", "JPEG") and not _is_image(upload, kind)):
        raise RadiologyError("Upload a DICOM file, a PDF, a PNG or a JPEG.")
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    upload.seek(0)
    return kind, digest.hexdigest()


def _store_upload(actor, order, upload, kind, digest, dicom_reference=""):
    """Stores the file as a new study row. Nothing is overwritten: each upload gets its own row and file."""
    study = ImagingStudy(order=order, modality=order.procedure.modality, file_sha256=digest,
                         original_name=os.path.basename(upload.name)[:255], file_size=upload.size,
                         recorded_by=actor, dicom_reference=dicom_reference)
    study.file.save(os.path.basename(upload.name), upload, save=False)
    study.save()
    log_action(actor, AuditAction.RADIOLOGY_FILE_UPLOADED, order.encounter.patient,
               {"description": f"Uploaded {kind} scan file for {order.procedure.name}, "
                               f"{upload.size} bytes, SHA-256 {digest}."})
    return study


@transaction.atomic
def second_verifier_required():
    """Settings: whether a report must be verified by a radiologist other than the one who wrote it."""
    import rules
    return rules.current_section("VERIFICATION")["radiology_second_verifier"]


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


def _clinician_on_this_visit(actor, study):
    """A doctor may see the images of a scan they ordered, or of a visit they are assigned to. Holders of the
    full-record capability may see them too, as they may see the report in the patient file."""
    if has_capability(actor, Cap.FULL_RECORD):
        return True
    if not has_capability(actor, Cap.CLINICAL_CONSULT):
        return False
    if study.order.ordered_by_id == actor.pk:
        return True
    from triage.models import QueueEntry
    return QueueEntry.objects.filter(encounter=study.order.encounter, doctor=actor).exists()


def can_view_study(actor, study):
    """
    True when the user may open this study's images: radiology staff, a doctor (who sees the images in the
    patient file and the consultation), or a clinician on the visit. Reception and nurses are not included.
    """
    return (any(has_capability(actor, cap) for cap in VIEW_CAPS)
            or has_capability(actor, Cap.CLINICAL_CONSULT))


def authorise_study_view(actor, study, download=False):
    """Refuses a viewer who may not see the images, and writes the view or download audit row."""
    if not can_view_study(actor, study):
        raise PermissionDenied
    action = AuditAction.RADIOLOGY_FILE_DOWNLOADED if download else AuditAction.RADIOLOGY_FILE_VIEWED
    verb = "Downloaded" if download else "Viewed"
    log_action(actor, action, study.order.encounter.patient,
               {"description": f"{verb} scan file {study.original_name} ({study.file_sha256})."})


def stored_kind(study):
    with study.file.open("rb") as handle:
        return _sniff(handle)


def _number(ds, name, default=None):
    value = ds.get(name)
    if value is None or value == "":
        return default
    if hasattr(value, "__iter__") and not isinstance(value, (str, bytes)):  # a multi-valued element
        value = value[0]
    return float(value)


def dicom_preview_png(study):
    """Renders a PNG preview of a DICOM study with pydicom and numpy.

    Grey-scale images get the rescale slope and intercept, then the window centre and width when present
    (otherwise min-max scaling). MONOCHROME1 is inverted. Colour images are min-max scaled. Multi-frame images
    show the first frame. The preview is at most PREVIEW_MAX_PIXELS on each side; the original is kept as it was.
    """
    import numpy as np
    import pydicom

    try:
        with study.file.open("rb") as handle:
            ds = pydicom.dcmread(handle)
            pixels = ds.pixel_array
    except Exception as exc:  # pydicom raises many types for unreadable or unsupported files
        raise RadiologyError("This DICOM file cannot be previewed here. Download the original.") from exc
    colour = pixels.ndim == 3 and pixels.shape[-1] in (3, 4) and _number(ds, "SamplesPerPixel", 1) >= 3
    if not colour and pixels.ndim == 3:
        pixels = pixels[0]
    if pixels.ndim not in (2, 3):
        raise RadiologyError("This DICOM file has an image shape that cannot be previewed.")
    arr = pixels.astype(np.float64)
    if colour:
        lo, hi = float(arr.min()), float(arr.max())
    else:
        arr = arr * _number(ds, "RescaleSlope", 1.0) + _number(ds, "RescaleIntercept", 0.0)
        centre, width = _number(ds, "WindowCenter"), _number(ds, "WindowWidth")
        if centre is not None and width is not None and width > 0:
            lo, hi = centre - width / 2, centre + width / 2
        else:
            lo, hi = float(arr.min()), float(arr.max())
    span = hi - lo
    scaled = np.clip((arr - lo) / span, 0.0, 1.0) if span > 0 else np.zeros(arr.shape)
    if not colour and ds.get("PhotometricInterpretation") == "MONOCHROME1":
        scaled = 1.0 - scaled
    image = Image.fromarray((scaled * 255).round().astype(np.uint8))
    image.thumbnail((PREVIEW_MAX_PIXELS, PREVIEW_MAX_PIXELS))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@transaction.atomic
def verify(actor, order, reason=""):
    """
    With the Settings flag on, a different radiologist verifies. If the same radiologist is the only one on duty,
    they may verify their own report only with a stated reason. With the flag off, anyone with the capability may
    verify. A self-verified report is always marked for audit.
    """
    require(actor, Cap.RADIOLOGY_VERIFY)
    if order.status != "REPORTED":
        raise RadiologyError("Only a reported study can be verified.")
    latest = current_report(order)
    self_verified = latest.reported_by_id == actor.pk
    reason = (reason or "").strip()
    if self_verified and second_verifier_required() and not reason:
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
    from triage.services import results_returned
    results_returned(actor, order.encounter)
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
    from triage.services import results_returned
    results_returned(actor, order.encounter)
    return order


@transaction.atomic
def add_study(actor, order, dicom_reference="", upload=None):
    """
    Uploads the images for this scan: a DICOM, PDF, PNG or JPEG file, an imaging-system link or study UID, or
    both. At least one is needed. The file is checked before anything is stored.
    """
    require(actor, Cap.RADIOLOGY_PERFORM)
    if order.status not in ("ARRIVED", "PERFORMED", "REPORTED", "VERIFIED", "RELEASED"):
        raise RadiologyError("The scan has not started yet.")
    ref = (dicom_reference or "").strip()
    if len(ref) > 300 or any(ch.isspace() for ch in ref):
        raise ValidationError({"dicom_reference": "Enter the link or study UID with no spaces (300 characters at most)."})
    scan = check_upload(upload) if upload else None
    if scan is None and not ref:
        raise ValidationError({"file": "Choose the image file to upload, or enter the imaging-system link or study UID."})
    if scan:
        return _store_upload(actor, order, upload, *scan, dicom_reference=ref)
    study = ImagingStudy.objects.create(order=order, modality=order.procedure.modality, dicom_reference=ref,
                                        recorded_by=actor)
    log_action(actor, "radiology.study_recorded", order.encounter.patient,
               {"description": f"Imaging reference recorded for {order.procedure.name}."})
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

