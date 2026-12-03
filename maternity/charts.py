"""Maternity dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut

from .models import ANCVisit, Delivery, Newborn, Pregnancy


def pregnancies_by_status(scope=None):
    labels = dict(Pregnancy.STATUS)
    counts = Counter(Pregnancy.objects.values_list("status", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Pregnancies by status")


def anc_visits_per_month(scope=None):
    from django.utils import timezone
    today = timezone.localdate()
    months = []
    for i in range(11, -1, -1):
        year, month = today.year, today.month - i
        while month <= 0:
            month += 12
            year -= 1
        months.append((year, month))
    counts = Counter((v.visit_date.year, v.visit_date.month) for v in ANCVisit.objects.all())
    return _bar([f"{y}-{m:02d}" for y, m in months], [counts.get(k, 0) for k in months],
                "Antenatal visits per month (last 12)")


def deliveries_by_type(scope=None):
    labels = dict(Delivery.TYPE)
    counts = Counter(Delivery.objects.values_list("delivery_type", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Deliveries by type")


def newborns_by_sex(scope=None):
    labels = dict(Newborn.SEX)
    counts = Counter(Newborn.objects.values_list("sex", flat=True))
    keys = list(labels)
    return _doughnut([labels[k] for k in keys], [counts.get(k, 0) for k in keys], "Newborns by sex")


BUILDERS = {
    "pregnancies_by_status": pregnancies_by_status,
    "anc_visits_per_month": anc_visits_per_month,
    "deliveries_by_type": deliveries_by_type,
    "newborns_by_sex": newborns_by_sex,
}
