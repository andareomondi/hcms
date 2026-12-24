from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

import rules
from clocking.models import CapacityFlag, LocationStay, ShiftSession
from clocking.services import present_count
from rules import Cap
from staff.decorators import capability_required
from staff.models import RegistrationRequest, StaffMember
from staff.permissions import has_capability

from .charts import BUILDERS, PERSONAL_CHARTS
from .departments import DEPARTMENTS, department_for

ADMIN_LAYOUT = [
    ("Staffing", ["staff_by_role", "staff_by_department", "staff_documents_by_kind", "employee_ids_by_role_code",
                  "registrations_by_status", "roles_over_time"]),
    ("Coverage", ["coverage_by_site", "coverage_by_level", "coverage_by_location", "flags_per_location"]),
    ("Shifts", ["hours_per_day", "sessions_by_status", "stays_per_location", "hours_by_role", "overtime_by_role"]),
    ("Patients", ["patients_registered_per_day", "patients_by_sex", "patients_by_age_band", "patients_adult_minor",
                  "patients_identifier_coverage", "patients_contact_coverage", "patients_by_status",
                  "consents_by_status", "duplicates_by_status", "death_requests_by_status", "deaths_per_month",
                  "allergies_by_severity", "allergies_by_status"]),
    ("Triage", ["encounters_by_type", "encounters_per_day", "queue_by_priority", "queue_by_status",
                "triage_recorded_per_day", "prepay_status", "consultation_notes_per_day", "referrals_per_day"]),
    ("Billing", ["charges_by_status", "billed_by_service", "payments_by_method", "payments_per_day",
                 "aged_debtors", "revenue_by_service", "discounts_per_month", "refund_requests_by_status",
                 "refunds_per_month", "price_changes_per_month"]),
    ("Laboratory", ["lab_orders_by_status", "lab_orders_per_day", "lab_flags_by_kind", "tests_by_specimen"]),
    ("Pharmacy", ["medicines_by_form", "prescriptions_by_status", "dispensed_per_day", "stock_expiry_status", "stock_value_by_medicine", "stock_adjustments_by_status",
                  "stock_movements_by_kind", "serials_by_status"]),
    ("Radiology", ["procedures_by_modality", "imaging_by_status", "imaging_per_day", "reports_by_critical",
                    "backlog_by_modality", "cancellations_by_modality", "turnaround_hours_by_modality"]),
    ("Wards", ["occupancy_by_ward", "bed_status", "bed_changes_per_day", "admissions_per_day",
               "admissions_by_type", "transfers_per_day", "bed_types_occupancy", "bed_days_per_day"]),
    ("Maternity", ["pregnancies_by_status", "anc_visits_per_month", "deliveries_by_type", "newborns_by_sex",
                   "births_today", "deliveries_per_week", "caesarean_rate", "labour_occupancy", "birth_weight_bands",
                   "vaccinations_status", "name_corrections_by_status"]),
    ("Nursing", ["observations_per_day", "administrations_by_outcome"]),
    ("Theatre", ["cases_by_theatre", "procedures_booked", "cases_by_status", "cases_per_day", "complications_by_flag",
                 "complications_by_kind", "cancellations_by_reason", "consents_per_week", "team_roles",
                 "anaesthetic_events_per_day", "pain_scores", "signoffs_by_role",
                 "stock_on_hand_by_item", "stock_use_by_item", "batches_expiring", "cases_by_surgeon"]),
    ("Claims", ["claims_by_status", "claimed_vs_approved"]),
    ("Audit", ["audit_by_action"]),
]
PERSONAL_LAYOUT = [
    ("My shifts", ["hours_per_day", "sessions_by_status", "stays_per_location"]),
]


def _chart_data(layout, scope):
    return {cid: BUILDERS[cid](scope) for _, ids in layout for cid in ids}


def _layout(layout, data):
    """[(group label, [{id, title}])] so templates can draw each card without looking anything up."""
    return [(group, [{"id": cid, "title": data[cid]["title"]} for cid in ids]) for group, ids in layout]


def _greeting():
    hour = timezone.localtime().hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


@login_required(login_url="staff:login")
def overview(request):
    """Administrators see the whole system. Everyone else sees their own dashboard."""
    if request.user.is_superuser or has_capability(request.user, Cap.DASHBOARD_ADMIN):
        return _admin(request)
    if hasattr(request.user, "staff_profile"):
        return _personal(request)
    return redirect("staff:no_profile")


@login_required(login_url="staff:login")
def department_view(request, dept):
    """One department's charts. Allowed for holders of one of the department's capabilities, and for admins."""
    spec = department_for(dept)
    if spec is None:
        raise Http404
    allowed = request.user.is_superuser or has_capability(request.user, Cap.DASHBOARD_ADMIN) or any(
        has_capability(request.user, c) for c in spec["caps"])
    if not allowed:
        raise PermissionDenied
    data = _chart_data(spec["layout"], None)
    return render(request, "dashboards/department.html", {
        "title": spec["title"], "today_label": timezone.localdate().strftime("%A, %d %B %Y"),
        "chart_data": data, "layout": _layout(spec["layout"], data),
    })


@login_required(login_url="staff:login")
def personal_view(request):
    """Always the personal dashboard, for anyone with a staff record."""
    if not hasattr(request.user, "staff_profile"):
        return redirect("staff:no_profile")
    return _personal(request)


def _admin(request):
    """Overview for administrators: live summary cards only. Charts live on the admin dashboard."""
    since = timezone.now() - timedelta(hours=24)
    on_shift = ShiftSession.objects.filter(status="OPEN").count()
    cards = [
        {"label": "On shift now", "value": on_shift, "detail": "Staff clocked in",
         "url": reverse("clocking:board"), "cta": "Staff on duty"},
        {"label": "Active staff", "value": StaffMember.objects.filter(deactivated_at__isnull=True).count(),
         "detail": "Accounts not deactivated", "url": reverse("staff:list"), "cta": "Staff directory"},
        {"label": "Pending requests", "value": RegistrationRequest.objects.filter(status="PENDING").count(),
         "detail": "Waiting for review", "url": reverse("staff:queue"), "cta": "Review requests"},
        {"label": "Full-location flags", "value": CapacityFlag.objects.filter(raised_at__gte=since).count(),
         "detail": "Last 24 hours", "url": reverse("clocking:locations"), "cta": "Open locations"},
        {"label": "Auto-closed shifts", "value": ShiftSession.objects.filter(status="AUTO_CLOSED",
                                                                          ended_at__gte=since).count(),
         "detail": "Last 24 hours", "url": reverse("clocking:locations"), "cta": "Review"},
    ]
    return render(request, "dashboards/overview.html", {
        "greeting": _greeting(), "today_label": timezone.localdate().strftime("%A, %d %B %Y"),
        "cards": cards, "admin": True,
    })


@login_required(login_url="staff:login")
def admin_view(request):
    """Administration dashboard: every admin chart, for administrators and superusers only."""
    if not (request.user.is_superuser or has_capability(request.user, Cap.DASHBOARD_ADMIN)):
        raise PermissionDenied
    data = _chart_data(ADMIN_LAYOUT, None)
    from access.models import EmergencyPass
    from staff.models import StaffDocument
    today = timezone.localdate()
    now = timezone.now()
    return render(request, "dashboards/admin.html", {
        "greeting": _greeting(), "today_label": today.strftime("%A, %d %B %Y"),
        "chart_data": data, "layout": _layout(ADMIN_LAYOUT, data),
        "active_passes": EmergencyPass.objects.filter(used=False, expires_at__gt=now).order_by("-created_at")[:10],
        "expiring_docs": StaffDocument.objects.filter(expires_on__gte=today,
                                                      expires_on__lte=today + timedelta(days=60))
                                             .select_related("staff__user")[:20],
    })


def _personal(request):
    staff = request.user.staff_profile
    week_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    week_start -= timedelta(days=week_start.weekday())
    month_ago = timezone.now() - timedelta(days=30)
    closed_week = ShiftSession.objects.filter(staff=staff, status__in=["CLOSED", "AUTO_CLOSED"],
                                              ended_at__gte=week_start)
    hours_week = round(sum((s.ended_at - s.started_at).total_seconds() for s in closed_week) / 3600, 1)
    current = ShiftSession.objects.filter(staff=staff, status="OPEN").first()
    stay = (current.stays.filter(to_at__isnull=True).select_related("location").first() if current else None)
    cards = [
        {"label": "Hours this week", "value": hours_week, "detail": "Closed shifts, Monday onward",
         "url": reverse("dashboards:personal"), "cta": "Open my dashboard"},
        {"label": "My status", "value": "On shift" if current else "Off shift",
         "detail": (f"At {stay.location.name}" if stay else "Clock in to start a shift"),
         "url": reverse("clocking:clock_in"), "cta": "Clock in / out"},
        {"label": "Shifts, 30 days", "value": ShiftSession.objects.filter(staff=staff, started_at__gte=month_ago).count(),
         "detail": "Started in the last 30 days", "url": reverse("dashboards:personal"), "cta": "See my shifts"},
        {"label": "Auto-closed, 30 days", "value": ShiftSession.objects.filter(
            staff=staff, status="AUTO_CLOSED", started_at__gte=month_ago).count(),
         "detail": "Closed at the shift limit", "url": reverse("dashboards:personal"), "cta": "Review"},
    ]
    data = {cid: BUILDERS[cid](staff) for cid in PERSONAL_CHARTS}
    return render(request, "dashboards/personal.html", {
        "greeting": _greeting(), "today_label": timezone.localdate().strftime("%A, %d %B %Y"),
        "cards": cards, "chart_data": data, "layout": _layout(PERSONAL_LAYOUT, data),
        "current": current, "stay": stay,
    })


@login_required(login_url="staff:login")
def role_guide(request):
    rows = []
    for role, meta in rules.role_catalogue().items():
        rows.append({
            "label": meta["label"], "code": meta["code"], "requestable": meta["requestable"],
            "caps": sorted(rules.capabilities_for(role)),
            "kinds": [rules.department_kind_label(k) for k in rules.role_department_kinds(role)],
        })
    return render(request, "dashboards/role_guide.html", {"rows": rows})


def _label(key):
    return str(key).replace("_", " ").capitalize()


def _plain(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict):
        return " · ".join(f"{_label(k)}: {_plain(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple, set)):
        return ", ".join(_plain(v) for v in value)
    return str(value)


def _rule_rows(value):
    """Turns one rules section into readable rows. Lists become chips, nested values become text."""
    items = value.items() if isinstance(value, dict) else [("value", value)]
    rows = []
    for key, item in items:
        chips = [_plain(v) for v in item] if isinstance(item, (list, tuple, set)) else []
        rows.append({"label": _label(key), "text": "" if chips else _plain(item), "chips": chips})
    return rows


@capability_required(Cap.RULES_VIEW)
def rules_view(request):
    sections = []
    for name, value in rules.snapshot().items():
        if name in {"Role", "Cap", "DeptKind", "LocKind", "NotifKind", "EDITABLE", "SUPERUSER_ONLY_SECTIONS"}:
            continue
        sections.append({"name": _label(name), "rows": _rule_rows(value),
                         "superuser_only": name in rules.superuser_only_sections()})
    return render(request, "dashboards/rules.html", {"sections": sections})
