"""
Central administration hub. Every configuration screen (prices, ward and bed setup, test, imaging, surgery and
medicine catalogues, staff, locations, browsers, settings, audit) is reached from here. Departmental apps keep only
their worklists. Each section shows only for the capability that guards it, and counts come from the database.
"""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

from billing.models import PriceItem
from clocking.models import Location
from lab.models import TestCatalogue
from pharmacy.models import Medicine
from radiology.models import ImagingProcedure
from rules import Cap
from staff.models import StaffMember
from staff.permissions import has_capability
from surgery.models import SurgicalProcedure
from wards.models import Ward

SECTIONS = [
    {"key": "wards", "title": "Wards and beds", "cap": Cap.WARD_CONFIGURE, "url": "wards:setup",
     "help": "Wards, bed types, beds and observation intervals.", "count": lambda: Ward.objects.count(),
     "count_label": "wards"},
    {"key": "prices", "title": "Service prices", "cap": Cap.BILLING_PRICES, "url": "billing:prices",
     "help": "Every chargeable service: consultation, X-ray, CT, bed days, surgery, lab tests and medicines.",
     "count": lambda: PriceItem.objects.count(), "count_label": "prices"},
    {"key": "lab", "title": "Laboratory tests", "cap": Cap.LAB_CATALOGUE, "url": "lab:catalogue",
     "help": "Test catalogue, sample types and reference ranges.", "count": lambda: TestCatalogue.objects.count(),
     "count_label": "tests"},
    {"key": "imaging", "title": "Imaging procedures", "cap": Cap.RADIOLOGY_CATALOGUE, "url": "radiology:catalogue",
     "help": "X-ray, ultrasound, CT, MRI and other procedures with their prices.",
     "count": lambda: ImagingProcedure.objects.count(), "count_label": "procedures"},
    {"key": "surgery", "title": "Surgery and theatres", "cap": Cap.SURGERY_CATALOGUE, "url": "surgery:catalogue",
     "help": "Surgical procedures, theatres and their prices.", "count": lambda: SurgicalProcedure.objects.count(),
     "count_label": "procedures"},
    {"key": "pharmacy", "title": "Medicines and formulary", "cap": Cap.PHARMACY_CATALOGUE, "url": "pharmacy:stock",
     "help": "Medicine catalogue, formulary and stock.", "count": lambda: Medicine.objects.count(),
     "count_label": "medicines"},
    {"key": "staff", "title": "Staff and departments", "cap": Cap.STAFF_ASSIGN_ROLES, "url": "staff:list",
     "help": "Staff directory, roles and department assignments.", "count": lambda: StaffMember.objects.count(),
     "count_label": "staff"},
    {"key": "locations", "title": "Locations", "cap": Cap.LOCATIONS_MANAGE, "url": "clocking:locations",
     "help": "Rooms and locations used for duty and capacity.", "count": lambda: Location.objects.count(),
     "count_label": "locations"},
    {"key": "browsers", "title": "Browser access", "cap": Cap.BROWSERS_MANAGE, "url": "access:browsers",
     "help": "Enrolled browsers and access approvals.", "count": None, "count_label": ""},
    {"key": "settings", "title": "System settings", "cap": Cap.RULES_EDIT, "url": "core:settings",
     "help": "System configuration.", "count": None, "count_label": ""},
    {"key": "audit", "title": "Audit log", "cap": Cap.AUDIT_VIEW, "url": "core:audit_log",
     "help": "Every consequential action, with actor and time.", "count": None, "count_label": ""},
]


def visible_sections(user):
    out = []
    for section in SECTIONS:
        if has_capability(user, section["cap"]):
            out.append(section)
    return out


@login_required
def hub(request):
    sections = visible_sections(request.user)
    cards = []
    for s in sections:
        cards.append({"title": s["title"], "help": s["help"], "url": s["url"],
                      "count": s["count"]() if s["count"] else None, "count_label": s["count_label"]})
    if not cards:
        raise PermissionDenied
    return render(request, "administration/hub.html", {
        "cards": cards, "is_superuser": request.user.is_superuser})
