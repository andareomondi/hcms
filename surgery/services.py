"""
Surgery rules. Views only call these functions.

A theatre cannot hold two overlapping cases. The checklist must be complete before a case starts. Completing a
case requires the procedure performed, the end time, the anaesthesia and the recovery disposition.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from billing import services as billing
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import SurgicalCase, Theatre, SurgicalProcedure, TheatreRecord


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
    if had and not complications:
        errors["complications"] = "Describe the complication."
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
    record.recorded_by = actor
    record.save()
    case.status = "COMPLETED"
    case.save(update_fields=["status"])
    log_action(actor, "surgery.completed", case.encounter.patient,
               {"description": f"{case.procedure.name} completed. Recovery: {record.get_recovery_disposition_display()}."})
    return case


@transaction.atomic
def stop(actor, case, kind, reason):
    """Cancels or postpones a case before it starts. A reason is always required."""
    require(actor, Cap.SURGERY_BOOK)
    if kind not in ("CANCELLED", "POSTPONED"):
        raise ValidationError("Choose cancel or postpone.")
    case = type(case).objects.select_for_update().get(pk=case.pk)
    if case.status not in ("BOOKED", "READY"):
        raise ValidationError("Only a case that has not started can be cancelled or postponed.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why the case is cancelled or postponed."})
    case.status, case.status_reason = kind, reason[:2000]
    case.save(update_fields=["status", "status_reason"])
    log_action(actor, "surgery.stopped", case.encounter.patient,
               {"description": f"{case.procedure.name} {case.get_status_display().lower()}: {reason}"})
    return case
