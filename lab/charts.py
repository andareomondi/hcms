"""
Laboratory dashboard builders. Same contract as dashboards.charts: each takes a scope argument
(None for the whole system) and returns Chart.js config.
"""
from collections import Counter

from triage.charts import _bar, _doughnut, _per_day

from .models import LabOrder, LabResult, TestCatalogue

STATUS_LABELS = dict(LabOrder.STATUS)
FLAG_LABELS = dict(LabResult.FLAG)


def _counted(queryset, field, labels):
    counts = Counter(getattr(row, field) for row in queryset)
    keys = list(labels)
    return [labels[k] for k in keys], [counts.get(k, 0) for k in keys]


def lab_orders_by_status(scope=None):
    labels, values = _counted(LabOrder.objects.all(), "status", STATUS_LABELS)
    return _doughnut(labels, values, "Lab orders by status")


def lab_orders_per_day(scope=None):
    labels, values = _per_day(LabOrder.objects.all(), "ordered_at")
    return _bar(labels, values, "Lab orders per day")


def lab_flags_by_kind(scope=None):
    labels, values = _counted(LabResult.objects.all(), "flag", FLAG_LABELS)
    return _bar(labels, values, "Lab results by flag")


def tests_by_specimen(scope=None):
    counts = Counter(t.specimen or "Not set" for t in TestCatalogue.objects.filter(active=True))
    keys = sorted(counts)
    return _doughnut(keys, [counts[k] for k in keys], "Active tests by specimen")


BUILDERS = {
    "lab_orders_by_status": lab_orders_by_status,
    "lab_orders_per_day": lab_orders_per_day,
    "lab_flags_by_kind": lab_flags_by_kind,
    "tests_by_specimen": tests_by_specimen,
}
