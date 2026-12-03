"""Surgery and theatre dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut, _per_day

from .models import SurgicalCase, SurgicalProcedure, Theatre, TheatreRecord


def cases_by_theatre(scope=None):
    labels, values = [], []
    for theatre in Theatre.objects.filter(active=True):
        labels.append(theatre.name)
        values.append(theatre.cases.count())
    return _bar(labels, values, "Cases per theatre")


def procedures_booked(scope=None):
    counts = Counter()
    for case in SurgicalCase.objects.select_related("procedure"):
        counts[case.procedure.name] += 1
    keys = [k for k, _ in counts.most_common(10)]
    return _bar(keys, [counts[k] for k in keys], "Most booked procedures (top 10)")


def cases_by_status(scope=None):
    labels = dict(SurgicalCase.STATUS)
    counts = Counter(SurgicalCase.objects.values_list("status", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Cases by status")


def cases_per_day(scope=None):
    labels, values = _per_day(SurgicalCase.objects.all(), "booked_at")
    return _bar(labels, values, "Cases booked per day")


def complications_by_flag(scope=None):
    counts = Counter("Complication recorded" if c else "No complication"
                     for c in TheatreRecord.objects.values_list("had_complication", flat=True))
    keys = ["No complication", "Complication recorded"]
    return _doughnut(keys, [counts.get(k, 0) for k in keys], "Theatre records by complication")


BUILDERS = {
    "cases_by_theatre": cases_by_theatre,
    "procedures_booked": procedures_booked,
    "cases_by_status": cases_by_status,
    "cases_per_day": cases_per_day,
    "complications_by_flag": complications_by_flag,
}
