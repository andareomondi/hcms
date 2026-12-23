"""
Chart builders. Each function returns Chart.js config data. Every chart id declared
in rules.CHART_DECLARATIONS must have a builder here (tests/test_principles.py checks this).

scope is None for the whole system (admin) or a StaffMember (personal view).
"""
from collections import Counter, defaultdict
from datetime import date, timedelta

from django.db.models import Count, Q
from django.utils import timezone

from clocking.models import CapacityFlag, Level, Location, LocationStay, ShiftSession, Site
from clocking.services import present_count
from core.models import AuditEvent
from staff.models import Department, RegistrationRequest, RoleAssignment, StaffMember, StaffDocument

import rules
from patients.charts import BUILDERS as PATIENT_BUILDERS
from triage.charts import BUILDERS as TRIAGE_BUILDERS
from billing.charts import BUILDERS as BILLING_BUILDERS
from lab.charts import BUILDERS as LAB_BUILDERS
from pharmacy.charts import BUILDERS as PHARMACY_BUILDERS
from radiology.charts import BUILDERS as RADIOLOGY_BUILDERS
from wards.charts import BUILDERS as WARDS_BUILDERS
from maternity.charts import BUILDERS as MATERNITY_BUILDERS
from nursing.charts import BUILDERS as NURSING_BUILDERS
from surgery.charts import BUILDERS as SURGERY_BUILDERS
from claims.charts import BUILDERS as CLAIMS_BUILDERS
from doctors_portal.charts import BUILDERS as DOCTOR_BUILDERS
from clocking.charts import BUILDERS as CLOCKING_BUILDERS

PERSONAL_CHARTS = {"hours_per_day", "sessions_by_status", "stays_per_location"}


def _bar(labels, datasets, title):
    return {"type": "bar", "title": title,
            "data": {"labels": labels, "datasets": [{"label": n, "data": d} for n, d in datasets]}}


def _doughnut(labels, values, title):
    return {"type": "doughnut", "title": title,
            "data": {"labels": labels, "datasets": [{"label": title, "data": values}]}}


def _line(labels, values, title):
    return {"type": "line", "title": title,
            "data": {"labels": labels, "datasets": [{"label": title, "data": values}]}}


def staff_by_role(scope):
    counts = Counter(RoleAssignment.objects.filter(revoked_at__isnull=True).values_list("role", flat=True))
    labels = [rules.role_label(r) for r in counts]
    return _bar(labels, [("Current assignments", list(counts.values()))], "Current role assignments")


def staff_documents_by_kind(scope):
    counts = Counter(StaffDocument.objects.values_list("kind", flat=True))
    labels = [dict(StaffDocument.KIND).get(k, k) for k in counts]
    return _bar(labels, [("Documents on file", list(counts.values()))], "Staff documents on file, by kind")


def staff_by_department(scope):
    rows = (StaffMember.objects.filter(deactivated_at__isnull=True)
            .values("primary_department__name").annotate(n=Count("id")).order_by("primary_department__name"))
    return _doughnut([r["primary_department__name"] for r in rows], [r["n"] for r in rows],
                     "Active staff by primary department")


def roles_over_time(scope):
    days = 90
    since = timezone.now() - timedelta(days=days)
    buckets = Counter(timezone.localtime(r.granted_at).strftime("%Y-%m")
                      for r in RoleAssignment.objects.filter(granted_at__gte=since))
    labels = sorted(buckets)
    return _line(labels, [buckets[k] for k in labels], "Roles granted per month")


def registrations_by_status(scope):
    rows = RegistrationRequest.objects.values("status").annotate(n=Count("id")).order_by("status")
    return _bar([r["status"].title() for r in rows], [("Requests", [r["n"] for r in rows])],
                "Registration requests by status")


def _sessions(scope):
    qs = ShiftSession.objects.all()
    return qs.filter(staff=scope) if scope else qs


def coverage_by_site(scope):
    labels, present, capacity = [], [], []
    for site in Site.objects.all():
        locs = Location.objects.filter(site=site, is_active=True)
        labels.append(site.name)
        present.append(sum(present_count(loc) for loc in locs))
        capacity.append(sum(loc.capacity for loc in locs))
    return _bar(labels, [("Present", present), ("Capacity", capacity)], "Headcount against capacity by site")


def _role_code(employee_id):
    """EMP-<role>-<number> gives the role code. Any other shape is grouped under OTHER, never a crash."""
    parts = (employee_id or "").split("-")
    return parts[1] if len(parts) >= 3 and parts[1] else "OTHER"


def employee_ids_by_role_code(scope):
    counts = Counter(_role_code(sid) for sid in StaffMember.objects.values_list("employee_id", flat=True))
    labels = sorted(counts)
    return _bar(labels, [("IDs issued", [counts[k] for k in labels])], "Employee IDs issued by role code")


def coverage_by_level(scope):
    labels, present, capacity = [], [], []
    for level in Level.objects.select_related("site").order_by("site__code", "order"):
        locs = Location.objects.filter(level=level, is_active=True)
        labels.append(str(level))
        present.append(sum(present_count(loc) for loc in locs))
        capacity.append(sum(loc.capacity for loc in locs))
    return _bar(labels, [("Present", present), ("Capacity", capacity)], "Headcount against capacity by level")


def coverage_by_location(scope):
    locs = list(Location.objects.filter(is_active=True).order_by("code")[:40])
    return _bar([loc.code for loc in locs],
                [("Present", [present_count(l) for l in locs]), ("Capacity", [l.capacity for l in locs])],
                "Headcount against capacity by location")


def hours_per_day(scope):
    days = 14
    today = timezone.localdate()
    totals = defaultdict(float)
    since = timezone.now() - timedelta(days=days)
    for s in _sessions(scope).filter(started_at__gte=since, ended_at__isnull=False):
        totals[timezone.localtime(s.started_at).date()] += (s.ended_at - s.started_at).total_seconds() / 3600
    labels = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    values = [round(totals[date.fromisoformat(d)], 2) for d in labels]
    return _bar(labels, [("Hours", values)], "Hours on duty, last 14 days")


def sessions_by_status(scope):
    rows = _sessions(scope).values("status").annotate(n=Count("id")).order_by("status")
    return _doughnut([r["status"].replace("_", " ").title() for r in rows], [r["n"] for r in rows],
                     "Shifts by status")


def stays_per_location(scope):
    stays = LocationStay.objects.all()
    if scope:
        stays = stays.filter(session__staff=scope)
    rows = stays.values("location__code").annotate(n=Count("id")).order_by("-n")[:15]
    return _bar([r["location__code"] for r in rows], [("Stays", [r["n"] for r in rows])],
                "Time at each location (stays)")


def flags_per_location(scope):
    rows = (CapacityFlag.objects.values("location__code").annotate(n=Count("id")).order_by("-n")[:15])
    return _bar([r["location__code"] for r in rows], [("Flags", [r["n"] for r in rows])],
                "Full-location flags")


def audit_by_action(scope):
    rows = (AuditEvent.objects.values("action").annotate(n=Count("id")).order_by("-n")[:12])
    return _bar([r["action"] for r in rows], [("Events", [r["n"] for r in rows])],
                "Most common actions in the audit log")


BUILDERS = {
    "staff_by_role": staff_by_role,
    "staff_by_department": staff_by_department,
    "staff_documents_by_kind": staff_documents_by_kind,
    "roles_over_time": roles_over_time,
    "registrations_by_status": registrations_by_status,
    "coverage_by_site": coverage_by_site,
    "coverage_by_level": coverage_by_level,
    "employee_ids_by_role_code": employee_ids_by_role_code,
    "coverage_by_location": coverage_by_location,
    "hours_per_day": hours_per_day,
    "sessions_by_status": sessions_by_status,
    "stays_per_location": stays_per_location,
    "flags_per_location": flags_per_location,
    "audit_by_action": audit_by_action,
    **PATIENT_BUILDERS,
    **TRIAGE_BUILDERS,
    **BILLING_BUILDERS, **LAB_BUILDERS, **PHARMACY_BUILDERS, **RADIOLOGY_BUILDERS, **WARDS_BUILDERS,
    **MATERNITY_BUILDERS,
    **NURSING_BUILDERS,
    **SURGERY_BUILDERS,
    **CLAIMS_BUILDERS,
    **DOCTOR_BUILDERS,
    **CLOCKING_BUILDERS,
}
