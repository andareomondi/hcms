"""
Pharmacy: medicine catalogue, prescriptions written during a consultation, stock batches, an append-only
stock ledger, and dispensing. Stock is never edited directly: every change is a StockMovement row.
Dispensing is not administration: a dispense records what left the pharmacy, not what the patient took.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from billing.models import Charge, PriceItem
from triage.models import Encounter


class Medicine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    generic_name = models.CharField(max_length=120)
    brand_name = models.CharField(max_length=120, blank=True)
    strength = models.CharField(max_length=40, blank=True)
    form = models.CharField(max_length=40, blank=True)
    route = models.CharField(max_length=40, blank=True)
    unit = models.CharField(max_length=20, default="unit")
    controlled = models.BooleanField(default=False)
    reorder_level = models.PositiveIntegerField(default=0)
    price_item = models.ForeignKey(PriceItem, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["generic_name", "strength"]

    def __str__(self):
        return f"{self.generic_name} {self.strength}".strip()


class Prescription(models.Model):
    STATUS = [("PRESCRIBED", "Prescribed"), ("PARTIAL", "Partly dispensed"), ("DISPENSED", "Dispensed"),
              ("CANCELLED", "Cancelled")]
    OPEN_STATES = ["PRESCRIBED", "PARTIAL"]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="prescriptions")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="prescriptions")
    dose = models.CharField(max_length=80)
    frequency = models.CharField(max_length=80)
    duration_days = models.PositiveSmallIntegerField(default=1)
    quantity = models.PositiveIntegerField()
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=STATUS, default="PRESCRIBED", db_index=True)
    prescribed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    prescribed_at = models.DateTimeField(auto_now_add=True)
    cancel_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["prescribed_at"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gte=1), name="rx_quantity_positive")]


class StockBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="batches")
    batch_number = models.CharField(max_length=40)
    expiry_date = models.DateField()
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date"]
        constraints = [models.UniqueConstraint(fields=["medicine", "batch_number"], name="stock_batch_unique")]


class StockMovement(models.Model):
    KIND = [("RECEIPT", "Receipt"), ("DISPENSE", "Dispensed"), ("ADJUST", "Adjustment"),
            ("WRITE_OFF", "Write-off"), ("REVERSAL", "Reversal")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=15, choices=KIND, db_index=True)
    quantity = models.IntegerField()
    reason = models.TextField(blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=~Q(quantity=0), name="stock_movement_nonzero")]


class Dispense(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(Prescription, on_delete=models.PROTECT, related_name="dispenses")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="dispenses")
    quantity = models.PositiveIntegerField()
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    patient_instructions = models.TextField(blank=True)
    dispensed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    dispensed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    movement = models.OneToOneField(StockMovement, on_delete=models.PROTECT, related_name="dispense")

    class Meta:
        ordering = ["dispensed_at"]
