"""
Pharmacy: medicine catalogue, prescriptions written during a consultation, stock batches, an append-only
stock ledger, and dispensing. Stock is never edited directly: every change is a StockMovement row.
Dispensing is not administration: a dispense records what left the pharmacy, not what the patient took.
"""
import uuid

from simple_history.models import HistoricalRecords
from django.conf import settings
from django.db import models
from django.db.models import Q

from billing.models import Charge
from triage.models import Encounter


class StockUnit(models.Model):
    """Unit of issue, for example a pack of 10 tablets. Stock is still counted in single units."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=60, unique=True)
    units_per_pack = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.name} ({self.units_per_pack})"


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
    stock_unit = models.ForeignKey(StockUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    allergen_class = models.ForeignKey("patients.AllergenClass", on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="medicines",
                                       help_text="Patients allergic to this class are blocked from this medicine.")
    reorder_level = models.PositiveIntegerField(default=0)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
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
    SOURCE = [("FORMULARY", "Hospital formulary"), ("EXTERNAL", "External, not supplied or billed by the hospital")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="prescriptions")
    source = models.CharField(max_length=10, choices=SOURCE, default="FORMULARY", db_index=True)
    # FORMULARY rows name a medicine. EXTERNAL rows have no medicine; the patient buys it outside.
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="prescriptions",
                                 null=True, blank=True)
    external_name = models.CharField(max_length=200, blank=True)
    external_strength = models.CharField(max_length=60, blank=True)
    external_form = models.CharField(max_length=60, blank=True)
    external_reason = models.TextField(blank=True)
    external_acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                                 null=True, blank=True, related_name="+")
    external_acknowledged_at = models.DateTimeField(null=True, blank=True)
    dose = models.CharField(max_length=80)
    frequency = models.CharField(max_length=80)
    duration_days = models.PositiveSmallIntegerField(default=1)
    quantity = models.PositiveIntegerField()
    interaction_override_reason = models.CharField(max_length=300, blank=True)
    check_count = models.PositiveSmallIntegerField(default=0)  # pharmacist's checks before dispensing
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+")
    allergy_override_reason = models.CharField(max_length=300, blank=True)
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=STATUS, default="PRESCRIBED", db_index=True)
    prescribed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    prescribed_at = models.DateTimeField(auto_now_add=True)
    cancel_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["prescribed_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="rx_quantity_positive"),
            # A formulary prescription names a medicine; an external one never does and always names itself.
            models.CheckConstraint(
                condition=(Q(source="FORMULARY", medicine__isnull=False)
                           | Q(source="EXTERNAL", medicine__isnull=True, external_name__gt="")),
                name="rx_source_matches_medicine"),
        ]

    @property
    def label(self):
        if self.source == "EXTERNAL":
            return " ".join(p for p in (self.external_name, self.external_strength) if p)
        return str(self.medicine)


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


class SerialUnit(models.Model):
    """
    One physical pack, identified by its serial number, received with a batch. Doses are drawn from it.
    The ledger (StockMovement rows with this serial) keeps batch on-hand equal to the sum of serial doses;
    doses_remaining is the running state that dispensing reads. Packs are never deleted.
    """
    STATUS = [("IN_STOCK", "In stock"), ("EMPTY", "Used up"), ("WRITTEN_OFF", "Written off")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    serial = models.CharField(max_length=64, unique=True)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="serial_units")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="serial_units")
    doses_total = models.PositiveIntegerField()
    doses_remaining = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=STATUS, default="IN_STOCK", db_index=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["batch__expiry_date", "received_at"]
        constraints = [
            models.CheckConstraint(condition=Q(doses_total__gte=1), name="serial_doses_total_positive"),
            models.CheckConstraint(condition=Q(doses_remaining__lte=models.F("doses_total")),
                                   name="serial_doses_within_total"),
        ]

    def __str__(self):
        return f"{self.serial} ({self.doses_remaining}/{self.doses_total} doses)"


class StockMovement(models.Model):
    KIND = [("RECEIPT", "Receipt"), ("DISPENSE", "Dispensed"), ("ADJUST", "Adjustment"),
            ("WRITE_OFF", "Write-off"), ("REVERSAL", "Reversal")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=15, choices=KIND, db_index=True)
    quantity = models.IntegerField()
    reason = models.TextField(blank=True)
    # Set on receipts and dose draws of a pack, so each pack's doses can be traced through the ledger.
    serial = models.ForeignKey(SerialUnit, on_delete=models.PROTECT, null=True, blank=True,
                               related_name="movements")
    # Set on every draw that belongs to a dispense, so a multi-pack dispense links all of its packs.
    dispense_of = models.ForeignKey("Dispense", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="movements")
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
    emergency_reason = models.CharField(max_length=300, blank=True)  # set when payment was skipped

    class Meta:
        ordering = ["dispensed_at"]


class StockAdjustment(models.Model):
    """A stock change waiting for a second person to approve it. The change is applied only on approval."""
    STATUS = [("PENDING", "Waiting for approval"), ("APPROVED", "Approved"), ("REJECTED", "Rejected")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="adjustments")
    kind = models.CharField(max_length=15, choices=[("ADJUST", "Adjustment"), ("WRITE_OFF", "Write-off")])
    change = models.IntegerField()
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS, default="PENDING", db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    movement = models.OneToOneField(StockMovement, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="adjustment")

    class Meta:
        ordering = ["-requested_at"]
