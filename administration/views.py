"""
Central administration hub. Every configuration screen is reached from here. Each section shows only for the
capability that guards it, and counts, pending items and health come from the database.

Top tasks come first: approve staff registrations, change prices, manage wards and beds, browser approvals.
The rules editor and the Django data manager are for superusers only. There is no second approver for
configuration changes; the changelog below records every change instead.
"""

import os
from datetime import datetime

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.urls import reverse

from billing import prices as billing_prices
from billing.models import RefundRequest
from billing.unpriced import unpriced_items
from clocking.models import Location
from core.models import AuditEvent
from core.scheduler import running_elsewhere
from lab.models import TestCatalogue
from maternity.models import NameCorrection
from patients.models import PatientChangeRequest
from patients.services import search_patients
from pharmacy.models import Medicine, StockAdjustment
from radiology.models import ImagingProcedure
import rules
from core.settings_editor import can_open_settings
from rules import Cap
from staff.models import RegistrationRequest, StaffMember
from staff.permissions import has_capability
from surgery.models import SurgicalProcedure
from wards.models import Ward

# Configuration changes that appear on the changelog. Each prefix is an audit action name.
SECTIONS = [
    {
        "key": "staff_requests",
        "title": "Approve staff registrations",
        "cap": Cap.STAFF_APPROVE,
        "url": "staff:list",
        "help": "New staff waiting for an admin decision.",
        "count": lambda: RegistrationRequest.objects.filter(status="PENDING").count(),
        "count_label": "pending",
        "top": True,
    },
    {
        "key": "prices",
        "title": "Change prices",
        "cap": Cap.BILLING_PRICES,
        "url": "billing:prices",
        "help": "Every chargeable service: consultation, X-ray, CT, bed days, surgery, lab tests and medicines.",
        "count": lambda: len(billing_prices.priced_rows()),
        "count_label": "prices",
        "top": True,
    },
    {
        "key": "unpriced",
        "title": "Items without a price",
        "cap": Cap.BILLING_PRICES,
        "url": "billing:unpriced",
        "help": "Active catalogue items that cannot be ordered or dispensed until a price is linked.",
        "count": lambda: len(unpriced_items()),
        "count_label": "unpriced",
        "top": False,
    },
    {
        "key": "wards",
        "title": "Manage wards and beds",
        "cap": Cap.WARD_CONFIGURE,
        "url": "wards:setup",
        "help": "Wards, bed types, beds and observation intervals.",
        "count": lambda: Ward.objects.count(),
        "count_label": "wards",
        "top": True,
    },
    {
        "key": "browsers",
        "title": "Browser approvals",
        "cap": Cap.BROWSERS_MANAGE,
        "url": "access:browsers",
        "help": "Enrolled browsers and access approvals.",
        "count": None,
        "count_label": "",
        "top": True,
    },
    {
        "key": "lab",
        "title": "Laboratory tests",
        "cap": Cap.LAB_CATALOGUE,
        "url": "lab:catalogue",
        "help": "Test catalogue, sample types and reference ranges.",
        "count": lambda: TestCatalogue.objects.count(),
        "count_label": "tests",
    },
    {
        "key": "imaging",
        "title": "Imaging procedures",
        "cap": Cap.RADIOLOGY_CATALOGUE,
        "url": "radiology:catalogue",
        "help": "X-ray, ultrasound, CT, MRI and other procedures with their prices.",
        "count": lambda: ImagingProcedure.objects.count(),
        "count_label": "procedures",
    },
    {
        "key": "surgery",
        "title": "Surgery and theatres",
        "cap": Cap.SURGERY_CATALOGUE,
        "url": "surgery:catalogue",
        "help": "Surgical procedures, theatres and their prices.",
        "count": lambda: SurgicalProcedure.objects.count(),
        "count_label": "procedures",
    },
    {
        "key": "theatre_stock",
        "title": "Theatre stock",
        "cap": Cap.SURGERY_RECORD,
        "url": "surgery:stock",
        "operational": True,
        "help": "Theatre consumables, batches and adjustments.",
        "count": None,
        "count_label": "",
    },
    {
        "key": "pharmacy",
        "title": "Medicines and formulary",
        "cap": Cap.PHARMACY_CATALOGUE,
        "url": "pharmacy:stock",
        "help": "Medicine catalogue, formulary and stock.",
        "count": lambda: Medicine.objects.count(),
        "count_label": "medicines",
    },
    {
        "key": "staff",
        "title": "Staff and departments",
        "cap": Cap.STAFF_ASSIGN_ROLES,
        "url": "staff:list",
        "help": "Staff directory, roles and department assignments.",
        "count": lambda: StaffMember.objects.count(),
        "count_label": "staff",
    },
    {
        "key": "locations",
        "title": "Locations",
        "cap": Cap.LOCATIONS_MANAGE,
        "url": "clocking:locations",
        "help": "Rooms and locations used for duty and capacity.",
        "count": lambda: Location.objects.count(),
        "count_label": "locations",
    },
    {
        "key": "audit",
        "title": "Audit log",
        "cap": Cap.AUDIT_VIEW,
        "url": "core:audit_log",
        "help": "Every consequential action, with actor and time.",
        "count": None,
        "count_label": "",
    },
    {
        "key": "settings",
        "title": "Rules editor",
        "cap": Cap.RULES_EDIT,
        "url": "core:settings",
        "help": "System rules and limits. Superusers only.",
        "count": None,
        "count_label": "",
        "superuser": True,
    },
]


def visible_sections(user):
    out = []
    for section in SECTIONS:
        if section.get("superuser") and not user.is_superuser:
            continue
        if section.get("operational"):
            continue  # day-to-day pages live in the menu; the hub is for configuration only
        if not has_capability(user, section["cap"]):
            continue
        if section["key"] == "settings" and not can_open_settings(user):
            continue  # the settings page would refuse this user, so do not offer it
        out.append(section)
    return out


def pending_changes():
    """Things a second person must still decide, across the system."""
    return [
        {
            "label": "Patient change requests",
            "count": PatientChangeRequest.objects.filter(status="PENDING").count(),
        },
        {
            "label": "Refunds waiting for approval or payout",
            "count": RefundRequest.objects.filter(
                status__in=["PENDING", "APPROVED"]
            ).count(),
        },
        {
            "label": "Stock adjustments waiting for approval",
            "count": StockAdjustment.objects.filter(status="PENDING").count(),
        },
        {
            "label": "Newborn name corrections",
            "count": NameCorrection.objects.filter(status="PENDING").count(),
        },
    ]


def system_health():
    backups_dir = settings.BASE_DIR / "data_backups"
    files = (
        [f for f in os.scandir(backups_dir) if f.is_file()]
        if backups_dir.exists()
        else []
    )
    last = max((f.stat().st_mtime for f in files), default=None)
    size = None
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_database_size(current_database())")
            size = cursor.fetchone()[0]
    return {
        "db_size_mb": round(size / 1024 / 1024, 1) if size else None,
        "last_backup": datetime.fromtimestamp(last, tz=timezone.get_current_timezone())
        if last
        else None,
        "backup_count": len(files),
        "scheduler_running": running_elsewhere(),
    }


def changelog(limit=20):
    q = Q()
    for prefix in rules.changelog_prefixes():
        q |= Q(action__startswith=prefix)
    return AuditEvent.objects.filter(q).order_by("-created_at")[:limit]


def search(user, query):
    query = (query or "").strip()
    if not query:
        return {"patients": [], "staff": []}
    patients = []
    if has_capability(user, Cap.PATIENT_VIEW):
        patients = list(search_patients(user, query)[:10])
    staff = []
    if has_capability(user, Cap.STAFF_ASSIGN_ROLES) or has_capability(
        user, Cap.STAFF_APPROVE
    ):
        staff = list(
            StaffMember.objects.filter(
                Q(employee_id__icontains=query)
                | Q(user__email__icontains=query)
                | Q(user__first_name__icontains=query)
                | Q(user__last_name__icontains=query)
            ).select_related("user")[:10]
        )
    return {"patients": patients, "staff": staff}


@login_required
def hub(request):
    sections = visible_sections(request.user)
    if not sections:
        raise PermissionDenied
    cards = [
        {
            "title": s["title"],
            "help": s["help"],
            "url": reverse(s["url"]),
            "top": s.get("top", False),
            "count": s["count"]() if s["count"] else None,
            "count_label": s["count_label"],
        }
        for s in sections
    ]
    top = [c for c in cards if c["top"]]
    rest = [c for c in cards if not c["top"]]
    query = request.GET.get("q", "")
    return render(
        request,
        "administration/hub.html",
        {
            "top": top,
            "cards": rest,
            "is_superuser": request.user.is_superuser,
            "can_manage_data": has_capability(request.user, Cap.DATA_MANAGE),
            "pending": pending_changes(),
            "health": system_health(),
            "changes": changelog(),
            "query": query,
            "results": search(request.user, query),
        },
    )
