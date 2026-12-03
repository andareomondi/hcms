"""Radiology dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut, _per_day

from .models import ImagingOrder, ImagingProcedure, ImagingReport


def procedures_by_modality(scope=None):
    labels = dict(ImagingProcedure.MODALITY)
    counts = Counter(ImagingProcedure.objects.filter(active=True).values_list("modality", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Active procedures by modality")


def imaging_by_status(scope=None):
    labels = dict(ImagingOrder.STATUS)
    counts = Counter(ImagingOrder.objects.values_list("status", flat=True))
    keys = list(labels)
    return _bar([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Imaging orders by status")


def imaging_per_day(scope=None):
    labels, values = _per_day(ImagingOrder.objects.all(), "ordered_at")
    return _bar(labels, values, "Imaging orders per day")


def reports_by_critical(scope=None):
    counts = Counter("Critical finding" if c else "No critical finding"
                     for c in ImagingReport.objects.values_list("critical", flat=True))
    keys = ["No critical finding", "Critical finding"]
    return _doughnut(keys, [counts.get(k, 0) for k in keys], "Reports by critical flag")


BUILDERS = {
    "procedures_by_modality": procedures_by_modality,
    "imaging_by_status": imaging_by_status,
    "imaging_per_day": imaging_per_day,
    "reports_by_critical": reports_by_critical,
}
