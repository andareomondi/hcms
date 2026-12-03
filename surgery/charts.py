"""Surgery and theatre dashboard builders. Same contract as dashboards.charts (scope None = whole system)."""
from collections import Counter

from triage.charts import _bar, _doughnut, _per_day

from django.db.models import Sum
from django.utils import timezone

from django.utils import timezone as _tz

from .models import (CANCEL_REASONS, COMPLICATION_KINDS, AnaestheticEvent, RecoveryObservation, SurgicalCase,
                     TheatreStockBatch, TheatreStockItem, TheatreStockMovement,
                     SurgicalComplication, SurgicalConsent, SurgicalProcedure, SurgicalSignOff, SurgicalTeamMember,
                     Theatre, TheatreRecord)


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


def complications_by_kind(scope=None):
    counts = Counter(SurgicalComplication.objects.values_list("kind", flat=True))
    keys = [k for k, _ in COMPLICATION_KINDS]
    return _doughnut([l for _, l in COMPLICATION_KINDS], [counts.get(k, 0) for k in keys],
                     "Complications by kind")


def cancellations_by_reason(scope=None):
    counts = Counter(SurgicalCase.objects.filter(status__in=["CANCELLED", "POSTPONED"])
                     .values_list("reason_code", flat=True))
    keys = [k for k, _ in CANCEL_REASONS]
    return _bar([l for _, l in CANCEL_REASONS], [counts.get(k, 0) for k in keys], "Cancellations and postponements by reason")


def consents_per_week(scope=None):
    counts = Counter()
    for signed in SurgicalConsent.objects.values_list("signed_at", flat=True):
        year, week, _ = timezone.localtime(signed).date().isocalendar()
        counts[f"{year}-W{week:02d}"] += 1
    labels = sorted(counts)
    return _bar(labels, [counts[label] for label in labels], "Signed consents per week")


def team_roles(scope=None):
    counts = Counter(SurgicalTeamMember.objects.values_list("role", flat=True))
    keys = [k for k, _ in SurgicalTeamMember.ROLES]
    return _bar([l for _, l in SurgicalTeamMember.ROLES], [counts.get(k, 0) for k in keys],
                "Team members by role")


def anaesthetic_events_per_day(scope=None):
    labels, values = _per_day(AnaestheticEvent.objects.all(), "at")
    return _bar(labels, values, "Anaesthetic events per day")


def pain_scores(scope=None):
    counts = Counter(RecoveryObservation.objects.exclude(pain_score=None).values_list("pain_score", flat=True))
    return _bar([str(n) for n in range(11)], [counts.get(n, 0) for n in range(11)], "Recovery pain scores (0 to 10)")


def signoffs_by_role(scope=None):
    counts = Counter(SurgicalSignOff.objects.values_list("role", flat=True))
    keys = [k for k, _ in SurgicalSignOff.ROLES]
    return _doughnut([l for _, l in SurgicalSignOff.ROLES], [counts.get(k, 0) for k in keys],
                     "Sign-offs by role")


def _on_hand(batch):
    return batch.movements.aggregate(total=Sum("quantity"))["total"] or 0


def stock_on_hand_by_item(scope=None):
    items = list(TheatreStockItem.objects.filter(active=True))
    values = [sum(_on_hand(b) for b in TheatreStockBatch.objects.filter(item=i)) for i in items]
    return _bar([i.name for i in items], values, "Theatre stock on hand by item")


def stock_use_by_item(scope=None):
    counts = Counter()
    for m in TheatreStockMovement.objects.filter(kind="USE").select_related("batch__item"):
        counts[m.batch.item.name] += -m.quantity
    labels = sorted(counts)
    return _bar(labels, [counts[l] for l in labels], "Theatre stock used by item")


def batches_expiring(scope=None):
    today = _tz.localdate()
    buckets = [("Expired", 0, 0), ("0-30 days", 0, 30), ("31-90 days", 31, 90), ("Over 90 days", 91, 100000)]
    counts = Counter()
    for batch in TheatreStockBatch.objects.all():
        days = (batch.expiry_date - today).days
        for label, low, high in buckets:
            if (days < 0 and label == "Expired") or (low <= days <= high and label != "Expired"):
                counts[label] += 1
    labels = [b[0] for b in buckets]
    return _bar(labels, [counts[l] for l in labels], "Theatre stock batches by expiry")


def cases_by_surgeon(scope=None):
    counts = Counter(SurgicalCase.objects.values_list("surgeon__email", flat=True))
    labels = sorted(counts)
    return _bar(labels, [counts[l] for l in labels], "Cases by surgeon")


BUILDERS = {
    "cases_by_theatre": cases_by_theatre,
    "procedures_booked": procedures_booked,
    "cases_by_status": cases_by_status,
    "cases_per_day": cases_per_day,
    "complications_by_flag": complications_by_flag,
    "complications_by_kind": complications_by_kind,
    "cancellations_by_reason": cancellations_by_reason,
    "consents_per_week": consents_per_week,
    "team_roles": team_roles,
    "anaesthetic_events_per_day": anaesthetic_events_per_day,
    "pain_scores": pain_scores,
    "signoffs_by_role": signoffs_by_role,
    "stock_on_hand_by_item": stock_on_hand_by_item,
    "stock_use_by_item": stock_use_by_item,
    "batches_expiring": batches_expiring,
    "cases_by_surgeon": cases_by_surgeon,
}
