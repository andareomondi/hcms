"""
Billing ledger. Prices are kept with their history. Charges are approved before they can be paid.
A reversal is a new charge with a negative amount that points at the original charge, so partial
corrections never edit an earlier row. Payments and refunds are append-only.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from triage.models import Encounter


class PriceItem(models.Model):
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.CheckConstraint(condition=Q(amount__gte=0), name="price_not_negative")]

    def __str__(self):
        return f"{self.name} KES {self.amount}"


class PriceRevision(models.Model):
    """Append-only history of every price. The latest row for an item is its price."""

    item = models.ForeignKey(PriceItem, on_delete=models.PROTECT, related_name="revisions")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=300)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+",
                                   null=True, blank=True)  # null only for the starting tariff
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-changed_at"]


class Charge(models.Model):
    STATUS = [("PROVISIONAL", "Provisional"), ("APPROVED", "Approved"), ("VOIDED", "Voided")]
    KIND = [("CONSULTATION", "Consultation"), ("SERVICE", "Service"), ("REVERSAL", "Reversal")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="charges")
    price_item = models.ForeignKey(PriceItem, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=20, choices=KIND, db_index=True)
    description = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reversal_of = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="reversals")
    status = models.CharField(max_length=15, choices=STATUS, default="PROVISIONAL", db_index=True)
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(reversal_of__isnull=True, amount__gt=0) | Q(reversal_of__isnull=False, amount__lt=0)),
                name="charge_sign_matches_kind"),
        ]


class ReceiptCounter(models.Model):
    """Single row that hands out receipt numbers in order."""

    key = models.CharField(max_length=20, primary_key=True)
    value = models.PositiveIntegerField(default=0)


class Payment(models.Model):
    """Append-only. A mistake is corrected by a reversal and a refund, never by editing a payment."""

    METHOD = [("CASH", "Cash"), ("MPESA", "M-Pesa")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt_number = models.CharField(max_length=24, unique=True)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=10, choices=METHOD, db_index=True)
    reference = models.CharField(max_length=60, blank=True)
    PAYER = [("SELF", "The patient"), ("OTHER", "Another adult")]

    payer_type = models.CharField(max_length=10, choices=PAYER, default="SELF")
    payer_name = models.CharField(max_length=150, blank=True)
    payer_relationship = models.CharField(max_length=60, blank=True)
    payer_id_number = models.CharField(max_length=40, blank=True)
    payer_phone = models.CharField(max_length=20, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive")]

    @property
    def payer_display(self):
        if self.payer_type == "OTHER":
            return f"{self.payer_name} ({self.payer_relationship})"
        return "The patient"


class Refund(models.Model):
    """Append-only. Money paid back to the patient. Only possible when the patient has overpaid."""

    METHOD = [("CASH", "Cash"), ("MPESA", "M-Pesa")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    method = models.CharField(max_length=10, choices=METHOD)
    reference = models.CharField(max_length=60, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    paid_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-paid_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="refund_amount_positive")]


class BillingAccount(models.Model):
    """One running balance per patient. Refreshed by every posting that changes what is owed."""

    patient = models.OneToOneField("patients.Patient", on_delete=models.PROTECT, related_name="billing_account")
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    updated_at = models.DateTimeField(auto_now=True)


class PaymentAllocation(models.Model):
    """One payment spread across the charges it settles, oldest first. Append-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="allocation_positive")]


class Discount(models.Model):
    """Reduces one approved charge. Granted by the billing lead only, with a reason. Append-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="discounts")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    granted_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="discount_positive")]


class RefundRequest(models.Model):
    """
    Two-person refund. The officer who requests cannot approve it. The billing lead approves. A third
    person, not the requester nor the approver, confirms the payout, which then creates the Refund row.
    """

    STATUS = [("PENDING", "Waiting for approval"), ("APPROVED", "Approved, waiting for payout"),
              ("PAID", "Paid"), ("REJECTED", "Rejected")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="refund_requests")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    method = models.CharField(max_length=10, choices=Refund.METHOD)
    reference = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="PENDING", db_index=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    refund = models.OneToOneField(Refund, on_delete=models.PROTECT, null=True, blank=True, related_name="request")

    class Meta:
        ordering = ["-requested_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="refund_request_positive")]
