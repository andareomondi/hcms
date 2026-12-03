"""
Internal SHA claim record rules. The claim amount is the billed (approved) total of the visit. A decision is
recorded from the SHA response entered by hand. Only one open claim may exist per visit.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from billing import services as billing
from core.audit import log_action
from patients.services import require
from rules import Cap

from .models import ClaimRecord

ZERO = Decimal("0.00")


def _money(value, label, errors):
    try:
        amount = Decimal(str(value).strip())
    except Exception:
        errors[label] = "Enter an amount."
        return None
    if not amount.is_finite() or amount < ZERO:
        errors[label] = "Enter an amount of zero or more."
        return None
    return amount.quantize(Decimal("0.01"))


@transaction.atomic
def prepare(actor, encounter, member_number):
    require(actor, Cap.CLAIM_MANAGE)
    member = (member_number or "").strip()
    if not member:
        raise ValidationError({"member_number": "Enter the SHA member number."})
    amount = billing.billed(encounter)
    if amount <= ZERO:
        raise ValidationError("No approved charges on this visit yet. Approve the bill before preparing a claim.")
    try:
        with transaction.atomic():
            claim = ClaimRecord.objects.create(encounter=encounter, member_number=member[:40],
                                               claimed_amount=amount, prepared_by=actor)
    except IntegrityError:
        raise ValidationError("This visit already has an open claim.")
    log_action(actor, "claims.prepared", encounter.patient,
               {"description": f"SHA claim record prepared for KES {amount}."})
    return claim


@transaction.atomic
def submit(actor, claim):
    require(actor, Cap.CLAIM_MANAGE)
    claim = ClaimRecord.objects.select_for_update().get(pk=claim.pk)
    if claim.status != "DRAFT":
        raise ValidationError("Only a draft claim can be marked submitted.")
    claim.status, claim.submitted_at = "SUBMITTED", timezone.now()
    claim.save(update_fields=["status", "submitted_at"])
    log_action(actor, "claims.submitted", claim.encounter.patient,
               {"description": "Claim marked submitted (recorded here; not transmitted by HCMS)."})
    return claim


@transaction.atomic
def decide(actor, claim, decision, approved_amount="", reason=""):
    require(actor, Cap.CLAIM_MANAGE)
    claim = ClaimRecord.objects.select_for_update().get(pk=claim.pk)
    if claim.status != "SUBMITTED":
        raise ValidationError("Only a submitted claim can be decided.")
    if decision == "APPROVED":
        claim.status, claim.approved_amount = "APPROVED", claim.claimed_amount
    elif decision == "PARTLY_APPROVED":
        errors = {}
        amount = _money(approved_amount, "approved_amount", errors)
        if errors:
            raise ValidationError(errors)
        if amount is None or not ZERO < amount < claim.claimed_amount:
            raise ValidationError({"approved_amount": "Partly approved must be more than zero and less than the claim."})
        claim.status, claim.approved_amount = "PARTLY_APPROVED", amount
    elif decision == "REJECTED":
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError({"rejection_reason": "Record the reason for rejection."})
        claim.status, claim.approved_amount, claim.rejection_reason = "REJECTED", ZERO, reason[:2000]
    else:
        raise ValidationError("Choose approved, partly approved or rejected.")
    claim.decided_at = timezone.now()
    claim.save()
    log_action(actor, "claims.decided", claim.encounter.patient,
               {"description": f"SHA claim {claim.get_status_display().lower()}: KES {claim.approved_amount}."})
    return claim


@transaction.atomic
def correct(actor, claim, member_number, reason):
    """A rejected claim is corrected and goes back to draft, with the reason recorded."""
    require(actor, Cap.CLAIM_MANAGE)
    claim = ClaimRecord.objects.select_for_update().get(pk=claim.pk)
    if claim.status != "REJECTED":
        raise ValidationError("Only a rejected claim can be corrected.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say what was corrected."})
    member = (member_number or "").strip() or claim.member_number
    claim.member_number = member[:40]
    claim.status, claim.submitted_at, claim.decided_at, claim.approved_amount = "DRAFT", None, None, None
    claim.rejection_reason = f"Corrected: {reason}"
    claim.save()
    log_action(actor, "claims.corrected", claim.encounter.patient, {"description": f"Claim corrected: {reason}"})
    return claim
