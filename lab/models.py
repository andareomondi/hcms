"""
Laboratory: the test catalogue, orders placed during a consultation, and versioned results.

Reference and critical limits are configured per test by the catalogue holders. Nothing is invented here:
a test with no limits set is never flagged. A result is never edited; an amendment adds a new version.
"""
import uuid

from simple_history.models import HistoricalRecords
from django.conf import settings
from django.db import models

from billing.models import Charge
from triage.models import Encounter


class TestCatalogue(models.Model):
    RESULT_TYPES = [
        ("NUMERIC", "Number with reference range"),
        ("POSITIVE_NEGATIVE", "Positive / negative"),
        ("TEXT", "Free text"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    specimen = models.CharField(max_length=60, blank=True)
    unit = models.CharField(max_length=20, blank=True)
    result_type = models.CharField(max_length=20, choices=RESULT_TYPES, default="NUMERIC")
    reference_text = models.CharField(max_length=120, blank=True,
                                      help_text="For non-numeric tests, e.g. 'Negative'. A different entry is flagged abnormal.")
    ref_low = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    ref_high = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    critical_low = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    critical_high = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} {self.name}"


class LabReferenceRange(models.Model):
    """Reference limits for one sex and age band. The first matching band is used; the test's own limits are the fallback."""
    SEX = [("ANY", "Any"), ("M", "Male"), ("F", "Female")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    test = models.ForeignKey(TestCatalogue, on_delete=models.PROTECT, related_name="reference_ranges")
    sex = models.CharField(max_length=3, choices=SEX, default="ANY")
    age_min_years = models.PositiveSmallIntegerField(default=0)
    age_max_years = models.PositiveSmallIntegerField(default=150)
    ref_low = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    ref_high = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    critical_low = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    critical_high = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)

    class Meta:
        ordering = ["test__name", "sex", "age_min_years"]


class LabPanel(models.Model):
    """Tests ordered together at one bundle price."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
    tests = models.ManyToManyField(TestCatalogue, related_name="panels", blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class LabOrder(models.Model):
    STATUS = [("ORDERED", "Ordered"), ("COLLECTED", "Collected"), ("RECEIVED", "Received"),
              ("RESULTED", "Result entered"), ("VERIFIED", "Verified"), ("RELEASED", "Released"),
              ("CANCELLED", "Cancelled")]
    OPEN_STATES = ["ORDERED", "COLLECTED", "RECEIVED", "RESULTED", "VERIFIED"]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="lab_orders")
    test = models.ForeignKey(TestCatalogue, on_delete=models.PROTECT, related_name="orders")
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    panel = models.ForeignKey(LabPanel, on_delete=models.PROTECT, null=True, blank=True, related_name="orders")
    indication = models.TextField(blank=True, default="")
    status = models.CharField(max_length=15, choices=STATUS, default="ORDERED", db_index=True)
    ordered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    ordered_at = models.DateTimeField(auto_now_add=True, db_index=True)
    sample_barcode = models.CharField(max_length=64, unique=True, null=True, blank=True)
    collected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    collected_at = models.DateTimeField(null=True, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    received_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    released_at = models.DateTimeField(null=True, blank=True)
    report = models.TextField(blank=True, default="",
                              help_text="Written interpretation. Required before verification.")
    report_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")
    report_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True, default="")
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ordered_at"]


class LabResult(models.Model):
    FLAG = [("NONE", "No flag"), ("NORMAL", "Normal"), ("LOW", "Low"), ("HIGH", "High"),
            ("CRITICAL_LOW", "Critical low"), ("CRITICAL_HIGH", "Critical high"),
            ("POSITIVE", "Positive"), ("NEGATIVE", "Negative"), ("ABNORMAL", "Abnormal")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(LabOrder, on_delete=models.PROTECT, related_name="results")
    version = models.PositiveSmallIntegerField(default=1)
    value_text = models.CharField(max_length=255)
    value_number = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    flag = models.CharField(max_length=15, choices=FLAG, default="NONE")
    amend_reason = models.TextField(blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["version"]
        constraints = [models.UniqueConstraint(fields=["order", "version"], name="lab_result_version_unique")]
