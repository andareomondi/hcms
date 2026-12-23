"""
Wards, beds, admissions and transfers. A bed holds at most one active admission (enforced by a database
constraint). Every bed status change is logged, and every transfer keeps its source and destination.
"""
import uuid

from simple_history.models import HistoricalRecords
from django.conf import settings
from django.db import models
from django.db.models import Q

from billing.models import Charge
from patients.models import Patient
from triage.models import Encounter


class BedType(models.Model):
    """A class of bed with its daily bed-day price (for example General, Private, Isolation)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=60, unique=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Ward(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    active = models.BooleanField(default=True)
    observation_interval_hours = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Hours between observations. Empty means no schedule is shown.")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Bed(models.Model):
    STATUS = [("VACANT", "Vacant"), ("OCCUPIED", "Occupied"), ("CLEANING", "Being cleaned"),
              ("OUT_OF_SERVICE", "Out of service")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="beds")
    label = models.CharField(max_length=20)
    bed_type = models.ForeignKey(BedType, on_delete=models.PROTECT, null=True, blank=True, related_name="beds")
    isolation = models.BooleanField(default=False)
    status = models.CharField(max_length=15, choices=STATUS, default="VACANT", db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["ward__name", "label"]
        constraints = [models.UniqueConstraint(fields=["ward", "label"], name="bed_label_unique_per_ward")]

    def __str__(self):
        return f"{self.ward} · {self.label}"


class BedStatusLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="status_log")
    from_status = models.CharField(max_length=15, choices=Bed.STATUS)
    to_status = models.CharField(max_length=15, choices=Bed.STATUS)
    reason = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["changed_at"]


# Admissions in these states still occupy a bed.
ACTIVE_ADMISSION = ["ADMITTED", "DISCHARGE_REQUESTED"]


class Admission(models.Model):
    TYPE = [("EMERGENCY", "Emergency"), ("ELECTIVE", "Elective"), ("REFERRAL", "Referral"),
            ("MATERNITY", "Maternity"), ("OTHER", "Other")]
    STATUS = [("ADMITTED", "Admitted"), ("DISCHARGE_REQUESTED", "Discharge requested"), ("DISCHARGED", "Discharged")]
    ACTIVE = ACTIVE_ADMISSION  # still occupying a bed

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="admissions")
    # The outpatient visit the admission came from. Clinical links (prescriptions on the visit) use this.
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="admissions")
    # The ward stay: its own encounter, opened at admission. Bed-days and the discharge balance are billed here.
    stay = models.ForeignKey(Encounter, on_delete=models.PROTECT, null=True, blank=True, related_name="ward_stays")
    bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="admissions")
    admission_type = models.CharField(max_length=12, choices=TYPE)
    reason = models.TextField()
    diagnosis = models.TextField()
    expected_discharge = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="ADMITTED", db_index=True)
    admitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    admitted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    discharged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name="+")
    discharged_at = models.DateTimeField(null=True, blank=True)

    @property
    def billing_encounter(self):
        """Where stay charges go. Admissions made before the ward stay existed fall back to the visit."""
        return self.stay or self.encounter
    discharge_summary = models.TextField(blank=True)
    discharge_destination = models.CharField(max_length=120, blank=True)
    follow_up = models.TextField(blank=True)
    discharge_requested_at = models.DateTimeField(null=True, blank=True)
    discharge_requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
                                               blank=True, related_name="+")
    discharge_confirm_token = models.CharField(max_length=64, blank=True)
    discharge_confirm_expires = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-admitted_at"]
        constraints = [
            models.UniqueConstraint(fields=["patient"], condition=Q(status__in=ACTIVE_ADMISSION),
                                    name="one_active_admission_per_patient"),
            models.UniqueConstraint(fields=["bed"], condition=Q(status__in=ACTIVE_ADMISSION),
                                    name="one_active_admission_per_bed"),
        ]


class BedDay(models.Model):
    """One charged bed-day per admission per calendar day. Unique, so posting twice never double-charges."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="bed_days")
    day = models.DateField()
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="+")
    posted_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["day"]
        constraints = [models.UniqueConstraint(fields=["admission", "day"], name="bed_day_unique")]


class Transfer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="transfers")
    from_bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="+")
    to_bed = models.ForeignKey(Bed, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    transferred_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    transferred_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["transferred_at"]
