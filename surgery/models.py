"""
Surgery: theatres, the procedure catalogue, bookings made from a consultation, the pre-operative checklist,
and the theatre record. A case cannot start until the checklist is complete. Cancelled or postponed cases
keep their provisional charge; billing voids it (only the billing officer can void).
"""
import uuid

from simple_history.models import HistoricalRecords
from django.conf import settings
from django.db import models
from django.db.models import Q

from billing.models import Charge
from triage.models import Encounter


CANCEL_REASONS = [("PATIENT_UNFIT", "Patient unfit or medically unstable"),
                  ("PATIENT_DECLINED", "Patient declined or withdrew consent"),
                  ("NO_BED", "No bed available after surgery"),
                  ("NO_THEATRE", "Theatre or equipment unavailable"),
                  ("NO_STAFF", "Required staff unavailable"),
                  ("NOT_FASTED", "Patient not fasted"),
                  ("ERROR", "Booking error"),
                  ("OTHER", "Other (describe)")]

COMPLICATION_KINDS = [("BLEEDING", "Haemorrhage or bleeding"), ("INFECTION", "Surgical site infection"),
                      ("ANAESTHETIC", "Anaesthetic complication"), ("ORGAN_INJURY", "Injury to organ or structure"),
                      ("TRANSFUSION", "Transfusion reaction"), ("CARDIAC", "Cardiac event"),
                      ("RESPIRATORY", "Respiratory event"), ("OTHER", "Other (describe)")]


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
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                help_text="Price for one unit. Empty means not billable yet.")
    history = HistoricalRecords()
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
    # Pre-operative vitals (v1 PreOpCheck). Written once, before the case starts; blank means not measured.
    # Pulse and systolic pressure are required (v1). Ranges are the triage ranges in rules.TRIAGE_VITALS.
    pre_op_temperature_c = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    pre_op_pulse_bpm = models.PositiveSmallIntegerField(null=True, blank=True)
    pre_op_systolic_mmhg = models.PositiveSmallIntegerField(null=True, blank=True)
    pre_op_diastolic_mmhg = models.PositiveSmallIntegerField(null=True, blank=True)
    pre_op_respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    pre_op_spo2_percent = models.PositiveSmallIntegerField(null=True, blank=True)
    pre_op_weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    pre_op_recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
                                           blank=True, related_name="+")
    pre_op_recorded_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default="BOOKED", db_index=True)
    status_reason = models.TextField(blank=True)
    reason_code = models.CharField(max_length=20, choices=CANCEL_REASONS, blank=True)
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
    # Theatre checkpoints (v1 TheatreRecord), each stamped when recorded and in this order.
    time_out_at = models.DateTimeField(null=True, blank=True)
    time_out_note = models.TextField(blank=True, default="")
    # Set only when an emergency case started while payment was still owing (v1 rule: at least 20 characters).
    emergency_start_reason = models.TextField(blank=True, default="")
    incision_at = models.DateTimeField(null=True, blank=True)
    closure_at = models.DateTimeField(null=True, blank=True)
    sign_out_at = models.DateTimeField(null=True, blank=True)
    sign_out_note = models.TextField(blank=True, default="")
    ended_at = models.DateTimeField(null=True, blank=True)
    procedure_performed = models.TextField(blank=True)
    findings = models.TextField(blank=True)
    had_complication = models.BooleanField(default=False)
    complications = models.TextField(blank=True)
    anaesthesia_type = models.CharField(max_length=80, blank=True)
    anaesthetist = models.CharField(max_length=120, blank=True)
    recovery_disposition = models.CharField(max_length=16, choices=RECOVERY, blank=True)
    recovery_notes = models.TextField(blank=True)
    post_op_bed = models.ForeignKey("wards.Bed", on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now=True)


class SurgicalConsent(models.Model):
    """Signed consent form, stored encrypted-at-rest on the private media volume."""
    # Who signed, as in v1. Blank only on consents recorded before this field existed.
    RELATIONSHIP_CHOICES = [("SELF", "The patient"), ("PARENT", "Parent"), ("LEGAL_GUARDIAN", "Legal guardian"),
                            ("OTHER", "Other")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.OneToOneField(SurgicalCase, on_delete=models.PROTECT, related_name="consent")
    form = models.FileField(upload_to="surgical_consent/%Y/%m/")
    signed_by_name = models.CharField(max_length=120)
    relationship = models.CharField(max_length=20, choices=RELATIONSHIP_CHOICES, blank=True, default="")
    # The name the signer types as their signature. Must match signed_by_name (v1).
    typed_signature = models.CharField(max_length=160, blank=True, default="")
    witnessed_by = models.CharField(max_length=120)
    signed_at = models.DateTimeField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)


class SurgicalTeamMember(models.Model):
    ROLES = [("SURGEON", "Surgeon"), ("ASSISTANT", "Assistant surgeon"), ("ANAESTHETIST", "Anaesthetist"),
             ("SCRUB", "Scrub nurse"), ("CIRCULATOR", "Circulating nurse")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(SurgicalCase, on_delete=models.PROTECT, related_name="team")
    role = models.CharField(max_length=12, choices=ROLES)
    name = models.CharField(max_length=120)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                             related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)


class AnaestheticEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(SurgicalCase, on_delete=models.PROTECT, related_name="anaesthetic_events")
    at = models.DateTimeField()
    event = models.CharField(max_length=300)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]


class RecoveryObservation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(SurgicalCase, on_delete=models.PROTECT, related_name="recovery_observations")
    at = models.DateTimeField()
    pulse = models.PositiveSmallIntegerField(null=True, blank=True)
    systolic = models.PositiveSmallIntegerField(null=True, blank=True)
    diastolic = models.PositiveSmallIntegerField(null=True, blank=True)
    spo2 = models.PositiveSmallIntegerField(null=True, blank=True)
    pain_score = models.PositiveSmallIntegerField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]


class SurgicalComplication(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(SurgicalCase, on_delete=models.PROTECT, related_name="complication_entries")
    kind = models.CharField(max_length=16, choices=COMPLICATION_KINDS)
    description = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)


class SurgicalSignOff(models.Model):
    """Surgeon and anaesthetist each sign off once, and must be two different people."""
    ROLES = [("SURGEON", "Surgeon"), ("ANAESTHETIST", "Anaesthetist")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(SurgicalCase, on_delete=models.PROTECT, related_name="sign_offs")
    role = models.CharField(max_length=12, choices=ROLES)
    signed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    signed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["case", "role"], name="surgery_one_signoff_per_role")]


class TheatreStockItem(models.Model):
    """Theatre consumables catalogue. Mirrors pharmacy stock: batches with expiry, append-only movements."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=20, default="each")
    reorder_level = models.PositiveIntegerField(default=5)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} {self.name}"


class TheatreStockBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(TheatreStockItem, on_delete=models.PROTECT, related_name="batches")
    batch_number = models.CharField(max_length=40)
    expiry_date = models.DateField()
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date"]
        constraints = [models.UniqueConstraint(fields=["item", "batch_number"], name="theatre_batch_unique")]


class TheatreStockMovement(models.Model):
    KIND = [("RECEIPT", "Receipt"), ("USE", "Used in theatre"), ("ADJUST", "Adjustment"),
            ("WRITE_OFF", "Write-off")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(TheatreStockBatch, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=10, choices=KIND, db_index=True)
    quantity = models.IntegerField()
    reason = models.TextField(blank=True)
    case = models.ForeignKey(SurgicalCase, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=~Q(quantity=0), name="theatre_movement_nonzero")]
