"""
Patient records. Nothing is deleted. The anchor (Patient) never changes. Everything that can change
is a row that supersedes an older row, or an append-only status/consent/allergy row.

Current rows have superseded_at NULL. Rules and catalogues live in rules/rules.py.
"""
import uuid

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Q
from django.utils import timezone


class PatientNumberCounter(models.Model):
    """One row. Incremented only inside a locked transaction, like the employee ID counter."""
    key = models.CharField(max_length=20, primary_key=True, default="patients")
    value = models.PositiveIntegerField(default=0)


class Patient(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital_number = models.CharField(max_length=32, unique=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["hospital_number"]

    def __str__(self):
        return self.hospital_number


class VersionedRow(models.Model):
    """Base for rows that can be corrected. A correction is a new row; the old one gets superseded_at."""
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    superseded_at = models.DateTimeField(null=True, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=300, blank=True)

    class Meta:
        abstract = True


class PatientProfile(VersionedRow):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="profiles")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    sex = models.CharField(max_length=1)
    date_of_birth = models.DateField()

    class Meta:
        indexes = [
            GinIndex(fields=["first_name"], name="patient_first_name_trgm", opclasses=["gin_trgm_ops"]),
            GinIndex(fields=["last_name"], name="patient_last_name_trgm", opclasses=["gin_trgm_ops"]),
            models.Index(fields=["date_of_birth"], name="patient_profile_dob"),
        ]


class PatientIdentifier(VersionedRow):
    """National ID, birth certificate, passport, other. Any number per patient, optional."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="identifiers")
    kind = models.CharField(max_length=20)
    value = models.CharField(max_length=200)  # NATIONAL_ID holds an encrypted token, see identifier_crypto
    normalised = models.CharField(max_length=80, db_index=True)  # NATIONAL_ID holds an HMAC index

    @property
    def shown(self):
        from .identifier_crypto import shown_value
        return shown_value(self.kind, self.value)

    class Meta:
        constraints = [
            # One current holder per identifier, so the same ID cannot open two records.
            models.UniqueConstraint(fields=["kind", "normalised"], condition=Q(superseded_at__isnull=True),
                                    name="unique_current_identifier"),
        ]


class PatientContact(VersionedRow):
    """Phone numbers. Not unique: family members can share a phone, so it is a matching signal only."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="contacts")
    kind = models.CharField(max_length=20, default="PHONE")
    value = models.CharField(max_length=30)
    normalised = models.CharField(max_length=20, db_index=True)


class PatientStatusChange(models.Model):
    """Active, deactivated or voided. Append-only: the latest row is the status."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="status_changes")
    status = models.CharField(max_length=20)
    reason = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["changed_at"]


class PatientConsent(models.Model):
    """Append-only. Withdrawal is a new row that points at the row it withdraws."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="consents")
    kind = models.CharField(max_length=20, default="TREATMENT")
    status = models.CharField(max_length=20)
    given_by_patient = models.ForeignKey(Patient, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    given_by_name = models.CharField(max_length=120, blank=True)
    relationship = models.CharField(max_length=40, blank=True)
    identification = models.CharField(max_length=60, blank=True)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["recorded_at"]


class PatientAllergy(models.Model):
    """Recorded by clinical roles only. The current state is in PatientAllergyStatus (latest row)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="allergies")
    substance = models.CharField(max_length=120)
    category = models.CharField(max_length=20)
    severity = models.CharField(max_length=20)
    reaction = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)


class PatientAllergyStatus(models.Model):
    """Append-only state history for one allergy. Never overwritten."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    allergy = models.ForeignKey(PatientAllergy, on_delete=models.PROTECT, related_name="statuses")
    status = models.CharField(max_length=20)
    reason = models.CharField(max_length=300)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["changed_at"]


class PatientChangeRequest(models.Model):
    """A sensitive change (a death record) that a second person must approve before it applies."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="change_requests")
    change_type = models.CharField(max_length=20)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="PENDING")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-requested_at"]


class PatientDeath(models.Model):
    """Written only when a death change request is approved. One per patient."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.OneToOneField(Patient, on_delete=models.PROTECT, related_name="death")
    deceased_on = models.DateField()
    place = models.CharField(max_length=120, blank=True)
    cause = models.CharField(max_length=300, blank=True)
    change_request = models.OneToOneField(PatientChangeRequest, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)


class PossibleDuplicate(models.Model):
    """Raised when staff override an exact match. Admin reviews it; nothing merges automatically."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="possible_duplicates")
    candidate_ids = models.JSONField(default=list)
    matched_fields = models.JSONField(default=list)
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=20, default="OPEN")
    raised_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    raised_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)


class PatientRelationship(models.Model):
    """A relative or contact recorded against a patient, including next of kin."""
    RELATIONS = [("SPOUSE", "Spouse"), ("PARENT", "Parent"), ("CHILD", "Child"), ("SIBLING", "Sibling"),
                 ("GUARDIAN", "Guardian"), ("OTHER", "Other")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="relationships")
    full_name = models.CharField(max_length=150)
    relation = models.CharField(max_length=20, choices=RELATIONS)
    phone = models.CharField(max_length=20, blank=True)
    next_of_kin = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-next_of_kin", "full_name"]


class AllergenClass(models.Model):
    """A group of allergens, for example Penicillins or Peanuts. Editable catalogue, not clinical history."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "allergen classes"

    def __str__(self):
        return self.name


class Allergen(models.Model):
    """A substance that can be picked when recording an allergy. Free text is still allowed on the form."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    allergen_class = models.ForeignKey(AllergenClass, on_delete=models.PROTECT, related_name="allergens")
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=20)  # one of ALLERGY_CATEGORIES
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["allergen_class__name", "name"]
        constraints = [models.UniqueConstraint(fields=["allergen_class", "name"], name="unique_allergen_per_class")]

    def __str__(self):
        return self.name


class PatientMerge(models.Model):
    """A duplicate record merged into the record that stays. Append-only. Visits and identifiers are not moved."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    duplicate = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="merged_into_links")
    survivor = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="merged_from_links")
    reason = models.CharField(max_length=300)
    merged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    merged_at = models.DateTimeField(default=timezone.now)
