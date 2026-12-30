"""
Visits (encounters) and the queue. An encounter is opened by reception, triaged by a nurse, then called
by a doctor. Triage vitals are append-only: each triage is a new row.
"""
import uuid

from django.conf import settings
from django.db import models

from patients.models import Patient


class Encounter(models.Model):
    STATUS = [("OPEN", "Open"), ("CLOSED", "Closed"), ("CANCELLED", "Cancelled")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="encounters")
    encounter_type = models.CharField(max_length=30, db_index=True)
    chief_complaint = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="OPEN", db_index=True)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField(auto_now_add=True, db_index=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    cancel_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-opened_at"]

    def __str__(self):
        return f"{self.patient.hospital_number} {self.encounter_type}"


class TriageVitals(models.Model):
    """Append-only. A retriage is a new row, never an edit."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="vitals")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1)
    pulse_bpm = models.PositiveSmallIntegerField()
    systolic_mmhg = models.PositiveSmallIntegerField()
    diastolic_mmhg = models.PositiveSmallIntegerField()
    respiratory_rate = models.PositiveSmallIntegerField()
    spo2_percent = models.PositiveSmallIntegerField()
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-recorded_at"]


class QueueEntry(models.Model):
    """One per encounter. Whether a patient can be called depends on payment, checked live (see billing)."""

    STATUS = [("WAITING", "Waiting"), ("IN_CONSULTATION", "In consultation"),
              ("ON_HOLD", "Paused for results"), ("COMPLETED", "Completed"),
              ("CANCELLED", "Cancelled")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.OneToOneField(Encounter, on_delete=models.PROTECT, related_name="queue_entry")
    priority = models.PositiveSmallIntegerField(default=1, db_index=True)
    status = models.CharField(max_length=20, choices=STATUS, default="WAITING", db_index=True)
    doctor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                               related_name="+")
    joined_at = models.DateTimeField(auto_now_add=True, db_index=True)
    wait_alerted_at = models.DateTimeField(null=True, blank=True)  # set once the long-wait alert is sent
    called_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    held_at = models.DateTimeField(null=True, blank=True)  # when the doctor paused the consultation for results
    results_ready_at = models.DateTimeField(null=True, blank=True)  # set when the last pending result is released

    class Meta:
        ordering = ["-priority", "joined_at"]
