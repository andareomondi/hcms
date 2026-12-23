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
from lab import services as lab
from pharmacy import services as pharmacy
from radiology import services as radiology
from surgery import services as surgery
from triage import services as triage
from triage.models import QueueEntry

from django.utils import timezone

from notifications.services import notify
from rules import NotifKind

from .models import ClinicalNote, ClinicalNoteAddendum, NoteTemplate, Referral


def note_templates():
    return list(NoteTemplate.objects.filter(active=True).values("name", "presenting_complaint", "examination",
                                                                 "diagnosis", "plan"))


@transaction.atomic
def refer(user, entry, to_user, reason):
    """Passes an in-progress consultation to another doctor on duty. The visit waits for them; nothing is closed."""
    require_in_consultation(entry)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Write why the patient is being referred.")
    if to_user.pk == user.pk:
        raise ValidationError("Choose a different doctor.")
    if not has_capability(to_user, Cap.CLINICAL_CONSULT) or to_user not in triage.doctors_on_duty():
        raise ValidationError("That doctor is not on duty.")
    encounter = entry.encounter
    entry.doctor = to_user
    entry.status = "WAITING"
    entry.save(update_fields=["doctor", "status"])
    Referral.objects.create(encounter=encounter, from_doctor=user, to_doctor=to_user, reason=reason)
    notify([to_user], kind=NotifKind.REFERRAL,
           message=f"Patient {encounter.patient.hospital_number} was referred to you: {reason}")
    log_action(user, "clinical.referred", encounter.patient,
               {"description": f"Referred {encounter.patient.hospital_number} to {to_user.email}: {reason}"})
    return entry


def handover_rows(user):
    """Today's notes this doctor wrote (latest per visit), and referrals made to them, for the next doctor on shift."""
    today = timezone.localdate()
    notes = (ClinicalNote.objects.filter(author=user, created_at__date=today)
             .select_related("encounter__patient").order_by("-created_at"))
    rows, seen = [], set()
    for note in notes:
        if note.encounter_id in seen:
            continue
        seen.add(note.encounter_id)
        rows.append({"note": note, "still_open": QueueEntry.objects.filter(
            encounter=note.encounter, status__in=["WAITING", "IN_CONSULTATION"]).exists()})
    return rows


def search_notes(encounter_qs, query):
    """Searches complaint, examination, diagnosis and plan across the given notes."""
    from django.db.models import Q
    query = (query or "").strip()
    if not query:
        return encounter_qs
    return encounter_qs.filter(Q(presenting_complaint__icontains=query) | Q(examination__icontains=query)
                               | Q(diagnosis__icontains=query) | Q(plan__icontains=query))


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
def order_lab(user, entry, test, indication=""):
    require_in_consultation(entry)
    return lab.order_test(user, entry.encounter, test, indication=indication)


def order_panel(user, entry, panel, indication=""):
    require_in_consultation(entry)
    return lab.order_panel(user, entry.encounter, panel, indication=indication)


@transaction.atomic
def prescribe(user, entry, medicine, data):
    require_in_consultation(entry)
    return pharmacy.prescribe(user, entry.encounter, medicine, data, require_stock=True)


@transaction.atomic
def prescribe_external(user, entry, data):
    require_in_consultation(entry)
    return pharmacy.prescribe_external(user, entry.encounter, data)


@transaction.atomic
def order_imaging(user, entry, procedure, data):
    require_in_consultation(entry)
    return radiology.order_imaging(user, entry.encounter, procedure, data)


@transaction.atomic
def complete(user, entry):
    require_in_consultation(entry)
    if not ClinicalNote.objects.filter(encounter=entry.encounter).exists():
        raise ValidationError("Write at least one clinical note before completing the visit.")
    open_orders = lab.outstanding(entry.encounter).count()
    if open_orders:
        raise ValidationError(f"{open_orders} lab test(s) are not yet released. The visit can be completed "
                              "once every ordered result is released.")
    open_imaging = radiology.outstanding(entry.encounter).count()
    if open_imaging:
        raise ValidationError(f"{open_imaging} imaging order(s) are not yet released. The visit can be completed "
                              "once every imaging report is released.")
    open_cases = surgery.outstanding(entry.encounter).count()
    if open_cases:
        raise ValidationError(f"{open_cases} surgical case(s) are still booked or in theatre. The visit can be "
                              "completed once each case is completed or stopped.")
    return triage.complete(user, entry)
