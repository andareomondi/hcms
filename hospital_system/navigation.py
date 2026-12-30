"""
Sidebar structure. Each group is a purpose, not a department. An item shows only when the
user holds one of its capabilities (or has no capability requirement).
Capabilities come from rules.Cap, never from role names.
"""
from django.urls import reverse

from rules import Cap

# Any of these opens the administration hub. Each hub section still checks its own capability.
ADMIN_HUB_CAPS = [
    Cap.WARD_CONFIGURE, Cap.BILLING_PRICES, Cap.LAB_CATALOGUE, Cap.RADIOLOGY_CATALOGUE, Cap.SURGERY_CATALOGUE,
    Cap.PHARMACY_CATALOGUE, Cap.STAFF_ASSIGN_ROLES, Cap.LOCATIONS_MANAGE, Cap.BROWSERS_MANAGE, Cap.RULES_EDIT,
    Cap.AUDIT_VIEW,
]

GROUPS = [
    {
        "label": "Home",
        "items": [
            {"label": "Overview", "url": "dashboards:overview", "icon": "📊"},
        ],
    },
    {
        "label": "Patients & front desk",
        "items": [
            {"label": "Patient registry", "url": "patients:home", "icon": "👥", "caps": [Cap.PATIENT_VIEW]},
            {"label": "Register patient", "url": "patients:register", "icon": "➕", "caps": [Cap.PATIENT_REGISTER]},
            {"label": "Triage board", "url": "triage:queue", "icon": "⚡", "caps": [Cap.PATIENT_VIEW]},
            {"label": "Patient overview", "url": "patients:overview", "icon": "📊", "caps": [Cap.PATIENT_VIEW]},
        ],
    },
    {
        "label": "Clinical",
        "items": [
            {"label": "My consultations", "url": "doctors_portal:dashboard", "icon": "🩺", "caps": [Cap.CLINICAL_CONSULT]},
            {"label": "Laboratory worklist", "url": "lab:worklist", "icon": "🧪",
             "caps": [Cap.LAB_COLLECT, Cap.LAB_RECEIVE, Cap.LAB_ENTER_RESULT, Cap.LAB_VERIFY]},
            {"label": "Imaging worklist", "url": "radiology:worklist", "icon": "🩻",
             "caps": [Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_VERIFY]},
            {"label": "Admitted patients", "url": "nursing:census", "icon": "🛏️", "caps": [Cap.NURSE_ADMINISTER]},
            {"label": "Handover", "url": "doctors_portal:handover", "icon": "🔁", "caps": [Cap.CLINICAL_CONSULT]},
        ],
    },
    {
        "label": "Surgery",
        "items": [
            {"label": "Theatre list", "url": "surgery:list", "icon": "🔪", "caps": [Cap.SURGERY_RECORD, Cap.SURGERY_BOOK]},
            {"label": "Theatre stock", "url": "surgery:stock", "icon": "🧰", "caps": [Cap.SURGERY_RECORD]},
            {"label": "Procedure catalogue", "url": "surgery:catalogue", "icon": "📋", "caps": [Cap.SURGERY_CATALOGUE]},
        ],
    },
    {
        "label": "Pharmacy",
        "items": [
            {"label": "Dispensing", "url": "pharmacy:worklist", "icon": "💊", "caps": [Cap.PHARMACY_DISPENSE, Cap.PHARMACY_STOCK]},
            {"label": "Medicines & stock", "url": "pharmacy:stock", "icon": "📦", "caps": [Cap.PHARMACY_CATALOGUE, Cap.PHARMACY_STOCK]},
        ],
    },
    {
        "label": "Maternity & children",
        "items": [
            {"label": "Pregnancies", "url": "maternity:list", "icon": "🤰", "caps": [Cap.MATERNITY_RECORD]},
            {"label": "Temporary names", "url": "maternity:temporary_children", "icon": "👶", "caps": [Cap.MATERNITY_RECORD]},
            {"label": "Labour board", "url": "maternity:labour", "icon": "🏥", "caps": [Cap.MATERNITY_RECORD]},
        ],
    },
    {
        "label": "Wards & beds",
        "items": [
            {"label": "Bed board", "url": "wards:board", "icon": "🛏️", "caps": [Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT]},
            {"label": "Occupancy log", "url": "wards:occupancy", "icon": "🗓️", "caps": [Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT]},
        ],
    },
    {
        "label": "Finance",
        "items": [
            {"label": "Billing desk", "url": "billing:desk", "icon": "💳",
             "caps": [Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND]},
            {"label": "Refunds", "url": "billing:refunds", "icon": "↩️", "caps": [Cap.BILLING_REFUND, Cap.BILLING_LEAD]},
            {"label": "SHA claims", "url": "claims:list", "icon": "🧾", "caps": [Cap.CLAIM_MANAGE]},
            {"label": "Items without a price", "url": "billing:unpriced", "icon": "🏷️", "caps": [Cap.BILLING_PRICES]},
            {"label": "Prices", "url": "billing:prices", "icon": "💲", "caps": [Cap.BILLING_PRICES]},
        ],
    },
    {
        "label": "My work",
        "items": [
            {"label": "Clock in / out", "url": "clocking:clock_in", "icon": "🕒", "caps": [Cap.SHIFT_CLOCK]},
            {"label": "Staff on duty", "url": "clocking:board", "icon": "🩺"},
            {"label": "My dashboard", "url": "dashboards:personal", "icon": "📈", "caps": [Cap.SHIFT_CLOCK]},
            {"label": "Role guide", "url": "dashboards:role_guide", "icon": "📘"},
            {"label": "Handbook", "url": "handbook:index", "icon": "📖"},
            {"label": "My profile", "url": "staff:profile", "icon": "👤"},
            {"label": "Backup codes", "url": "access:backup_codes", "icon": "🔑"},
        ],
    },
    {
        "label": "Administration",
        "items": [
            {"label": "Administration hub", "url": "administration:hub", "icon": "🛡️", "caps": ADMIN_HUB_CAPS},
            {"label": "Admin dashboard", "url": "dashboards:admin", "icon": "📊", "caps": [Cap.DASHBOARD_ADMIN]},
            {"label": "Staff requests", "url": "staff:queue", "icon": "📝", "caps": [Cap.STAFF_APPROVE]},
            {"label": "Patients management", "url": "patients:manage", "icon": "🗃️", "caps": [Cap.PATIENT_CORRECT]},
            {"label": "Approvals & reviews", "url": "patients:approvals", "icon": "✅", "caps": [Cap.DEATH_APPROVE, Cap.PATIENT_CORRECT]},
            {"label": "Rules (read only)", "url": "dashboards:rules", "icon": "⚖️", "caps": [Cap.RULES_VIEW]},
            {"label": "Staff directory", "url": "staff:list", "icon": "👥", "caps": [Cap.STAFF_ASSIGN_ROLES]},
            {"label": "Lab catalogue", "url": "lab:catalogue", "icon": "🧪", "caps": [Cap.LAB_CATALOGUE]},
            {"label": "Imaging catalogue", "url": "radiology:catalogue", "icon": "🩻", "caps": [Cap.RADIOLOGY_CATALOGUE]},
            {"label": "Locations", "url": "clocking:locations", "icon": "📍", "caps": [Cap.LOCATIONS_MANAGE]},
            {"label": "Browser approvals", "url": "access:browsers", "icon": "🌐", "caps": [Cap.BROWSERS_MANAGE]},
            {"label": "Emergency access", "url": "access:emergency", "icon": "🚨", "caps": [Cap.BROWSERS_MANAGE]},
            {"label": "Settings", "url": "core:settings", "icon": "⚙️", "caps": [Cap.RULES_EDIT]},
        ],
    },
]


# One entry per departmental dashboard. Each dashboard checks its own capabilities in dashboards.views.
from dashboards.departments import DEPARTMENTS  # noqa: E402

GROUPS.insert(1, {
    "label": "Departments",
    "items": [{"label": spec["title"], "url": "dashboards:department", "kwargs": {"dept": key},
               "icon": "📈", "caps": spec["caps"]} for key, spec in DEPARTMENTS.items()],
})


def build_nav(request, caps):
    path = request.path
    groups = []
    for group in GROUPS:
        items = []
        for item in group["items"]:
            if item.get("caps") and not any(c in caps for c in item["caps"]):
                continue
            url = reverse(item["url"], kwargs=item.get("kwargs"))
            active = path == url or (url != "/" and path.startswith(url))
            items.append({**item, "href": url, "active": active})
        if items:
            groups.append({"label": group["label"], "items": items,
                           "open": any(i["active"] for i in items)})
    return groups
