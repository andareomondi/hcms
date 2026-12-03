"""
Triage and queue dashboard builders. Same contract as dashboards.charts: each takes a scope argument
(None for the whole system) and returns Chart.js config.
"""
from collections import Counter
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

import rules
from billing import services as billing

from .models import Encounter, QueueEntry, TriageVitals


def _bar(labels, values, title):
    """values is either a list of numbers (one series) or a list of (series name, numbers) pairs (several series)."""
    if values and isinstance(values[0], tuple):
        datasets = [{"label": name, "data": data} for name, data in values]
    else:
        datasets = [{"label": title, "data": values}]
    return {"type": "bar", "title": title, "data": {"labels": labels, "datasets": datasets}}


def _doughnut(labels, values, title):
    return {"type": "doughnut", "title": title,
            "data": {"labels": labels, "datasets": [{"label": title, "data": values}]}}


def _line(labels, values, title):
    return {"type": "line", "title": title,
            "data": {"labels": labels, "datasets": [{"label": title, "data": values}]}}


def _last_days(days=30):
    today = timezone.localdate()
    return [today - timedelta(days=i) for i in range(days - 1, -1, -1)]


def _per_day(queryset, field, days=30):
    counts = Counter(timezone.localtime(getattr(row, field)).date()
                     for row in queryset.only(field))
    dates = _last_days(days)
    return [d.strftime("%d %b") for d in dates], [counts.get(d, 0) for d in dates]


def encounters_by_type(scope):
    names = rules.encounter_types()
    counts = Counter(Encounter.objects.values_list("encounter_type", flat=True))
    labels = [names[code]["label"] for code in names]
    return _bar(labels, [counts.get(code, 0) for code in names], "Visits by type")


def encounters_per_day(scope):
    labels, values = _per_day(Encounter.objects.filter(opened_at__gte=timezone.now() - timedelta(days=30)), "opened_at")
    return _line(labels, values, "Visits opened per day (last 30 days)")


def queue_by_priority(scope):
    names = rules.queue_priorities()
    counts = Counter(QueueEntry.objects.filter(status__in=["WAITING", "IN_CONSULTATION"])
                     .values_list("priority", flat=True))
    return _doughnut([names[p] for p in names], [counts.get(p, 0) for p in names],
                     "Patients waiting or in consultation, by priority")


def queue_by_status(scope):
    rows = QueueEntry.objects.values("status").annotate(n=Count("id")).order_by("status")
    labels = [r["status"].replace("_", " ").title() for r in rows]
    return _bar(labels, [r["n"] for r in rows], "Queue entries by status")


def triage_recorded_per_day(scope):
    labels, values = _per_day(TriageVitals.objects.filter(
        recorded_at__gte=timezone.now() - timedelta(days=30)), "recorded_at")
    return _line(labels, values, "Triage recorded per day (last 30 days)")


def prepay_status(scope):
    """Gated visits (routine and pregnancy checkup) by whether payment has cleared them."""
    cleared = waiting = 0
    for enc in Encounter.objects.filter(status="OPEN"):
        if not billing.requires_prepay(enc.encounter_type):
            continue
        if billing.prepay_cleared(enc):
            cleared += 1
        else:
            waiting += 1
    return _doughnut(["Cleared", "Waiting for payment"], [cleared, waiting],
                     "Open gated visits by payment status")


BUILDERS = {
    "encounters_by_type": encounters_by_type,
    "encounters_per_day": encounters_per_day,
    "queue_by_priority": queue_by_priority,
    "queue_by_status": queue_by_status,
    "triage_recorded_per_day": triage_recorded_per_day,
    "prepay_status": prepay_status,
}
