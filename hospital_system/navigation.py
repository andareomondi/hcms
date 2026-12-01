"""
Sidebar structure. Each group is a purpose, not a department. An item shows only when the
user holds one of its capabilities (or has no capability requirement).
Capabilities come from rules.Cap, never from role names.
"""
from django.urls import reverse

from rules import Cap

GROUPS = [
    {
        "label": "Home",
        "items": [
            {"label": "Overview", "url": "dashboards:overview", "icon": "📊"},
        ],
    },
    {
        "label": "Triage & queue",
        "items": [
            {"label": "Triage board", "url": "triage:queue", "icon": "🩺", "caps": [Cap.PATIENT_VIEW]},
        ],
    },
    {
        "label": "Doctors portal",
        "items": [
            {"label": "My patients", "url": "doctors_portal:dashboard", "icon": "🩻", "caps": [Cap.CLINICAL_CONSULT]},
        ],
    },
    {
        "label": "Billing",
        "items": [
            {"label": "Billing desk", "url": "billing:desk", "icon": "💳",
             "caps": [Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND]},
            {"label": "Prices", "url": "billing:prices", "icon": "🏷", "caps": [Cap.BILLING_PRICES]},
        ],
    },
    {
        "label": "Patients & front desk",
        "items": [
            {"label": "Patient registry", "url": "patients:home", "icon": "👥", "caps": [Cap.PATIENT_VIEW]},
            {"label": "Register patient", "url": "patients:register", "icon": "➕", "caps": [Cap.PATIENT_REGISTER]},
            {"label": "Patient overview", "url": "patients:overview", "icon": "📊", "caps": [Cap.PATIENT_VIEW]},
        ],
    },
    {
        "label": "My work",
        "items": [
            {"label": "Clock in / out", "url": "clocking:clock_in", "icon": "🕒", "caps": [Cap.SHIFT_CLOCK]},
            {"label": "Staff on duty", "url": "clocking:board", "icon": "🩺"},
            {"label": "My dashboard", "url": "dashboards:personal", "icon": "📈", "caps": [Cap.SHIFT_CLOCK]},
            {"label": "Role guide", "url": "dashboards:role_guide", "icon": "📘"},
            {"label": "My profile", "url": "staff:profile", "icon": "👤"},
        ],
    },
    {
        "label": "Administration",
        "items": [
            {"label": "Admin dashboard", "url": "dashboards:admin", "icon": "📊", "caps": [Cap.DASHBOARD_ADMIN]},
            {"label": "Staff requests", "url": "staff:queue", "icon": "📝", "caps": [Cap.STAFF_APPROVE]},
            {"label": "Patients management", "url": "patients:manage", "icon": "🗃️", "caps": [Cap.PATIENT_CORRECT]},
            {"label": "Approvals & reviews", "url": "patients:approvals", "icon": "✅", "caps": [Cap.DEATH_APPROVE, Cap.PATIENT_CORRECT]},
            {"label": "Staff directory", "url": "staff:list", "icon": "🗂️", "caps": [Cap.STAFF_ASSIGN_ROLES]},
            {"label": "Locations", "url": "clocking:locations", "icon": "🏢", "caps": [Cap.LOCATIONS_MANAGE]},
            {"label": "Settings", "url": "core:settings", "icon": "⚙️", "caps": [Cap.RULES_EDIT]},
            {"label": "Browsers", "url": "access:browsers", "icon": "🖥️", "caps": [Cap.BROWSERS_MANAGE]},
            {"label": "Rules (read only)", "url": "dashboards:rules", "icon": "⚖️", "caps": [Cap.RULES_VIEW]},
            {"label": "Audit log", "url": "core:audit_log", "icon": "📜", "caps": [Cap.AUDIT_VIEW]},
        ],
    },
]


def build_nav(request, caps):
    path = request.path
    groups = []
    for group in GROUPS:
        items = []
        for item in group["items"]:
            if item.get("caps") and not any(c in caps for c in item["caps"]):
                continue
            url = reverse(item["url"])
            active = path == url or (url != "/" and path.startswith(url))
            items.append({**item, "href": url, "active": active})
        if items:
            groups.append({"label": group["label"], "items": items,
                           "open": any(i["active"] for i in items)})
    return groups
