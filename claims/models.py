"""
SHA claim records. These are INTERNAL records of claims prepared, submitted and decided. Nothing here connects
to SHA; submission is recorded by hand after it has been made. Amounts come from approved charges on the visit.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from triage.models import Encounter


class ClaimRecord(models.Model):
    SCHEME = [("SHA", "SHA")]
    STATUS = [("DRAFT", "Draft"), ("SUBMITTED", "Submitted"), ("APPROVED", "Approved"),
              ("PARTLY_APPROVED", "Partly approved"), ("REJECTED", "Rejected")]
    OPEN_STATES = ["DRAFT", "SUBMITTED"]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="claims")
    scheme = models.CharField(max_length=10, choices=SCHEME, default="SHA")
    member_number = models.CharField(max_length=40)
    claimed_amount = models.DecimalField(max_digits=12, decimal_places=2)
    approved_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="DRAFT", db_index=True)
    rejection_reason = models.TextField(blank=True)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    prepared_at = models.DateTimeField(auto_now_add=True, db_index=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-prepared_at"]
        constraints = [
            models.UniqueConstraint(fields=["encounter"], condition=Q(status__in=["DRAFT", "SUBMITTED"]),
                                    name="one_open_claim_per_visit"),
            models.CheckConstraint(condition=Q(claimed_amount__gte=0), name="claim_amount_not_negative"),
        ]
