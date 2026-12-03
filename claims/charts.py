"""Claims dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar

from .models import ClaimRecord


def claims_by_status(scope=None):
    labels = dict(ClaimRecord.STATUS)
    counts = Counter(ClaimRecord.objects.values_list("status", flat=True))
    keys = list(labels)
    return _bar([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "SHA claim records by status")


def claimed_vs_approved(scope=None):
    claims = ClaimRecord.objects.exclude(status__in=ClaimRecord.OPEN_STATES)
    claimed = sum(float(c.claimed_amount) for c in claims)
    approved = sum(float(c.approved_amount or 0) for c in claims)
    return _bar(["Claimed (decided claims)", "Approved"], [round(claimed, 2), round(approved, 2)],
                "KES claimed and approved on decided claims")


BUILDERS = {"claims_by_status": claims_by_status, "claimed_vs_approved": claimed_vs_approved}
