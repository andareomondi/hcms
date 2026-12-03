"""Doctors portal dashboard builder. Counts only: no clinical content is shown on the dashboard."""
from datetime import timedelta

from django.utils import timezone

from triage.charts import _bar, _per_day

from .models import ClinicalNote, Referral


def referrals_per_day(scope):
    labels, values = _per_day(Referral.objects.filter(created_at__gte=timezone.now() - timedelta(days=30)),
                              "created_at")
    return _bar(labels, values, "Referrals between doctors per day (last 30 days)")


def consultation_notes_per_day(scope):
    labels, values = _per_day(ClinicalNote.objects.filter(created_at__gte=timezone.now() - timedelta(days=30)),
                              "created_at")
    return _bar(labels, values, "Clinical notes written per day (last 30 days)")


BUILDERS = {"consultation_notes_per_day": consultation_notes_per_day, "referrals_per_day": referrals_per_day}
