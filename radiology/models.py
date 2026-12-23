"""
Radiology: the imaging catalogue, orders placed during a consultation, and versioned reports.
A report is never edited in place: an amendment adds a version. Critical findings are flagged by the
reporting radiologist; the flag is shown to the doctor and does not replace clinical notification.
"""
import uuid

from simple_history.models import HistoricalRecords
from django.conf import settings
from django.db import models

from billing.models import Charge
from triage.models import Encounter


class ImagingProcedure(models.Model):
    MODALITY = [("XR", "X-ray"), ("US", "Ultrasound"), ("CT", "CT"), ("MRI", "MRI"), ("MAMMO", "Mammography"),
                ("FLUORO", "Fluoroscopy"), ("OTHER", "Other")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    modality = models.CharField(max_length=10, choices=MODALITY)
    body_part = models.CharField(max_length=80, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
    uses_contrast = models.BooleanField(default=False, help_text="Iodinated or other contrast is given.")
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} {self.name}"


class ImagingOrder(models.Model):
    STATUS = [("ORDERED", "Ordered"), ("ARRIVED", "Arrived"), ("PERFORMED", "Performed"), ("REPORTED", "Reported"),
              ("VERIFIED", "Verified"), ("RELEASED", "Released"), ("CANCELLED", "Cancelled")]
    OPEN_STATES = ["ORDERED", "ARRIVED", "PERFORMED", "REPORTED", "VERIFIED"]
    PRIORITY = [("ROUTINE", "Routine"), ("URGENT", "Urgent")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="imaging_orders")
    procedure = models.ForeignKey(ImagingProcedure, on_delete=models.PROTECT, related_name="orders")
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    priority = models.CharField(max_length=10, choices=PRIORITY, default="ROUTINE")
    indication = models.TextField()
    body_side = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="ORDERED", db_index=True)
    ordered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    ordered_at = models.DateTimeField(auto_now_add=True, db_index=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    performed_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    credit_reason = models.CharField(max_length=300, blank=True)
    credit_approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                           related_name="+")
    credit_approved_at = models.DateTimeField(null=True, blank=True)
    unreported_alerted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["ordered_at"]


class ImagingStudy(models.Model):
    """The images taken for one order. A study holds an uploaded file (DICOM, PDF, PNG or JPEG) kept in private
    media, a reference to the imaging system (dicom_reference), or both. Uploaded files are never overwritten or
    deleted; a correction is a new study row."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(ImagingOrder, on_delete=models.PROTECT, related_name="studies")
    modality = models.CharField(max_length=10)
    dicom_reference = models.CharField(max_length=300, blank=True)
    file = models.FileField(upload_to="radiology/%Y/%m/", blank=True)
    file_sha256 = models.CharField(max_length=64, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["recorded_at"]


class ImagingReport(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(ImagingOrder, on_delete=models.PROTECT, related_name="reports")
    version = models.PositiveSmallIntegerField(default=1)
    findings = models.TextField()
    impression = models.TextField()
    critical = models.BooleanField(default=False, db_index=True)
    amend_reason = models.TextField(blank=True)
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reported_at = models.DateTimeField(auto_now_add=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    self_verified = models.BooleanField(default=False)
    verify_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["version"]
        constraints = [models.UniqueConstraint(fields=["order", "version"], name="imaging_report_version_unique")]
