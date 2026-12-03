"""Ward dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut, _per_day

from .models import Admission, Bed, BedStatusLog, Transfer, Ward


def occupancy_by_ward(scope=None):
    labels, occupied, total = [], [], []
    for ward in Ward.objects.filter(active=True):
        beds = list(ward.beds.all())
        labels.append(ward.name)
        occupied.append(sum(1 for b in beds if b.status == "OCCUPIED"))
        total.append(len(beds))
    return {"type": "bar", "title": "Occupied beds by ward",
            "data": {"labels": labels, "datasets": [
                {"label": "Occupied", "data": occupied}, {"label": "Beds", "data": total}]}}


def bed_status(scope=None):
    labels = dict(Bed.STATUS)
    counts = Counter(Bed.objects.values_list("status", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Beds by status")


def bed_changes_per_day(scope=None):
    labels, values = _per_day(BedStatusLog.objects.all(), "changed_at")
    return _bar(labels, values, "Bed status changes per day")


def admissions_per_day(scope=None):
    labels, values = _per_day(Admission.objects.all(), "admitted_at")
    return _bar(labels, values, "Admissions per day")


def admissions_by_type(scope=None):
    labels = dict(Admission.TYPE)
    counts = Counter(Admission.objects.values_list("admission_type", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Admissions by type")


def transfers_per_day(scope=None):
    labels, values = _per_day(Transfer.objects.all(), "transferred_at")
    return _bar(labels, values, "Transfers per day")


def bed_types_occupancy(scope=None):
    from .models import BedType
    labels, values = [], []
    for bt in BedType.objects.all():
        labels.append(bt.name)
        values.append(Bed.objects.filter(bed_type=bt, status="OCCUPIED").count())
    return _bar(labels, values, "Occupied beds by bed type")


def bed_days_per_day(scope=None):
    from datetime import timedelta
    from django.utils import timezone
    from .models import BedDay
    today = timezone.localdate()
    days = [today - timedelta(days=i) for i in range(29, -1, -1)]
    counts = Counter(BedDay.objects.filter(day__gte=days[0]).values_list("day", flat=True))
    return _bar([d.strftime("%d %b") for d in days], [counts.get(d, 0) for d in days], "Bed-days charged per day")


BUILDERS = {
    "bed_types_occupancy": bed_types_occupancy,
    "bed_days_per_day": bed_days_per_day,
    "occupancy_by_ward": occupancy_by_ward,
    "bed_status": bed_status,
    "bed_changes_per_day": bed_changes_per_day,
    "admissions_per_day": admissions_per_day,
    "admissions_by_type": admissions_by_type,
    "transfers_per_day": transfers_per_day,
}
