"""
Billing dashboard builders. Same contract as dashboards.charts: scope is None for the whole system.
Amounts are KES. Charges and payments are counted on the rows as recorded; reversals are negative.
"""
from collections import Counter
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from triage.charts import _bar, _doughnut, _line, _per_day

from .models import Charge, Payment, PriceItem, PriceRevision, Refund


def charges_by_status(scope):
    counts = Counter(Charge.objects.values_list("status", flat=True))
    keys = ["PROVISIONAL", "APPROVED", "VOIDED"]
    labels = ["Awaiting approval", "Approved", "Voided"]
    return _doughnut(labels, [counts.get(k, 0) for k in keys], "Charges by status")


def billed_by_service(scope):
    rows = (Charge.objects.filter(status="APPROVED", kind__in=["CONSULTATION", "SERVICE"])
            .values("price_item__name").annotate(total=Sum("amount")).order_by("price_item__name"))
    labels = [r["price_item__name"] or "Other" for r in rows]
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
    buckets = Counter(timezone.localtime(r.changed_at).strftime("%Y-%m") for r in PriceRevision.objects.all())
    labels = sorted(buckets)
    return _line(labels, [buckets[k] for k in labels], "Price changes per month")


BUILDERS = {
    "charges_by_status": charges_by_status,
    "billed_by_service": billed_by_service,
    "payments_by_method": payments_by_method,
    "payments_per_day": payments_per_day,
    "refunds_per_month": refunds_per_month,
    "price_changes_per_month": price_changes_per_month,
}
