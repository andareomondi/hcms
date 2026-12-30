"""
Every patient rule lives here, and every change goes through it. Views only call these functions.

Permissions come from rules.Cap through staff.permissions. Nothing is deleted: a correction supersedes
the current row, and status, consent, allergy and death records are appended.
"""
import re
from datetime import date, datetime

from django.contrib.postgres.search import TrigramSimilarity
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

import rules
from core.audit import log_action
from .identifier_crypto import index_for, stored_value
from notifications.services import notify
from rules import Cap, NotifKind
from staff.permissions import has_capability, users_with_capability

from .models import (Patient, PatientAllergy, PatientRelationship, PatientAllergyStatus, PatientChangeRequest, PatientConsent,
                     PatientContact, PatientDeath, PatientIdentifier, PatientNumberCounter, PatientProfile,
                     PatientStatusChange, PossibleDuplicate)


class DuplicateFound(Exception):
    """An exact match exists. The view shows the candidates; staff may override with a reason."""

    def __init__(self, candidates):
        super().__init__("This person may already be registered.")
        self.candidates = candidates


class ConsentRequired(ValidationError):
    """A minor needs consent before the record is saved, or before triage."""


def require(user, cap):
    if not has_capability(user, cap):
        raise PermissionDenied


def _clean(value):
    return re.sub(r"\s+", " ", (value or "").strip())


def normalise_identifier(value):
    return re.sub(r"[^A-Za-z0-9]", "", value or "").upper()


def normalise_phone(value):
    digits = re.sub(r"\D", "", value or "")
    if not digits:
        return ""
    code = rules.patient_settings()["PHONE_COUNTRY_CODE"]
    if (value or "").strip().startswith("+"):
        full = digits
    elif digits.startswith("0"):
        full = code + digits[1:]
    elif digits.startswith(code):
        full = digits
    else:
        full = code + digits
    if not 9 <= len(full) <= 15:
        raise ValidationError("Enter a valid phone number.")
    return "+" + full


def check_dob(dob, today=None):
    today = today or timezone.localdate()
    if dob > today:
        raise ValidationError("The date of birth cannot be in the future.")
    earliest = date(today.year - rules.patient_settings()["DOB_MAX_AGE_YEARS"], 1, 1)
    if dob < earliest:
        raise ValidationError(f"The date of birth is too far in the past (not before {earliest.year}).")


def age_on(dob, on=None):
    on = on or timezone.localdate()
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def is_minor(dob, on=None):
    return age_on(dob, on) < rules.patient_settings()["ADULT_AGE"]


def format_hospital_number(seq, dob):
    """000123#12012005 means sequence 123 and date of birth 12/01/2005. The DOB part never changes."""
    return f"{seq:06d}#{dob:%d%m%Y}"


def _issue_number(dob):
    PatientNumberCounter.objects.get_or_create(key="patients")
    counter = PatientNumberCounter.objects.select_for_update().get(key="patients")
    counter.value += 1
    counter.save(update_fields=["value"])
    return format_hospital_number(counter.value, dob)


# ---------------------------------------------------------------- reading the current state

def current_profile(patient):
    return patient.profiles.filter(superseded_at__isnull=True).order_by("-changed_at").first()


def current_identifiers(patient):
    return patient.identifiers.filter(superseded_at__isnull=True)


def current_contacts(patient):
    return patient.contacts.filter(superseded_at__isnull=True)


def current_status(patient):
    row = patient.status_changes.order_by("-changed_at").first()
    return row.status if row else "ACTIVE"


def can_see_voided(user):
    return has_capability(user, Cap.PATIENT_CORRECT) or has_capability(user, Cap.PATIENT_VOID)


def _voided_ids():
    latest = PatientStatusChange.objects.order_by("patient_id", "-changed_at").distinct("patient_id")
    return [row.patient_id for row in latest if row.status == "VOIDED"]


def _refuse_if_voided(patient):
    if current_status(patient) == "VOIDED":
        raise ValidationError("This record is voided. It cannot be changed.")


def has_current_consent(patient):
    row = patient.consents.order_by("-recorded_at").first()
    return bool(row and row.status == "GIVEN")


def require_triage_consent(patient):
    """Called before a patient is sent to triage. Minors need current consent."""
    profile = current_profile(patient)
    if profile and is_minor(profile.date_of_birth) and not has_current_consent(patient):
        raise ConsentRequired("This patient is under 18 and has no current consent. Record consent first.")


# ---------------------------------------------------------------- matching

def find_candidates(*, first_name="", last_name="", date_of_birth=None, identifiers=(), phone="", user=None):
    """
    Existing records that match what has been typed so far. Each result says which fields matched and
    whether it is an exact match (the same name and date of birth, and every identifier or phone entered
    is on the record).
    """
    first = _clean(first_name)
    last = _clean(last_name)
    norm_ids = [(k, index_for(k, v)) for k, v in identifiers if index_for(k, v)]
    try:
        norm_phone = normalise_phone(phone) if phone else ""
    except ValidationError:
        norm_phone = ""  # a partly typed number matches nothing yet
    if not (first or last or norm_ids or norm_phone or date_of_birth):
        return []

    settings_ = rules.patient_settings()
    threshold = settings_["NAME_MATCH_PERCENT"] / 100
    matches = set()

    if first or last:
        profiles = PatientProfile.objects.filter(superseded_at__isnull=True)
        cond = Q()
        if last:
            profiles = profiles.annotate(last_sim=TrigramSimilarity("last_name", last))
            cond &= Q(last_sim__gte=threshold) | Q(last_name__istartswith=last)
        if first:
            profiles = profiles.annotate(first_sim=TrigramSimilarity("first_name", first))
            cond &= Q(first_sim__gte=threshold) | Q(first_name__istartswith=first)
        if date_of_birth:
            cond &= Q(date_of_birth=date_of_birth)
        matches |= set(profiles.filter(cond).values_list("patient_id", flat=True)[:200])
    elif date_of_birth:
        matches |= set(PatientProfile.objects.filter(superseded_at__isnull=True,
                                                     date_of_birth=date_of_birth).values_list("patient_id", flat=True)[:200])
    for kind, norm in norm_ids:
        matches |= set(PatientIdentifier.objects.filter(superseded_at__isnull=True, kind=kind, normalised=norm)
                       .values_list("patient_id", flat=True))
    if norm_phone:
        matches |= set(PatientContact.objects.filter(superseded_at__isnull=True, normalised=norm_phone)
                       .values_list("patient_id", flat=True))

    if user is not None and not can_see_voided(user):
        matches -= set(_voided_ids())

    results = []
    for patient in Patient.objects.filter(id__in=matches).select_related():
        profile = current_profile(patient)
        if profile is None:
            continue
        matched = []
        name_match = bool(first and last) and (profile.first_name.lower() == first.lower()
                                               and profile.last_name.lower() == last.lower())
        dob_match = bool(date_of_birth) and profile.date_of_birth == date_of_birth
        if name_match:
            matched.append("name")
        elif first and profile.first_name.lower().startswith(first.lower()):
            matched.append("first name (part)")
        if last and profile.last_name.lower().startswith(last.lower()):
            matched.append("last name (part)")
        if dob_match:
            matched.append("date of birth")
        ids_on_record = {(i.kind, i.normalised) for i in current_identifiers(patient)}
        id_hits = [k for k, n in norm_ids if (k, n) in ids_on_record]
        if id_hits:
            matched.append("identifier")
        phone_hit = bool(norm_phone) and current_contacts(patient).filter(normalised=norm_phone).exists()
        if phone_hit:
            matched.append("phone")
        exact = (name_match and (dob_match or not date_of_birth)
                 and len(id_hits) == len(norm_ids) and (phone_hit or not norm_phone)
                 and bool(date_of_birth) and bool(first and last))
        if not matched:
            continue
        results.append({
            "patient_id": str(patient.id),
            "hospital_number": patient.hospital_number,
            "first_name": profile.first_name,
            "last_name": profile.last_name,
            "sex": profile.sex,
            "date_of_birth": profile.date_of_birth.isoformat(),
            "matched": matched,
            "exact": exact,
            "status": current_status(patient),
        })
    results.sort(key=lambda r: (not r["exact"], -len(r["matched"])))
    return results[: settings_["SEARCH_LIMIT"]]


def _parse_date(text):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def _token_match(token):
    """One word of a search matches any column: names, hospital number, identifiers, phone or date of birth."""
    cond = Q(hospital_number__icontains=token)
    cond |= Q(id__in=PatientProfile.objects.filter(superseded_at__isnull=True).filter(
        Q(first_name__icontains=token) | Q(last_name__icontains=token)).values("patient_id"))
    compact = normalise_identifier(token)
    if compact:
        # Exact national ID (encrypted, so matched by its HMAC index). Partial IDs are not searchable by design.
        national = index_for("NATIONAL_ID", token)
        cond |= Q(id__in=PatientIdentifier.objects.filter(superseded_at__isnull=True).filter(
            Q(normalised__contains=compact) | Q(value__icontains=token) | Q(kind="NATIONAL_ID", normalised=national))
            .values("patient_id"))
    significant = re.sub(r"\D", "", token).lstrip("0")
    if len(significant) >= 6:  # short digit runs are hospital numbers or dates, not phone numbers
        cond |= Q(id__in=PatientContact.objects.filter(superseded_at__isnull=True).filter(
            Q(value__icontains=token) | Q(normalised__contains=significant)).values("patient_id"))
    parsed = _parse_date(token)
    if parsed:
        cond |= Q(id__in=PatientProfile.objects.filter(superseded_at__isnull=True, date_of_birth=parsed)
                  .values("patient_id"))
    return cond


def search_patients(user, query=""):
    """
    The registry search across every column, as a queryset for the view to paginate.
    Each word must match something, so more words narrow the list. Voided records only show to admin and superuser.
    """
    words = (query or "").split()
    qs = Patient.objects.all()
    for token in words:
        qs = qs.filter(_token_match(token))
    if len(words) > 1:
        # "12 345 678" is one national ID split into words, so also accept the whole query as an exact ID.
        whole = index_for("NATIONAL_ID", " ".join(words))
        if whole:
            by_id = PatientIdentifier.objects.filter(superseded_at__isnull=True, kind="NATIONAL_ID",
                                                     normalised=whole).values("patient_id")
            qs = Patient.objects.filter(Q(id__in=by_id) | Q(id__in=qs.values("id")))
    if not can_see_voided(user):
        qs = qs.exclude(id__in=_voided_ids())
    return qs.order_by("hospital_number")


def registry_row(patient):
    """One table row: the current name and date of birth, the first identifier and the record status."""
    return {"patient": patient, "profile": current_profile(patient), "status": current_status(patient),
            "identifier": current_identifiers(patient).first(),
            "open_visit": patient.encounters.filter(status="OPEN").first()}


# ---------------------------------------------------------------- registration

@transaction.atomic
def create_patient(actor, *, first_name, last_name, sex, date_of_birth, identifiers=(), phone="",
                   consent=None, override=False, override_reason="", registration_cap=Cap.PATIENT_REGISTER):
    """
    Registers a new patient. Raises DuplicateFound when an exact match exists and override is False.
    With override, the match is recorded as a possible duplicate for admin review.
    """
    require(actor, registration_cap)
    first, last = _clean(first_name), _clean(last_name)
    if not first or not last:
        raise ValidationError("First name and last name are both required.")
    if sex not in rules.catalogue("PATIENT_SEXES"):
        raise ValidationError("Choose male or female.")
    check_dob(date_of_birth)
    phone_norm = normalise_phone(phone) if phone else ""

    clean_ids = []
    for kind, value in identifiers:
        if not value or not value.strip():
            continue
        if kind not in rules.catalogue("PATIENT_IDENTIFIER_KINDS"):
            raise ValidationError("Unknown identifier type.")
        norm = index_for(kind, value)
        taken = PatientIdentifier.objects.filter(superseded_at__isnull=True, kind=kind, normalised=norm).first()
        if taken:
            raise ValidationError(f"This {rules.catalogue('PATIENT_IDENTIFIER_KINDS')[kind].lower()} is already "
                                  f"on record for {taken.patient.hospital_number}.")
        clean_ids.append((kind, value.strip(), norm))

    candidates = find_candidates(first_name=first, last_name=last, date_of_birth=date_of_birth,
                                 identifiers=[(k, v) for k, v, _ in clean_ids], phone=phone, user=actor)
    exact = [c for c in candidates if c["exact"]]
    if exact and not override:
        raise DuplicateFound(candidates)
    if exact and not (override_reason or "").strip():
        raise ValidationError("Say why this is a different person from the record shown.")

    if is_minor(date_of_birth):
        if not consent or not consent.get("given_by_name") or not consent.get("relationship") \
                or not consent.get("identification"):
            raise ConsentRequired("This patient is under 18. Record who gives consent, their relationship "
                                  "and their identification before saving.")
        if consent["relationship"] not in rules._m().CONSENT_RELATIONSHIPS:
            raise ValidationError("Choose a valid relationship for the person giving consent.")

    number = _issue_number(date_of_birth)
    patient = Patient.objects.create(hospital_number=number, created_by=actor)
    PatientProfile.objects.create(patient=patient, first_name=first, last_name=last, sex=sex,
                                  date_of_birth=date_of_birth, changed_by=actor, reason="Registered")
    for kind, value, norm in clean_ids:
        PatientIdentifier.objects.create(patient=patient, kind=kind, value=stored_value(kind, value), normalised=norm,
                                         changed_by=actor, reason="Registered")
    if phone_norm:
        PatientContact.objects.create(patient=patient, value=phone.strip(), normalised=phone_norm,
                                      changed_by=actor, reason="Registered")
    PatientStatusChange.objects.create(patient=patient, status="ACTIVE", changed_by=actor, reason="Registered")
    if is_minor(date_of_birth):
        _write_consent(actor, patient, "GIVEN", consent)

    if exact:
        PossibleDuplicate.objects.create(
            patient=patient, candidate_ids=[c["patient_id"] for c in exact],
            matched_fields=sorted({f for c in exact for f in c["matched"]}),
            reason=override_reason.strip(), raised_by=actor)
        log_action(actor, "patient.duplicate_override", patient,
                   {"description": f"Registered despite a match: {', '.join(c['hospital_number'] for c in exact)}. "
                                   f"Reason: {override_reason.strip()}"})
        notify(users_with_capability(Cap.PATIENT_CORRECT), kind=NotifKind.PATIENT_DUPLICATE_REVIEW,
               message=f"Possible duplicate: {number} was registered over an existing match.",
               link=reverse("patients:approvals"))
    log_action(actor, "patient.registered", patient, {"description": f"Registered {number}."})
    return patient


# ---------------------------------------------------------------- corrections (new rows only)

def _supersede(old, new_fields_row):
    if old is not None:
        old.superseded_at = timezone.now()
        old.save(update_fields=["superseded_at"])


@transaction.atomic
def correct_profile(actor, patient, *, first_name, last_name, sex, date_of_birth, reason):
    require(actor, Cap.PATIENT_CORRECT)
    _refuse_if_voided(patient)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A correction needs a reason.")
    first, last = _clean(first_name), _clean(last_name)
    if not first or not last:
        raise ValidationError("First name and last name are both required.")
    if sex not in rules.catalogue("PATIENT_SEXES"):
        raise ValidationError("Choose male or female.")
    check_dob(date_of_birth)
    old = current_profile(patient)
    before = {"name": f"{old.first_name} {old.last_name}", "sex": old.sex, "dob": old.date_of_birth.isoformat()}
    _supersede(old, None)
    new = PatientProfile.objects.create(patient=patient, first_name=first, last_name=last, sex=sex,
                                        date_of_birth=date_of_birth, supersedes=old, changed_by=actor, reason=reason)
    log_action(actor, "patient.corrected", patient, {
        "description": f"Corrected {patient.hospital_number}: {reason}",
        "before": before, "after": {"name": f"{first} {last}", "sex": sex, "dob": date_of_birth.isoformat()}})
    return new


@transaction.atomic
def correct_identifier(actor, patient, *, kind, value, reason):
    require(actor, Cap.PATIENT_CORRECT)
    _refuse_if_voided(patient)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A correction needs a reason.")
    if kind not in rules.catalogue("PATIENT_IDENTIFIER_KINDS"):
        raise ValidationError("Unknown identifier type.")
    norm = index_for(kind, value)
    if not norm:
        raise ValidationError("Enter the identifier.")
    taken = (PatientIdentifier.objects.filter(superseded_at__isnull=True, kind=kind, normalised=norm)
             .exclude(patient=patient).first())
    if taken:
        raise ValidationError(f"This identifier is already on record for {taken.patient.hospital_number}.")
    old = current_identifiers(patient).filter(kind=kind).first()
    _supersede(old, None)
    row = PatientIdentifier.objects.create(patient=patient, kind=kind, value=stored_value(kind, value), normalised=norm,
                                           supersedes=old, changed_by=actor, reason=reason)
    log_action(actor, "patient.identifier_corrected", patient,
               {"description": f"{kind} changed on {patient.hospital_number}: {reason}"})
    return row


@transaction.atomic
def correct_phone(actor, patient, *, value, reason):
    require(actor, Cap.PATIENT_CORRECT)
    _refuse_if_voided(patient)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A correction needs a reason.")
    norm = normalise_phone(value)
    if not norm:
        raise ValidationError("Enter a phone number.")
    old = current_contacts(patient).first()
    _supersede(old, None)
    row = PatientContact.objects.create(patient=patient, value=value.strip(), normalised=norm, supersedes=old,
                                        changed_by=actor, reason=reason)
    log_action(actor, "patient.contact_corrected", patient,
               {"description": f"Phone changed on {patient.hospital_number}: {reason}"})
    return row


@transaction.atomic
def set_status(actor, patient, status, reason):
    """Deactivate, reactivate, or void. Voiding is admin only; the record is kept either way."""
    reason = (reason or "").strip()
    if status not in rules.catalogue("PATIENT_STATUSES"):
        raise ValidationError("Unknown status.")
    if not reason:
        raise ValidationError("A reason is required.")
    require(actor, Cap.PATIENT_VOID if status == "VOIDED" else Cap.PATIENT_CORRECT)
    if current_status(patient) == status:
        raise ValidationError("The record already has this status.")
    PatientStatusChange.objects.create(patient=patient, status=status, reason=reason, changed_by=actor)
    log_action(actor, "patient.status_changed", patient,
               {"description": f"{patient.hospital_number} set to {status}: {reason}"})


# ---------------------------------------------------------------- consent

def _write_consent(actor, patient, status, data, reason=""):
    previous = patient.consents.order_by("-recorded_at").first()
    given = data or {}
    by_patient = None
    if given.get("given_by_patient_id"):
        by_patient = Patient.objects.filter(pk=given["given_by_patient_id"]).first()
    return PatientConsent.objects.create(
        patient=patient, status=status, given_by_patient=by_patient,
        given_by_name=(given.get("given_by_name") or "").strip(),
        relationship=given.get("relationship", ""), identification=(given.get("identification") or "").strip(),
        supersedes=previous, recorded_by=actor, reason=reason)


@transaction.atomic
def record_consent(actor, patient, data):
    require(actor, Cap.PATIENT_REGISTER)
    _refuse_if_voided(patient)
    if data.get("relationship") not in rules._m().CONSENT_RELATIONSHIPS or not data.get("given_by_name"):
        raise ValidationError("Name the person giving consent and choose their relationship.")
    if not (data.get("identification") or "").strip():
        raise ValidationError("Record the identification of the person giving consent.")
    row = _write_consent(actor, patient, "GIVEN", data)
    log_action(actor, "patient.consent_recorded", patient, {"description": f"Consent recorded for {patient.hospital_number}."})
    return row


@transaction.atomic
def withdraw_consent(actor, patient, reason):
    require(actor, Cap.PATIENT_CORRECT)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("A reason is required.")
    if not has_current_consent(patient):
        raise ValidationError("There is no current consent to withdraw.")
    row = _write_consent(actor, patient, "WITHDRAWN", {}, reason)
    log_action(actor, "patient.consent_withdrawn", patient, {"description": f"Consent withdrawn: {reason}"})
    return row


# ---------------------------------------------------------------- allergies (clinical roles only)

@transaction.atomic
def record_allergy(actor, patient, *, substance, category, severity, reaction=""):
    require(actor, Cap.ALLERGY_RECORD)
    _refuse_if_voided(patient)
    substance = _clean(substance)
    if not substance:
        raise ValidationError("Name the substance.")
    if category not in rules._m().ALLERGY_CATEGORIES or severity not in rules._m().ALLERGY_SEVERITIES:
        raise ValidationError("Choose a valid category and severity.")
    allergy = PatientAllergy.objects.create(patient=patient, substance=substance, category=category,
                                            severity=severity, reaction=(reaction or "").strip(), recorded_by=actor)
    PatientAllergyStatus.objects.create(allergy=allergy, status="ACTIVE", reason="Recorded", changed_by=actor)
    log_action(actor, "patient.allergy_recorded", patient,
               {"description": f"Allergy recorded on {patient.hospital_number}: {substance} ({severity})."})
    return allergy


def allergy_status(allergy):
    row = allergy.statuses.order_by("-changed_at").first()
    return row.status if row else "ACTIVE"


@transaction.atomic
def change_allergy_status(actor, allergy, status, reason):
    require(actor, Cap.ALLERGY_RECORD)
    _refuse_if_voided(allergy.patient)
    reason = (reason or "").strip()
    if status not in rules._m().ALLERGY_STATUSES:
        raise ValidationError("Unknown allergy status.")
    if not reason:
        raise ValidationError("A reason is required.")
    if allergy_status(allergy) == status:
        raise ValidationError("The allergy already has this status.")
    PatientAllergyStatus.objects.create(allergy=allergy, status=status, reason=reason, changed_by=actor)
    log_action(actor, "patient.allergy_status_changed", allergy.patient,
               {"description": f"{allergy.substance} set to {status}: {reason}"})


# ---------------------------------------------------------------- death (maker and checker)

@transaction.atomic
def request_death(actor, patient, *, deceased_on, place="", cause=""):
    require(actor, Cap.DEATH_REQUEST)
    _refuse_if_voided(patient)
    if hasattr(patient, "death"):
        raise ValidationError("A death is already recorded for this patient.")
    if patient.change_requests.filter(change_type="DEATH", status="PENDING").exists():
        raise ValidationError("A death record for this patient is already waiting for approval.")
    profile = current_profile(patient)
    today = timezone.localdate()
    if deceased_on > today:
        raise ValidationError("The date of death cannot be in the future.")
    if deceased_on < profile.date_of_birth:
        raise ValidationError("The date of death cannot be before the date of birth.")
    req = PatientChangeRequest.objects.create(
        patient=patient, change_type="DEATH", requested_by=actor,
        payload={"deceased_on": deceased_on.isoformat(), "place": place.strip(), "cause": cause.strip()})
    approvers = [u for u in users_with_capability(Cap.DEATH_APPROVE) if u.pk != actor.pk]
    notify(approvers, kind=NotifKind.PATIENT_DEATH_PENDING,
           message=f"A death record for {patient.hospital_number} needs your approval.",
           link=reverse("patients:approvals"))
    log_action(actor, "patient.death_requested", patient,
               {"description": f"Death of {patient.hospital_number} on {deceased_on} waiting for a second approver."})
    return req


@transaction.atomic
def decide_death(actor, change, *, approve, reason=""):
    require(actor, Cap.DEATH_APPROVE)
    if change.change_type != "DEATH" or change.status != "PENDING":
        raise ValidationError("This request has already been decided.")
    if actor.pk == change.requested_by_id and not rules.self_approval_allowed():
        raise PermissionDenied
    now = timezone.now()
    reason = (reason or "").strip()
    change.decided_by = actor
    change.decided_at = now
    if approve:
        change.status = "APPROVED"
        change.decision_reason = reason
        change.save()
        data = change.payload
        PatientDeath.objects.create(
            patient=change.patient, deceased_on=date.fromisoformat(data["deceased_on"]),
            place=data.get("place", ""), cause=data.get("cause", ""), change_request=change)
        log_action(actor, "patient.death_approved", change.patient,
                   {"description": f"Death of {change.patient.hospital_number} approved."})
    else:
        if not reason:
            raise ValidationError("Say why the death record is not accepted.")
        change.status = "REJECTED"
        change.decision_reason = reason
        change.save()
        log_action(actor, "patient.death_rejected", change.patient,
                   {"description": f"Death record for {change.patient.hospital_number} not accepted: {reason}"})
    return change


# ---------------------------------------------------------------- possible duplicates (admin review)

@transaction.atomic
def resolve_duplicate(actor, dup, note):
    require(actor, Cap.PATIENT_CORRECT)
    if dup.status != "OPEN":
        raise ValidationError("This review is already closed.")
    note = (note or "").strip()
    if not note:
        raise ValidationError("Write what you decided.")
    dup.status = "RESOLVED"
    dup.reviewed_by = actor
    dup.reviewed_at = timezone.now()
    dup.review_note = note
    dup.save()
    log_action(actor, "patient.duplicate_resolved", dup.patient,
               {"description": f"Possible duplicate reviewed: {note}"})
    return dup


def add_relationship(actor, patient, full_name, relation, phone="", next_of_kin=False):
    """Records a relative or contact against a patient. Relationships are kept, never deleted."""
    require(actor, Cap.PATIENT_REGISTER)
    full_name = (full_name or "").strip()
    if not full_name:
        raise ValidationError("Write the relative's name.")
    with transaction.atomic():
        if next_of_kin:
            # only one next of kin at a time; the previous one is switched off, not deleted
            PatientRelationship.objects.filter(patient=patient, next_of_kin=True).update(next_of_kin=False)
        rel = PatientRelationship.objects.create(patient=patient, full_name=full_name, relation=relation,
                                                 phone=phone.strip(), next_of_kin=next_of_kin, recorded_by=actor)
        log_action(actor, "RELATIONSHIP_ADDED", patient, {"relation": relation, "next_of_kin": next_of_kin})
    return rel


def allergen_options():
    """Active catalogue names for the allergy form suggestions, as (name, class name)."""
    from .models import Allergen
    return list(Allergen.objects.filter(active=True, allergen_class__active=True)
                .values_list("name", "allergen_class__name"))


def merge_patients(actor, duplicate, survivor, reason):
    """
    Marks the duplicate record as merged into the survivor. Nothing clinical moves: the duplicate keeps its visits,
    its identifiers stay where they are, and the duplicate can take no new visits. Admin-level action.
    """
    from .models import PatientMerge
    require(actor, Cap.PATIENT_CORRECT)
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Write why these records are the same person.")
    if duplicate.pk == survivor.pk:
        raise ValidationError("Choose a different record to keep.")
    for patient in (duplicate, survivor):
        if current_status(patient) in ("VOIDED", "MERGED"):
            raise ValidationError(f"{patient.hospital_number} is {current_status(patient).lower()} and cannot be merged.")
    with transaction.atomic():
        PatientStatusChange.objects.create(patient=duplicate, status="MERGED", changed_by=actor,
                                           reason=f"Merged into {survivor.hospital_number}: {reason}"[:300])
        link = PatientMerge.objects.create(duplicate=duplicate, survivor=survivor, reason=reason, merged_by=actor)
        log_action(actor, "patient.merged", duplicate,
                   {"description": f"{duplicate.hospital_number} merged into {survivor.hospital_number}: {reason}"})
    return link
