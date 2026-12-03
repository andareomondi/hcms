"""Nursing dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _per_day

from .models import Administration, Observation


def observations_per_day(scope=None):
    labels, values = _per_day(Observation.objects.all(), "recorded_at")
    return _bar(labels, values, "Observation sets per day")


def administrations_by_outcome(scope=None):
    labels = dict(Administration.OUTCOME)
    counts = Counter(Administration.objects.values_list("outcome", flat=True))
    keys = list(labels)
    return _bar([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Medicine doses by outcome")


BUILDERS = {
    "observations_per_day": observations_per_day,
    "administrations_by_outcome": administrations_by_outcome,
}
