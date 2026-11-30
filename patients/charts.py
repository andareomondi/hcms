"""
Patient dashboard builders. Each takes the same scope argument as dashboards.charts and returns Chart.js config.
Counts use the current row of each versioned record (superseded rows are history, not counted).
"""
from collections import Counter
from datetime import date, timedelta

from django.utils import timezone

import rules

from .models import (Patient, PatientAllergy, PatientAllergyStatus, PatientChangeRequest, PatientConsent, PatientContact, PatientDeath,
                     PatientIdentifier, PatientProfile, PatientStatusChange, PossibleDuplicate)
from .services import age_on, is_minor


def _bar(labels, values, title, label=None):
    return {"type": "bar", "title": title,
            "data": {"labels": labels, "datasets": [{"label": label or title, "data": values}]}}


def _doughnut(labels, values, title):
    return {"type": "doughnut", "title": title,
            "data": {"labels": labels, "datasets": [{"label": title, "data": values}]}}


def _line(labels, values, title):
    return {"type": "line", "title": title,
            "data": {"labels": labels, "datasets": [{"label": title, "data": values}]}}


def _labelled(counter, catalogue_name):
    names = rules.catalogue(catalogue_name)
    keys = list(names) or list(counter)
    return [names.get(k, k) for k in keys], [counter.get(k, 0) for k in keys]


def _current_profiles():
    return PatientProfile.objects.filter(superseded_at__isnull=True)


def _latest_status(model, key, status_field="status", order="-changed_at"):
    """Latest row per patient (or per allergy) from an append-only table."""
    latest = {}
    for row in model.objects.order_by(key, order).values(key, status_field):
        latest.setdefault(row[key], row[status_field])
    return latest


def registered_per_day(scope):
    days = 30
    since = timezone.now() - timedelta(days=days)
    buckets = Counter(timezone.localtime(r.changed_at).strftime("%d %b")
                      for r in PatientStatusChange.objects.filter(reason="Registered", changed_at__gte=since))
    labels = [(timezone.localdate() - timedelta(days=i)).strftime("%d %b") for i in range(days - 1, -1, -1)]
    return _line(labels, [buckets.get(k, 0) for k in labels], "Patients registered per day (last 30 days)")


def by_sex(scope):
    counts = Counter(_current_profiles().values_list("sex", flat=True))
    labels, values = _labelled(counts, "PATIENT_SEXES")
    return _doughnut(labels, values, "Patients by sex")


def by_age_band(scope):
    bands = [("Under 5", 0, 4), ("5 to 17", 5, 17), ("18 to 39", 18, 39), ("40 to 64", 40, 64), ("65 and over", 65, 200)]
    counts = Counter()
    today = timezone.localdate()
    for dob in _current_profiles().values_list("date_of_birth", flat=True):
        age = age_on(dob, today)
        for label, low, high in bands:
            if low <= age <= high:
                counts[label] += 1
                break
    return _bar([b[0] for b in bands], [counts.get(b[0], 0) for b in bands], "Patients by age band")


def adult_minor(scope):
    counts = Counter("Minor" if is_minor(dob) else "Adult"
                     for dob in _current_profiles().values_list("date_of_birth", flat=True))
    labels = ["Adult", "Minor"]
    return _doughnut(labels, [counts.get(l, 0) for l in labels], "Adults and minors")


def identifier_coverage(scope):
    total = Patient.objects.count()
    with_id = PatientIdentifier.objects.filter(superseded_at__isnull=True).values("patient").distinct().count()
    return _doughnut(["With an identifier", "No identifier"], [with_id, max(total - with_id, 0)],
                     "Patients with a national ID, birth certificate or passport")


def contact_coverage(scope):
    total = Patient.objects.count()
    with_phone = PatientContact.objects.filter(superseded_at__isnull=True).values("patient").distinct().count()
    return _doughnut(["With a phone number", "No phone number"], [with_phone, max(total - with_phone, 0)],
                     "Patients with a phone number")


def by_status(scope):
    latest = _latest_status(PatientStatusChange, "patient_id")
    counts = Counter(latest.values())
    labels, values = _labelled(counts, "PATIENT_STATUSES")
    return _doughnut(labels, values, "Patients by record status")


def consents_by_status(scope):
    latest = _latest_status(PatientConsent, "patient_id", order="-recorded_at")
    counts = Counter(latest.values())
    labels, values = _labelled(counts, "CONSENT_STATUSES")
    return _bar(labels, values, "Consent by status (latest per patient)")


def duplicates_by_status(scope):
    counts = Counter(PossibleDuplicate.objects.values_list("status", flat=True))
    labels = ["Open", "Resolved"]
    return _bar(labels, [counts.get("OPEN", 0), counts.get("RESOLVED", 0)], "Possible duplicates for review")


def death_requests_by_status(scope):
    counts = Counter(PatientChangeRequest.objects.filter(change_type="DEATH").values_list("status", flat=True))
    labels, values = _labelled(counts, "CHANGE_STATUSES")
    return _bar(labels, values, "Death records by approval status")


def deaths_per_month(scope):
    today = timezone.localdate()
    months = []
    for i in range(11, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0:
            m += 12
            y -= 1
        months.append((y, m))
    counts = Counter((d.year, d.month) for d in PatientDeath.objects.values_list("deceased_on", flat=True)
                     if d >= date(months[0][0], months[0][1], 1))
    labels = [f"{y}-{m:02d}" for y, m in months]
    return _line(labels, [counts.get(k, 0) for k in months], "Recorded deaths per month (last 12 months)")


def _current_allergy_statuses():
    return _latest_status(PatientAllergyStatus, "allergy_id", order="-changed_at")


def allergies_by_severity(scope):
    statuses = _current_allergy_statuses()
    counts = Counter(a.severity for a in PatientAllergy.objects.all() if statuses.get(a.pk, "ACTIVE") == "ACTIVE")
    labels, values = _labelled(counts, "ALLERGY_SEVERITIES")
    return _bar(labels, values, "Active allergies by severity")


def allergies_by_status(scope):
    statuses = _current_allergy_statuses()
    counts = Counter(statuses.get(a.pk, "ACTIVE") for a in PatientAllergy.objects.all())
    labels, values = _labelled(counts, "ALLERGY_STATUSES")
    return _doughnut(labels, values, "Allergies by status")


BUILDERS = {
    "patients_registered_per_day": registered_per_day,
    "patients_by_sex": by_sex,
    "patients_by_age_band": by_age_band,
    "patients_adult_minor": adult_minor,
    "patients_identifier_coverage": identifier_coverage,
    "patients_contact_coverage": contact_coverage,
    "patients_by_status": by_status,
    "consents_by_status": consents_by_status,
    "duplicates_by_status": duplicates_by_status,
    "death_requests_by_status": death_requests_by_status,
    "deaths_per_month": deaths_per_month,
    "allergies_by_severity": allergies_by_severity,
    "allergies_by_status": allergies_by_status,
}
