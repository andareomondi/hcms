"""
Nursing for admitted patients: observations (vitals history, append-only) and the medicine administration
record (MAR). Dispensing is not administration: a dose is recorded as given only by the nurse who gave it.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from pharmacy.models import Prescription
from wards.models import Admission


class Observation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="observations")
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    pulse_bpm = models.PositiveSmallIntegerField(null=True, blank=True)
    respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    systolic_mmhg = models.PositiveSmallIntegerField(null=True, blank=True)
    diastolic_mmhg = models.PositiveSmallIntegerField(null=True, blank=True)
    spo2_percent = models.PositiveSmallIntegerField(null=True, blank=True)
    pain_score = models.PositiveSmallIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    @property
    def news2(self):
        from .news import news2
        return news2(self)

    class Meta:
        ordering = ["-recorded_at"]


class Administration(models.Model):
    OUTCOME = [("GIVEN", "Given"), ("WITHHELD", "Withheld"), ("REFUSED", "Refused by patient"),
               ("UNAVAILABLE", "Not available"), ("OMITTED", "Omitted")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    admission = models.ForeignKey(Admission, on_delete=models.PROTECT, related_name="administrations")
    prescription = models.ForeignKey(Prescription, on_delete=models.PROTECT, related_name="administrations")
    outcome = models.CharField(max_length=12, choices=OUTCOME, db_index=True)
    dose_given = models.CharField(max_length=80, blank=True)
    reason = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [models.CheckConstraint(condition=~Q(outcome=""), name="administration_outcome_set")]
