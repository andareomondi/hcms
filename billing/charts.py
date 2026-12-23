"""
Billing dashboard builders. Same contract as dashboards.charts: scope is None for the whole system.
Amounts are KES. Charges and payments are counted on the rows as recorded; reversals are negative.
"""
from collections import Counter
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from triage.charts import _bar, _doughnut, _line, _per_day

from .models import Charge, Payment, Refund


def charges_by_status(scope):
    counts = Counter(Charge.objects.values_list("status", flat=True))
    keys = ["PROVISIONAL", "APPROVED", "VOIDED"]
    labels = ["Awaiting approval", "Approved", "Voided"]
    return _doughnut(labels, [counts.get(k, 0) for k in keys], "Charges by status")


def billed_by_service(scope):
    rows = (Charge.objects.filter(status="APPROVED", kind__in=["CONSULTATION", "SERVICE"])
            .values("item_code").annotate(total=Sum("amount")).order_by("item_code"))
    labels = [r["item_code"] or "Other" for r in rows]
    return _bar(labels, [float(r["total"] or 0) for r in rows], "Approved billing by service (KES)")


def payments_by_method(scope):
    counts = Counter(Payment.objects.values_list("method", flat=True))
    names = dict(Payment.METHOD)
    keys = list(names)
    return _doughnut([names[k] for k in keys], [counts.get(k, 0) for k in keys], "Payments by method")


def payments_per_day(scope):
    labels, values = _per_day(Payment.objects.filter(recorded_at__gte=timezone.now() - timedelta(days=30)),
                              "recorded_at")
    return _line(labels, values, "Payments recorded per day (last 30 days)")


def refunds_per_month(scope):
    buckets = Counter(timezone.localtime(r.paid_at).strftime("%Y-%m") for r in Refund.objects.all())
    labels = sorted(buckets)
    return _line(labels, [buckets[k] for k in labels], "Refunds paid per month")


def price_changes_per_month(scope):
    from .prices import history_models
    buckets = Counter(timezone.localtime(r.history_date).strftime("%Y-%m")
                      for model in history_models() for r in model.objects.all())
    labels = sorted(buckets)
    return _line(labels, [buckets[k] for k in labels], "Price changes per month")


def aged_debtors(scope=None):
    """Money owed by visits, grouped by the age of the oldest approved charge still unpaid."""
    from django.utils import timezone
    from triage.models import Encounter
    from . import services as bs
    buckets = {"0-30 days": 0, "31-60 days": 0, "61-90 days": 0, "Over 90 days": 0}
    today = timezone.localdate()
    for encounter in Encounter.objects.filter(charges__status="APPROVED", charges__amount__gt=0).distinct():
        owing = bs.balance(encounter)
        if owing <= 0:
            continue
        oldest = encounter.charges.filter(status="APPROVED", amount__gt=0).order_by("approved_at").first()
        age = (today - timezone.localtime(oldest.approved_at).date()).days if oldest and oldest.approved_at else 0
        key = "0-30 days" if age <= 30 else "31-60 days" if age <= 60 else "61-90 days" if age <= 90 else "Over 90 days"
        buckets[key] += float(owing)
    return _bar(list(buckets), [round(v, 2) for v in buckets.values()], "Aged debtors (KES owed)")


def revenue_by_service(scope=None):
    """What has actually been collected, by service. Comes from payment allocations, not from charges."""
    from .models import PaymentAllocation
    rows = (PaymentAllocation.objects.values("charge__item_code")
            .annotate(total=Sum("amount")).order_by("charge__item_code"))
    labels = [r["charge__item_code"] or "Other" for r in rows]
    return _bar(labels, [float(r["total"] or 0) for r in rows], "Collected by service (KES)")


def discounts_per_month(scope=None):
    from .models import Discount
    counts = Counter(d.strftime("%Y-%m") for d in Discount.objects.values_list("granted_at", flat=True))
    labels = sorted(counts)
    return _bar(labels, [counts[k] for k in labels], "Discounts granted per month")


def refund_requests_by_status(scope=None):
    from .models import RefundRequest
    counts = Counter(RefundRequest.objects.values_list("status", flat=True))
    keys = [k for k, _ in RefundRequest.STATUS]
    return _doughnut([label for _, label in RefundRequest.STATUS], [counts.get(k, 0) for k in keys],
                     "Refund requests by status")


BUILDERS = {
    "aged_debtors": aged_debtors,
    "revenue_by_service": revenue_by_service,
    "discounts_per_month": discounts_per_month,
    "refund_requests_by_status": refund_requests_by_status,
    "charges_by_status": charges_by_status,
    "billed_by_service": billed_by_service,
    "payments_by_method": payments_by_method,
    "payments_per_day": payments_per_day,
    "refunds_per_month": refunds_per_month,
    "price_changes_per_month": price_changes_per_month,
}
