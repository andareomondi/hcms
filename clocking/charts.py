"""Staffing charts from clocking data: hours and overtime by role over the last 30 days."""
from datetime import timedelta

from django.utils import timezone

from triage.charts import _bar

from .services import overtime_rows


def _rows(scope=None):
    return overtime_rows(days=30)


def hours_by_role(scope=None):
    rows = _rows()
    return _bar([r["role"] for r in rows], [round(r["hours"], 1) for r in rows], "Hours worked by role (30 days)")


def overtime_by_role(scope=None):
    rows = _rows()
    return _bar([r["role"] for r in rows], [round(r["overtime"], 1) for r in rows],
                "Overtime hours by role (30 days)")


BUILDERS = {
    "hours_by_role": hours_by_role,
    "overtime_by_role": overtime_by_role,
}
