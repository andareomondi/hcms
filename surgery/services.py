"""
Surgery rules. Views only call these functions.

A theatre cannot hold two overlapping cases. The checklist must be complete before a case starts. Completing a
case requires the procedure performed, the end time, the anaesthesia and the recovery disposition.
"""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from billing import services as billing
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import (CANCEL_REASONS, COMPLICATION_KINDS, AnaestheticEvent, RecoveryObservation, SurgicalCase,
                     SurgicalComplication, SurgicalConsent, SurgicalProcedure, SurgicalSignOff, SurgicalTeamMember,
                     Theatre, TheatreRecord, TheatreStockBatch, TheatreStockItem, TheatreStockMovement)


def outstanding(encounter):
    return SurgicalCase.objects.filter(encounter=encounter, status__in=SurgicalCase.OPEN_STATES)


@transaction.atomic
def save_theatre(actor, data, theatre=None):
    require(actor, Cap.SURGERY_CATALOGUE)
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationError({"name": "Name is required."})
    if Theatre.objects.filter(name=name).exclude(pk=getattr(theatre, "pk", None)).exists():
        raise ValidationError({"name": "A theatre with this name already exists."})
    theatre = theatre or Theatre()
    theatre.name, theatre.active = name, bool(data.get("active", True))
    theatre.save()
    return theatre


@transaction.atomic
def save_procedure(actor, data, procedure=None):
    require(actor, Cap.SURGERY_CATALOGUE)
    errors = {}
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    if not code:
        errors["code"] = "Code is required."
    elif SurgicalProcedure.objects.filter(code=code).exclude(pk=getattr(procedure, "pk", None)).exists():
        errors["code"] = "Another procedure uses this code."
    if not name:
        errors["name"] = "Name is required."
    price = None
    if (data.get("price_item") or "").strip():
        from billing.models import PriceItem
        price = PriceItem.objects.filter(pk=data["price_item"], active=True).first()
        if price is None:
            errors["price_item"] = "Choose an active price, or leave it empty."
    if errors:
        raise ValidationError(errors)
    procedure = procedure or SurgicalProcedure()
    procedure.code, procedure.name, procedure.price_item = code, name, price
    procedure.active = bool(data.get("active", True))
    procedure.save()
    log_action(actor, "surgery.procedure_saved", None, {"description": f"Saved procedure {code} {name}."})
    return procedure


@transaction.atomic
def book(actor, encounter, data):
    require(actor, Cap.SURGERY_BOOK)
    if encounter.status != "OPEN":
        raise ValidationError("This visit is closed. Book surgery on an open visit.")
    errors = {}
    procedure = SurgicalProcedure.objects.filter(pk=data.get("procedure") or None, active=True).first() \
        if data.get("procedure") else None
    if procedure is None:
        errors["procedure"] = "Choose a procedure."
    elif procedure.price_item is None or not procedure.price_item.active:
        errors["procedure"] = "This procedure has no price yet. Link a price in the surgery catalogue first."
    theatre = Theatre.objects.filter(pk=data.get("theatre") or None, active=True).first() \
        if data.get("theatre") else None
    if theatre is None:
        errors["theatre"] = "Choose a theatre."
    priority = data.get("priority") or "ROUTINE"
    if priority not in dict(SurgicalCase.PRIORITY):
        errors["priority"] = "Choose a priority."
    indication = (data.get("indication") or "").strip()
    if not indication:
        errors["indication"] = "Give the indication for surgery."
    minutes = str(data.get("expected_minutes") or "").strip()
    if not minutes.isdigit() or not 5 <= int(minutes) <= 720:
        errors["expected_minutes"] = "Expected duration: 5 to 720 minutes."
    start = None
    try:
        from datetime import datetime
        start = datetime.fromisoformat(data.get("scheduled_start") or "")
        if timezone.is_naive(start):
            start = timezone.make_aware(start)
        if start < timezone.now() - timedelta(minutes=5):
            errors["scheduled_start"] = "The start time is in the past."
    except ValueError:
        errors["scheduled_start"] = "Enter the date and time."
    if errors:
        raise ValidationError(errors)
    end = start + timedelta(minutes=int(minutes))
    overlap = SurgicalCase.objects.filter(theatre=theatre, status__in=SurgicalCase.OPEN_STATES,
                                          scheduled_start__lt=end)
    for other in overlap:
        if other.scheduled_start + timedelta(minutes=other.expected_minutes) > start:
            raise ValidationError({"scheduled_start": f"{theatre} is booked from "
                                   f"{timezone.localtime(other.scheduled_start):%H:%M}. Choose another time or theatre."})
    charge = billing.create_service_charge(actor, encounter, price_item=procedure.price_item,
                                           description=f"Surgery: {procedure.name}")
    case = SurgicalCase.objects.create(
        encounter=encounter, procedure=procedure, theatre=theatre, surgeon=actor, charge=charge,
        priority=priority, indication=indication[:2000], scheduled_start=start, expected_minutes=int(minutes),
        booked_by=actor)
    log_action(actor, "surgery.booked", encounter.patient,
               {"description": f"Booked {procedure.name} in {theatre} at {timezone.localtime(start):%d %b %H:%M}."})
    return case


@transaction.atomic
def update_checklist(actor, case, data):
    require(actor, Cap.SURGERY_RECORD)
    if case.status not in ("BOOKED", "READY"):
        raise ValidationError("The checklist can only change before the case starts.")
    for field, _label in SurgicalCase.CHECKLIST:
        setattr(case, field, data.get(field) in (True, "on", "1", "true"))
    if case.consent_signed and not SurgicalConsent.objects.filter(case=case).exists():
        raise ValidationError({"consent_signed": "Upload the signed consent form first."})
    case.status = "READY" if all(getattr(case, f) for f, _ in SurgicalCase.CHECKLIST) else "BOOKED"
    case.save()
    log_action(actor, "surgery.checklist", case.encounter.patient,
               {"description": f"Checklist for {case.procedure.name}: {case.get_status_display()}."})
    return case


@transaction.atomic
def start(actor, case):
    require(actor, Cap.SURGERY_RECORD)
    case = type(case).objects.select_for_update().get(pk=case.pk)
    if case.status != "READY":
        raise ValidationError("Complete the pre-operative checklist before the case starts.")
    case.status = "IN_THEATRE"
    case.save(update_fields=["status"])
    TheatreRecord.objects.create(case=case, started_at=timezone.now(), recorded_by=actor)
    log_action(actor, "surgery.started", case.encounter.patient,
               {"description": f"{case.procedure.name} started in {case.theatre}."})
    return case


@transaction.atomic
def complete(actor, case, data):
    require(actor, Cap.SURGERY_RECORD)
    case = type(case).objects.select_for_update().get(pk=case.pk)
    record = TheatreRecord.objects.get(case=case) if case.status == "IN_THEATRE" else None
    if record is None:
        raise ValidationError("This case is not in theatre.")
    errors = {}
    performed = (data.get("procedure_performed") or "").strip()
    if not performed:
        errors["procedure_performed"] = "Record the procedure performed."
    anaesthesia = (data.get("anaesthesia_type") or "").strip()
    if not anaesthesia:
        errors["anaesthesia_type"] = "Record the anaesthesia given."
    disposition = data.get("recovery_disposition") or ""
    if disposition not in dict(TheatreRecord.RECOVERY):
        errors["recovery_disposition"] = "Choose where the patient goes after theatre."
    ended = None
    try:
        from datetime import datetime
        ended = datetime.fromisoformat(data.get("ended_at") or "")
        if timezone.is_naive(ended):
            ended = timezone.make_aware(ended)
        if ended > timezone.now() or ended < record.started_at:
            errors["ended_at"] = "The end time must be after the start and not in the future."
    except ValueError:
        errors["ended_at"] = "Enter the end time."
    had = data.get("had_complication") in (True, "on", "1", "true")
    complications = (data.get("complications") or "").strip()
    if had and not SurgicalComplication.objects.filter(case=case).exists():
        errors["complications"] = "Record at least one complication from the list."
    if errors:
        raise ValidationError(errors)
    record.ended_at = ended
    record.procedure_performed = performed[:4000]
    record.findings = (data.get("findings") or "").strip()[:4000]
    record.had_complication, record.complications = had, complications[:4000]
    record.anaesthesia_type = anaesthesia[:80]
    record.anaesthetist = (data.get("anaesthetist") or "").strip()[:120]
    record.recovery_disposition = disposition
    record.recovery_notes = (data.get("recovery_notes") or "").strip()[:4000]
    bed = None
    if disposition != "OTHER" and (data.get("post_op_bed") or "").strip():
        from wards.models import Bed
        bed = Bed.objects.filter(pk=data["post_op_bed"]).first()
        if bed is None:
            raise ValidationError({"post_op_bed": "That bed does not exist."})
    record.post_op_bed = bed
    record.recorded_by = actor
    record.save()
    if bed is not None:
        from wards import services as ward_services
        from wards.services import WardError
        # The surgeon writes the post-op reason on the form. It meets the same 100-character rule as any admission.
        post_op_reason = (data.get("post_op_reason") or "").strip()
        try:
            ward_services.admit(actor, case.encounter, bed, {
                "admission_type": "OTHER", "reason": post_op_reason,
                "diagnosis": case.procedure.name})
        except WardError as exc:
            raise ValidationError({"post_op_bed": exc.messages})
        except PermissionDenied:
            raise ValidationError({"post_op_bed": "Only a doctor can admit a patient to a bed after surgery."})
    case.status = "COMPLETED"
    case.save(update_fields=["status"])
    log_action(actor, "surgery.completed", case.encounter.patient,
               {"description": f"{case.procedure.name} completed. Recovery: {record.get_recovery_disposition_display()}."})
    return case


@transaction.atomic
def stop(actor, case, kind, reason, code=""):
    """Cancels or postpones a case before it starts. A reason is always required."""
    require(actor, Cap.SURGERY_BOOK)
    if kind not in ("CANCELLED", "POSTPONED"):
        raise ValidationError("Choose cancel or postpone.")
    case = type(case).objects.select_for_update().get(pk=case.pk)
    if case.status not in ("BOOKED", "READY"):
        raise ValidationError("Only a case that has not started can be cancelled or postponed.")
    reason = (reason or "").strip()
    if code not in dict(CANCEL_REASONS):
        raise ValidationError({"reason_code": "Choose a reason from the list."})
    if code == "OTHER" and not reason:
        raise ValidationError({"reason": "Describe the reason."})
    case.status, case.status_reason, case.reason_code = kind, reason[:2000], code
    case.save(update_fields=["status", "status_reason", "reason_code"])
    log_action(actor, "surgery.stopped", case.encounter.patient,
               {"description": f"{case.procedure.name} {case.get_status_display().lower()}: {reason}"})
    return case


def _when(value, label):
    from datetime import datetime
    try:
        moment = datetime.fromisoformat(value or "")
    except ValueError:
        raise ValidationError({label: "Enter a date and time."})
    return timezone.make_aware(moment) if timezone.is_naive(moment) else moment


@transaction.atomic
def record_consent(actor, case, data, upload):
    """Stores the signed consent form. Only one per case; a correction is a new case note, not a replacement."""
    require(actor, Cap.SURGERY_RECORD)
    if case.status not in ("BOOKED", "READY"):
        raise ValidationError("Consent is recorded before the case starts.")
    if SurgicalConsent.objects.filter(case=case).exists():
        raise ValidationError({"form": "A consent form is already on file for this case."})
    errors = {}
    signed_by = (data.get("signed_by_name") or "").strip()
    witness = (data.get("witnessed_by") or "").strip()
    if not signed_by:
        errors["signed_by_name"] = "Name the person who signed."
    if not witness:
        errors["witnessed_by"] = "Name the witness."
    if upload is None:
        errors["form"] = "Attach the signed consent form."
    elif upload.size > 10 * 1024 * 1024:
        errors["form"] = "The file is larger than 10 MB."
    elif not upload.name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png")):
        errors["form"] = "Upload a PDF, JPG or PNG."
    signed_at = None
    try:
        signed_at = _when(data.get("signed_at"), "signed_at")
        if signed_at > timezone.now():
            errors["signed_at"] = "The signing time cannot be in the future."
    except ValidationError as exc:
        errors.update(exc.message_dict)
    if errors:
        raise ValidationError(errors)
    consent = SurgicalConsent(case=case, form=upload, signed_by_name=signed_by[:120], witnessed_by=witness[:120],
                              signed_at=signed_at, recorded_by=actor)
    consent.save()
    log_action(actor, "surgery.consent", case.encounter.patient,
               {"description": f"Signed consent recorded for {case.procedure.name}."})
    return consent


@transaction.atomic
def add_team_member(actor, case, data):
    require(actor, Cap.SURGERY_RECORD)
    if case.status not in ("BOOKED", "READY", "IN_THEATRE"):
        raise ValidationError("The team can only change before the case is completed.")
    role = data.get("role") or ""
    name = (data.get("name") or "").strip()
    if role not in dict(SurgicalTeamMember.ROLES):
        raise ValidationError({"role": "Choose a role."})
    if not name:
        raise ValidationError({"name": "Name the team member."})
    member = SurgicalTeamMember.objects.create(case=case, role=role, name=name[:120], recorded_by=actor)
    log_action(actor, "surgery.team", case.encounter.patient,
               {"description": f"{member.get_role_display()} {member.name} added to {case.procedure.name}."})
    return member


@transaction.atomic
def add_anaesthetic_event(actor, case, data):
    require(actor, Cap.SURGERY_RECORD)
    record = TheatreRecord.objects.filter(case=case).first()
    if case.status != "IN_THEATRE" or record is None:
        raise ValidationError("Anaesthetic events are recorded while the case is in theatre.")
    text = (data.get("event") or "").strip()
    if not text:
        raise ValidationError({"event": "Describe the event."})
    event = AnaestheticEvent.objects.create(case=case, at=_when(data.get("at"), "at"), event=text[:300],
                                            recorded_by=actor)
    log_action(actor, "surgery.anaesthetic", case.encounter.patient,
               {"description": f"Anaesthetic event recorded for {case.procedure.name}."})
    return event


def _number(data, key, low, high):
    raw = str(data.get(key) or "").strip()
    if raw == "":
        return None
    if not raw.isdigit() or not low <= int(raw) <= high:
        raise ValidationError({key: f"{key.replace('_', ' ').capitalize()}: {low} to {high}."})
    return int(raw)


@transaction.atomic
def add_recovery_observation(actor, case, data):
    require(actor, Cap.SURGERY_RECORD)
    if case.status != "COMPLETED":
        raise ValidationError("Recovery observations start once the case is completed.")
    obs = RecoveryObservation(
        case=case, at=_when(data.get("at"), "at"), recorded_by=actor,
        pulse=_number(data, "pulse", 20, 250), systolic=_number(data, "systolic", 50, 260),
        diastolic=_number(data, "diastolic", 20, 160), spo2=_number(data, "spo2", 50, 100),
        pain_score=_number(data, "pain_score", 0, 10), notes=(data.get("notes") or "").strip()[:300])
    obs.save()
    return obs


@transaction.atomic
def add_complication(actor, case, data):
    require(actor, Cap.SURGERY_RECORD)
    if case.status not in ("IN_THEATRE", "COMPLETED"):
        raise ValidationError("Complications are recorded in theatre or after the case.")
    kind = data.get("kind") or ""
    if kind not in dict(COMPLICATION_KINDS):
        raise ValidationError({"kind": "Choose a complication from the list."})
    entry = SurgicalComplication.objects.create(case=case, kind=kind,
                                                description=(data.get("description") or "").strip()[:300],
                                                recorded_by=actor)
    log_action(actor, "surgery.complication", case.encounter.patient,
               {"description": f"Complication recorded for {case.procedure.name}: {entry.get_kind_display()}."})
    return entry


@transaction.atomic
def sign_off(actor, case, role):
    """The surgeon and the anaesthetist each sign off once, and they must be two different people."""
    require(actor, Cap.SURGERY_RECORD)
    case = type(case).objects.select_for_update().get(pk=case.pk)
    if case.status != "COMPLETED":
        raise ValidationError("Sign-off happens after the case is completed.")
    if role not in dict(SurgicalSignOff.ROLES):
        raise ValidationError("Choose surgeon or anaesthetist sign-off.")
    if SurgicalSignOff.objects.filter(case=case, role=role).exists():
        raise ValidationError(f"The {role.lower()} has already signed off.")
    if role == "SURGEON" and actor.pk != case.surgeon_id:
        raise ValidationError("Only the operating surgeon signs as surgeon.")
    if role == "ANAESTHETIST":
        if actor.pk == case.surgeon_id:
            raise ValidationError("The anaesthetist must be a different person from the surgeon.")
        if not SurgicalTeamMember.objects.filter(case=case, role="ANAESTHETIST").exists():
            raise ValidationError("Record the anaesthetist on the team before signing off.")
    signoff = SurgicalSignOff.objects.create(case=case, role=role, signed_by=actor)
    log_action(actor, "surgery.signoff", case.encounter.patient,
               {"description": f"{signoff.get_role_display()} signed off {case.procedure.name}."})
    return signoff


# ---------------------------------------------------------------------------
# Theatre stock: batches with expiry; every change is an append-only movement. Stock is never edited in place.

def on_hand(batch):
    return batch.movements.aggregate(total=Sum("quantity"))["total"] or 0


@transaction.atomic
def save_stock_item(actor, data, item=None):
    require(actor, Cap.SURGERY_CATALOGUE)
    errors = {}
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    if not code:
        errors["code"] = "Code is required."
    elif TheatreStockItem.objects.filter(code=code).exclude(pk=getattr(item, "pk", None)).exists():
        errors["code"] = "Another item uses this code."
    if not name:
        errors["name"] = "Name is required."
    reorder = str(data.get("reorder_level") or "5").strip()
    if not reorder.isdigit():
        errors["reorder_level"] = "Enter a whole number."
    if errors:
        raise ValidationError(errors)
    item = item or TheatreStockItem()
    item.code, item.name = code[:20], name[:120]
    item.unit = (data.get("unit") or "each").strip()[:20] or "each"
    item.reorder_level, item.active = int(reorder), bool(data.get("active", True))
    item.save()
    log_action(actor, "surgery.stock_item_saved", None, {"description": f"Saved theatre item {code} {name}."})
    return item


@transaction.atomic
def receive_stock(actor, item, data):
    require(actor, Cap.SURGERY_RECORD)
    errors = {}
    number = (data.get("batch_number") or "").strip()
    if not number:
        errors["batch_number"] = "Enter the batch number."
    qty = str(data.get("quantity") or "").strip()
    if not qty.isdigit() or int(qty) < 1:
        errors["quantity"] = "Enter a quantity of at least 1."
    expiry = None
    try:
        from datetime import date
        expiry = date.fromisoformat(data.get("expiry_date") or "")
        if expiry <= timezone.localdate():
            errors["expiry_date"] = "Expiry must be in the future."
    except ValueError:
        errors["expiry_date"] = "Enter the expiry date."
    if errors:
        raise ValidationError(errors)
    if TheatreStockBatch.objects.filter(item=item, batch_number=number).exists():
        batch = TheatreStockBatch.objects.get(item=item, batch_number=number)
        if batch.expiry_date != expiry:
            raise ValidationError({"expiry_date": "This batch is already recorded with a different expiry."})
    else:
        batch = TheatreStockBatch.objects.create(item=item, batch_number=number[:40], expiry_date=expiry,
                                                 received_by=actor)
    TheatreStockMovement.objects.create(batch=batch, kind="RECEIPT", quantity=int(qty), actor=actor,
                                        reason="Received")
    log_action(actor, "surgery.stock_received", None,
               {"description": f"Received {qty} of {item.code} batch {number}."})
    return batch


@transaction.atomic
def use_stock(actor, case, batch, quantity):
    """Used on a case in theatre. Expired and insufficient batches are refused."""
    require(actor, Cap.SURGERY_RECORD)
    if case.status != "IN_THEATRE":
        raise ValidationError("Stock is recorded against a case while it is in theatre.")
    batch = TheatreStockBatch.objects.select_for_update().select_related("item").get(pk=batch.pk)
    qty = int(quantity or 0)
    if qty < 1:
        raise ValidationError({"quantity": "Enter a quantity of at least 1."})
    if batch.expiry_date < timezone.localdate():
        raise ValidationError({"batch": "This batch has expired and cannot be used."})
    if on_hand(batch) < qty:
        raise ValidationError({"quantity": f"Only {on_hand(batch)} left in this batch."})
    TheatreStockMovement.objects.create(batch=batch, kind="USE", quantity=-qty, case=case, actor=actor,
                                        reason=f"Used for {case.procedure.name}")
    log_action(actor, "surgery.stock_used", case.encounter.patient,
               {"description": f"{qty} x {batch.item.code} used for {case.procedure.name}."})


@transaction.atomic
def adjust_stock(actor, batch, change, reason):
    """Count corrections and write-offs. The reason is required; the change is a new movement."""
    require(actor, Cap.SURGERY_CATALOGUE)
    batch = TheatreStockBatch.objects.select_for_update().select_related("item").get(pk=batch.pk)
    try:
        change = int(change)
    except (TypeError, ValueError):
        raise ValidationError({"change": "Enter a whole number."})
    if change == 0:
        raise ValidationError({"change": "The change cannot be zero."})
    if not (reason or "").strip():
        raise ValidationError({"reason": "Give a reason for the adjustment."})
    if on_hand(batch) + change < 0:
        raise ValidationError({"change": "The adjustment would take stock below zero."})
    kind = "WRITE_OFF" if change < 0 and "expir" in reason.lower() else "ADJUST"
    TheatreStockMovement.objects.create(batch=batch, kind=kind, quantity=change, actor=actor, reason=reason.strip()[:500])
    log_action(actor, "surgery.stock_adjusted", None,
               {"description": f"Adjusted {batch.item.code} batch {batch.batch_number} by {change}: {reason.strip()}"})
