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


def backlog_by_modality(scope=None):
    from collections import Counter as _Counter
    counts = _Counter(ImagingOrder.objects.filter(status__in=ImagingOrder.OPEN_STATES)
                      .values_list("procedure__modality", flat=True))
    labels = [dict(ImagingProcedure.MODALITY).get(k, k) for k in counts]
    return _bar(labels, [("Open orders", list(counts.values()))], "Open scans waiting, by modality")


def cancellations_by_modality(scope=None):
    from collections import Counter as _Counter
    counts = _Counter(ImagingOrder.objects.filter(status="CANCELLED").values_list("procedure__modality", flat=True))
    labels = [dict(ImagingProcedure.MODALITY).get(k, k) for k in counts]
    return _bar(labels, [("Cancelled", list(counts.values()))], "Cancelled scans, by modality")


def turnaround_hours_by_modality(scope=None):
    """Average hours from ordering to release, per modality, for released scans."""
    totals, counts = {}, {}
    for order in ImagingOrder.objects.filter(status="RELEASED", released_at__isnull=False).select_related("procedure"):
        hours = (order.released_at - order.ordered_at).total_seconds() / 3600
        key = order.procedure.modality
        totals[key] = totals.get(key, 0) + hours
        counts[key] = counts.get(key, 0) + 1
    keys = sorted(totals)
    labels = [dict(ImagingProcedure.MODALITY).get(k, k) for k in keys]
    values = [round(totals[k] / counts[k], 1) for k in keys]
    return _bar(labels, values, "Average hours from order to release, by modality")


BUILDERS.update({
    "backlog_by_modality": backlog_by_modality,
    "cancellations_by_modality": cancellations_by_modality,
    "turnaround_hours_by_modality": turnaround_hours_by_modality,
})
