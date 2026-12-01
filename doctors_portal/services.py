"""
Doctor's consultation rules. Views only call these.
A doctor sees and writes only the consultations assigned to them, and a visit can be completed only once
at least one clinical note has been written.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from core.audit import log_action
from rules import Cap
from staff.permissions import has_capability
from triage import services as triage
from triage.models import QueueEntry

from .models import ClinicalNote, ClinicalNoteAddendum


def assigned_entry(user, encounter):
    """The queue entry for this visit, if it is assigned to this doctor. Anyone else is refused."""
    if not has_capability(user, Cap.CLINICAL_CONSULT):
        raise PermissionDenied
    entry = QueueEntry.objects.filter(encounter=encounter).select_related("encounter__patient").first()
    if entry is None or entry.doctor_id != user.pk:
        raise PermissionDenied
    return entry


def require_in_consultation(entry):
    if entry.status != "IN_CONSULTATION":
        raise ValidationError("This consultation is not in progress.")


@transaction.atomic
def add_note(user, entry, *, complaint, examination, diagnosis, plan):
    require_in_consultation(entry)
    complaint, diagnosis = (complaint or "").strip(), (diagnosis or "").strip()
    errors = {}
    if not complaint:
        errors["presenting_complaint"] = "Presenting complaint is required."
    if not diagnosis:
        errors["diagnosis"] = "Diagnosis is required."
    if errors:
        raise ValidationError(errors)
    note = ClinicalNote.objects.create(
        encounter=entry.encounter, author=user, presenting_complaint=complaint,
        examination=(examination or "").strip(), diagnosis=diagnosis, plan=(plan or "").strip())
    log_action(user, "clinical.note_added", entry.encounter.patient,
               {"description": f"Clinical note added for {entry.encounter.patient.hospital_number}."})
    return note


@transaction.atomic
def add_addendum(user, entry, note, text):
    require_in_consultation(entry)
    text = (text or "").strip()
    if not text:
        raise ValidationError("Addendum text is required.")
    addendum = ClinicalNoteAddendum.objects.create(note=note, author=user, text=text)
    log_action(user, "clinical.addendum_added", entry.encounter.patient,
               {"description": f"Addendum added for {entry.encounter.patient.hospital_number}."})
    return addendum


@transaction.atomic
def complete(user, entry):
    require_in_consultation(entry)
    if not ClinicalNote.objects.filter(encounter=entry.encounter).exists():
        raise ValidationError("Write at least one clinical note before completing the visit.")
    return triage.complete(user, entry)
