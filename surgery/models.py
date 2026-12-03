"""
Surgery: theatres, the procedure catalogue, bookings made from a consultation, the pre-operative checklist,
and the theatre record. A case cannot start until the checklist is complete. Cancelled or postponed cases
keep their provisional charge; billing voids it (only the billing officer can void).
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from billing.models import Charge, PriceItem
from triage.models import Encounter


class Theatre(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=60, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class SurgicalProcedure(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    price_item = models.ForeignKey(PriceItem, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} {self.name}"


class SurgicalCase(models.Model):
    STATUS = [("BOOKED", "Booked"), ("READY", "Ready for theatre"), ("IN_THEATRE", "In theatre"),
              ("COMPLETED", "Completed"), ("CANCELLED", "Cancelled"), ("POSTPONED", "Postponed")]
    OPEN_STATES = ["BOOKED", "READY", "IN_THEATRE"]
    PRIORITY = [("ROUTINE", "Routine"), ("URGENT", "Urgent"), ("EMERGENCY", "Emergency")]
    CHECKLIST = [("consent_signed", "Consent signed"), ("identity_verified", "Identity verified"),
                 ("site_marked", "Operation site marked"), ("fasting_confirmed", "Fasting confirmed"),
                 ("anaesthesia_assessed", "Anaesthesia assessed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="surgical_cases")
    procedure = models.ForeignKey(SurgicalProcedure, on_delete=models.PROTECT, related_name="cases")
    theatre = models.ForeignKey(Theatre, on_delete=models.PROTECT, related_name="cases")
    surgeon = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    priority = models.CharField(max_length=10, choices=PRIORITY, default="ROUTINE")
    indication = models.TextField()
    scheduled_start = models.DateTimeField(db_index=True)
    expected_minutes = models.PositiveSmallIntegerField()
    consent_signed = models.BooleanField(default=False)
    identity_verified = models.BooleanField(default=False)
    site_marked = models.BooleanField(default=False)
    fasting_confirmed = models.BooleanField(default=False)
    anaesthesia_assessed = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=STATUS, default="BOOKED", db_index=True)
    status_reason = models.TextField(blank=True)
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    booked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["scheduled_start"]
        constraints = [models.CheckConstraint(condition=Q(expected_minutes__gte=5), name="surgery_minutes_min")]


class TheatreRecord(models.Model):
    RECOVERY = [("WARD", "Ward"), ("HIGH_DEPENDENCY", "High dependency"), ("INTENSIVE", "Intensive care"),
                ("OTHER", "Other")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.OneToOneField(SurgicalCase, on_delete=models.PROTECT, related_name="record")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    procedure_performed = models.TextField(blank=True)
    findings = models.TextField(blank=True)
    had_complication = models.BooleanField(default=False)
    complications = models.TextField(blank=True)
    anaesthesia_type = models.CharField(max_length=80, blank=True)
    anaesthetist = models.CharField(max_length=120, blank=True)
    recovery_disposition = models.CharField(max_length=16, choices=RECOVERY, blank=True)
    recovery_notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now=True)
