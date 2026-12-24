"""
Maternity: a pregnancy record for a patient, antenatal visits, the delivery, and one record per newborn.
Newborns are recorded here with a temporary name and are not registered as patients; linking a newborn to
a patient identity is a separate reconciliation step (not built yet).
"""
import uuid

from simple_history.models import HistoricalRecords
from django.conf import settings
from django.db import models
from django.db.models import Q

from patients.models import Patient


class Pregnancy(models.Model):
    STATUS = [("ACTIVE", "Active"), ("DELIVERED", "Delivered")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="pregnancies")
    gravida = models.PositiveSmallIntegerField()
    parity = models.PositiveSmallIntegerField()
    lmp = models.DateField(null=True, blank=True, verbose_name="Last menstrual period")
    edd = models.DateField(null=True, blank=True, verbose_name="Estimated due date (as recorded by the clinician)")
    risk_factors = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="ACTIVE", db_index=True)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(fields=["patient"], condition=Q(status="ACTIVE"),
                                    name="one_active_pregnancy_per_patient"),
            models.CheckConstraint(condition=Q(gravida__gte=1), name="pregnancy_gravida_min"),
            models.CheckConstraint(condition=Q(parity__lte=models.F("gravida")), name="pregnancy_parity_le_gravida"),
        ]


class ANCVisit(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pregnancy = models.ForeignKey(Pregnancy, on_delete=models.PROTECT, related_name="anc_visits")
    visit_date = models.DateField()
    gestation_weeks = models.PositiveSmallIntegerField(null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    systolic_mmhg = models.PositiveSmallIntegerField(null=True, blank=True)
    diastolic_mmhg = models.PositiveSmallIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["visit_date", "recorded_at"]


class Delivery(models.Model):
    TYPE = [("VAGINAL", "Vaginal"), ("ASSISTED", "Assisted vaginal"), ("CAESAREAN", "Caesarean section"),
            ("OTHER", "Other")]
    OUTCOME = [("LIVE_BIRTH", "Live birth"), ("STILLBIRTH", "Stillbirth"), ("OTHER", "Other")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pregnancy = models.OneToOneField(Pregnancy, on_delete=models.PROTECT, related_name="delivery")
    delivered_at = models.DateTimeField()
    delivery_type = models.CharField(max_length=12, choices=TYPE)
    outcome = models.CharField(max_length=12, choices=OUTCOME)
    attendant = models.CharField(max_length=120)
    complications = models.TextField(blank=True)
    encounter = models.ForeignKey("triage.Encounter", on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="deliveries")
    charge = models.ForeignKey("billing.Charge", on_delete=models.PROTECT, null=True, blank=True,
                               related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)


class DeliveryPrice(models.Model):
    """Catalogue: the price of each delivery type. Editable by the maternity lead and admin."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    delivery_type = models.CharField(max_length=12, choices=Delivery.TYPE, unique=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["delivery_type"]


class LabourBed(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=40, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class LabourStay(models.Model):
    STATUS = [("ACTIVE", "In labour"), ("TO_WARD", "Moved to ward"), ("DELIVERED", "Delivered")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pregnancy = models.ForeignKey(Pregnancy, on_delete=models.PROTECT, related_name="labour_stays")
    encounter = models.ForeignKey("triage.Encounter", on_delete=models.PROTECT, related_name="labour_stays")
    bed = models.ForeignKey(LabourBed, on_delete=models.PROTECT, related_name="stays")
    status = models.CharField(max_length=10, choices=STATUS, default="ACTIVE", db_index=True)
    admitted_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(null=True, blank=True)
    admission = models.ForeignKey("wards.Admission", on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-admitted_at"]
        constraints = [models.UniqueConstraint(fields=["bed"], condition=Q(status="ACTIVE"),
                                               name="one_active_labour_stay_per_bed")]


class NameCorrection(models.Model):
    """A correction to a newborn's registered name. The requester cannot approve their own request."""
    STATUS = [("PENDING", "Pending"), ("APPLIED", "Applied"), ("REJECTED", "Rejected")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    newborn = models.ForeignKey("Newborn", on_delete=models.PROTECT, related_name="name_corrections")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS, default="PENDING", db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)


class Vaccination(models.Model):
    STATUS = [("DUE", "Due"), ("GIVEN", "Given"), ("OVERDUE", "Overdue")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    newborn = models.ForeignKey("Newborn", on_delete=models.PROTECT, related_name="vaccinations")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=80)
    route = models.CharField(max_length=20)
    due_date = models.DateField(db_index=True)
    given_at = models.DateTimeField(null=True, blank=True)
    batch = models.ForeignKey("pharmacy.StockBatch", on_delete=models.PROTECT, null=True, blank=True,
                              related_name="+")
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")

    class Meta:
        ordering = ["due_date", "code"]
        constraints = [models.UniqueConstraint(fields=["newborn", "code"], name="one_vaccine_per_child")]


class Newborn(models.Model):
    SEX = [("M", "Male"), ("F", "Female")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    delivery = models.ForeignKey(Delivery, on_delete=models.PROTECT, related_name="newborns")
    patient = models.OneToOneField("patients.Patient", on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="newborn_record")
    birth_order = models.PositiveSmallIntegerField(default=1)
    temporary_name = models.CharField(max_length=120)
    sex = models.CharField(max_length=1, choices=SEX)
    birth_weight_kg = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    apgar_1 = models.PositiveSmallIntegerField(null=True, blank=True)
    apgar_5 = models.PositiveSmallIntegerField(null=True, blank=True)
    # Vitals at birth. All optional; each value is range-checked in maternity.services (VITAL_RANGES).
    # A changed value keeps its previous version in `history`, and the change is audited with a reason.
    heart_rate_bpm = models.PositiveSmallIntegerField(null=True, blank=True)
    respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    temperature_c = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    spo2_percent = models.PositiveSmallIntegerField(null=True, blank=True)
    bp_systolic = models.PositiveSmallIntegerField(null=True, blank=True)
    bp_diastolic = models.PositiveSmallIntegerField(null=True, blank=True)
    birth_length_cm = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    head_circumference_cm = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["birth_order"]
        constraints = [
            models.UniqueConstraint(fields=["delivery", "birth_order"], name="newborn_order_unique"),
            models.CheckConstraint(condition=Q(apgar_1__isnull=True) | Q(apgar_1__lte=10), name="apgar1_max"),
            models.CheckConstraint(condition=Q(apgar_5__isnull=True) | Q(apgar_5__lte=10), name="apgar5_max"),
        ]
