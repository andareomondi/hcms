"""Maternity dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut

from django.utils import timezone

from .models import ANCVisit, Delivery, LabourBed, LabourStay, NameCorrection, Newborn, Pregnancy, Vaccination
from .schedule import GRACE_WEEKS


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


def births_today(scope=None):
    today = timezone.localdate()
    counts = Counter(d.outcome for d in Delivery.objects.all() if timezone.localtime(d.delivered_at).date() == today)
    keys = [k for k, _ in Delivery.OUTCOME]
    return _doughnut([l for _, l in Delivery.OUTCOME], [counts.get(k, 0) for k in keys], "Births today by outcome")


def deliveries_per_week(scope=None):
    counts = Counter()
    for at in Delivery.objects.values_list("delivered_at", flat=True):
        year, week, _ = timezone.localtime(at).date().isocalendar()
        counts[f"{year}-W{week:02d}"] += 1
    labels = sorted(counts)
    return _bar(labels, [counts[l] for l in labels], "Deliveries per week")


def caesarean_rate(scope=None):
    counts = Counter("Caesarean" if t == "CAESAREAN" else "Other delivery"
                     for t in Delivery.objects.values_list("delivery_type", flat=True))
    keys = ["Caesarean", "Other delivery"]
    return _doughnut(keys, [counts.get(k, 0) for k in keys], "Caesarean share of deliveries")


def labour_occupancy(scope=None):
    beds = LabourBed.objects.filter(active=True).count()
    occupied = LabourStay.objects.filter(status="ACTIVE").count()
    return _doughnut(["Occupied", "Free"], [occupied, max(beds - occupied, 0)], "Labour beds")


def birth_weight_bands(scope=None):
    bands = [("Under 1.5 kg", 0, 1.5), ("1.5 to 2.5 kg", 1.5, 2.5), ("2.5 to 4.0 kg", 2.5, 4.0), ("Over 4.0 kg", 4.0, 99)]
    counts = Counter()
    for weight in Newborn.objects.exclude(birth_weight_kg=None).values_list("birth_weight_kg", flat=True):
        w = float(weight)
        for label, low, high in bands:
            if low <= w < high or (high == 99 and w >= low):
                counts[label] += 1
    labels = [b[0] for b in bands]
    return _bar(labels, [counts[l] for l in labels], "Birth weight bands")


def vaccinations_status(scope=None):
    today = timezone.localdate()
    counts = Counter()
    for given, due in Vaccination.objects.values_list("given_at", "due_date"):
        if given is not None:
            counts["Given"] += 1
        elif (today - due).days > GRACE_WEEKS * 7:
            counts["Overdue"] += 1
        else:
            counts["Due"] += 1
    keys = ["Due", "Given", "Overdue"]
    return _doughnut(keys, [counts.get(k, 0) for k in keys], "Vaccinations by status")


def name_corrections_by_status(scope=None):
    counts = Counter(NameCorrection.objects.values_list("status", flat=True))
    keys = [k for k, _ in NameCorrection.STATUS]
    return _bar([l for _, l in NameCorrection.STATUS], [counts.get(k, 0) for k in keys],
                "Newborn name corrections by status")


BUILDERS = {
    "pregnancies_by_status": pregnancies_by_status,
    "anc_visits_per_month": anc_visits_per_month,
    "deliveries_by_type": deliveries_by_type,
    "newborns_by_sex": newborns_by_sex,
    "births_today": births_today,
    "deliveries_per_week": deliveries_per_week,
    "caesarean_rate": caesarean_rate,
    "labour_occupancy": labour_occupancy,
    "birth_weight_bands": birth_weight_bands,
    "vaccinations_status": vaccinations_status,
    "name_corrections_by_status": name_corrections_by_status,
}
