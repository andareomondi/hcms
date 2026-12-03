"""Hospital-domain sidebar navigation.

The sidebar exposes real, user-facing GET screens from the URL configuration.
Action endpoints (POST handlers, PDFs, receipts, labels, and record-specific
routes) remain contextual actions rather than standalone navigation links.

Visibility is capability-based. A list in ``caps`` means the user needs at
least one of those capabilities. Capabilities come from rules.Cap, never from
role names.
"""

from django.urls import reverse

from rules import Cap


# Any of these capabilities opens the administration hub. Each hub section
# still performs its own capability check.
ADMIN_HUB_CAPS = [
    Cap.WARD_CONFIGURE,
    Cap.BILLING_PRICES,
    Cap.LAB_CATALOGUE,
    Cap.RADIOLOGY_CATALOGUE,
    Cap.SURGERY_CATALOGUE,
    Cap.PHARMACY_CATALOGUE,
    Cap.STAFF_ASSIGN_ROLES,
    Cap.LOCATIONS_MANAGE,
    Cap.BROWSERS_MANAGE,
    Cap.RULES_EDIT,
    Cap.AUDIT_VIEW,
]

# Keep this list limited to pages intended to be opened directly. Record-level
# pages and mutation endpoints should be reached from their parent worklists.
GROUPS = [
    {
        "label": "Home",
        "items": [
            {"label": "Hospital overview", "url": "dashboards:overview", "icon": "📊"},
        ],
    },
    {
        "label": "Patients & front desk",
        "items": [
            {"label": "Patient registry", "url": "patients:home", "icon": "👥", "caps": [Cap.PATIENT_VIEW]},
            {"label": "Register patient", "url": "patients:register", "icon": "➕", "caps": [Cap.PATIENT_REGISTER]},
            {"label": "Patient overview", "url": "patients:overview", "icon": "📈", "caps": [Cap.PATIENT_VIEW]},
            {"label": "Triage queue", "url": "triage:queue", "icon": "⚡", "caps": [Cap.PATIENT_VIEW]},
        ],
    },
    {
        "label": "Clinical",
        "items": [
            {"label": "Doctors' consultations", "url": "doctors_portal:dashboard", "icon": "🩺", "caps": [Cap.CLINICAL_CONSULT]},
            {"label": "Clinical handover", "url": "doctors_portal:handover", "icon": "📋", "caps": [Cap.CLINICAL_CONSULT]},
        ],
    },
    {
        "label": "Nursing",
        "items": [
            {"label": "Nursing census", "url": "nursing:census", "icon": "🧑‍⚕️", "caps": [Cap.NURSE_ADMINISTER]},
        ],
    },
    {
        "label": "Laboratory",
        "items": [
            {"label": "Laboratory worklist", "url": "lab:worklist", "icon": "🧪", "caps": [Cap.LAB_COLLECT, Cap.LAB_RECEIVE, Cap.LAB_ENTER_RESULT, Cap.LAB_VERIFY, Cap.LAB_AMEND]},
            {"label": "Test catalogue", "url": "lab:catalogue", "icon": "🧫", "caps": [Cap.LAB_CATALOGUE]},
        ],
    },
    {
        "label": "Radiology & imaging",
        "items": [
            {"label": "Imaging worklist", "url": "radiology:worklist", "icon": "🩻", "caps": [Cap.RADIOLOGY_PERFORM, Cap.RADIOLOGY_REPORT, Cap.RADIOLOGY_VERIFY]},
            {"label": "Imaging catalogue", "url": "radiology:catalogue", "icon": "🗂️", "caps": [Cap.RADIOLOGY_CATALOGUE]},
        ],
    },
    {
        "label": "Surgery & theatre",
        "items": [
            {"label": "Theatre list", "url": "surgery:list", "icon": "🏥", "caps": [Cap.SURGERY_RECORD, Cap.SURGERY_BOOK]},
            {"label": "Surgical catalogue", "url": "surgery:catalogue", "icon": "📚", "caps": [Cap.SURGERY_CATALOGUE]},
            {"label": "Theatre stock", "url": "surgery:stock", "icon": "📦", "caps": [Cap.SURGERY_RECORD, Cap.SURGERY_CATALOGUE]},
        ],
    },
    {
        "label": "Pharmacy",
        "items": [
            {"label": "Dispensing worklist", "url": "pharmacy:worklist", "icon": "💊", "caps": [Cap.PHARMACY_DISPENSE]},
            {"label": "Medicines & stock", "url": "pharmacy:stock", "icon": "📦", "caps": [Cap.PHARMACY_CATALOGUE, Cap.PHARMACY_STOCK, Cap.PHARMACY_RECEIVE]},
        ],
    },
    {
        "label": "Maternity & children",
        "items": [
            {"label": "Pregnancy register", "url": "maternity:list", "icon": "🤰", "caps": [Cap.MATERNITY_RECORD]},
            {"label": "Labour board", "url": "maternity:labour", "icon": "👶", "caps": [Cap.MATERNITY_RECORD]},
        ],
    },
    {
        "label": "Wards & beds",
        "items": [
            {"label": "Bed board", "url": "wards:board", "icon": "🛏️", "caps": [Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT]},
            {"label": "Ward occupancy", "url": "wards:occupancy", "icon": "📅", "caps": [Cap.BED_MANAGE, Cap.ADMISSION_TRANSFER, Cap.CLINICAL_ADMIT]},
            {"label": "Ward & bed setup", "url": "wards:setup", "icon": "⚙️", "caps": [Cap.WARD_CONFIGURE]},
        ],
    },
    {
        "label": "Finance",
        "items": [
            {"label": "Billing desk", "url": "billing:desk", "icon": "💳", "caps": [Cap.BILLING_POST, Cap.BILLING_PAY, Cap.BILLING_REFUND]},
            {"label": "Price catalogue", "url": "billing:prices", "icon": "🏷️", "caps": [Cap.BILLING_PRICES]},
        ],
    },
    {
        "label": "Claims & insurance",
        "items": [
            {"label": "SHA claims", "url": "claims:list", "icon": "🧾", "caps": [Cap.CLAIM_MANAGE]},
        ],
    },
    {
        "label": "Staff & my work",
        "items": [
            {"label": "Clock in / out", "url": "clocking:clock_in", "icon": "🕒", "caps": [Cap.SHIFT_CLOCK]},
            {"label": "Staff on duty", "url": "clocking:board", "icon": "👥"},
            {"label": "My dashboard", "url": "dashboards:personal", "icon": "📈"},
            {"label": "Role guide", "url": "dashboards:role_guide", "icon": "📘"},
            {"label": "My profile", "url": "staff:profile", "icon": "👤"},
        ],
    },
    {
        "label": "Administration",
        "items": [
            {"label": "Administration hub", "url": "administration:hub", "icon": "🛡️", "caps": ADMIN_HUB_CAPS},
            {"label": "Admin dashboard", "url": "dashboards:admin", "icon": "📊", "caps": [Cap.DASHBOARD_ADMIN]},
            {"label": "Staff requests", "url": "staff:queue", "icon": "📝", "caps": [Cap.STAFF_APPROVE]},
            {"label": "Staff directory", "url": "staff:list", "icon": "🧑‍💼", "caps": [Cap.STAFF_ASSIGN_ROLES]},
            {"label": "Patient records management", "url": "patients:manage", "icon": "🗃️", "caps": [Cap.PATIENT_CORRECT]},
            {"label": "Patient approvals", "url": "patients:approvals", "icon": "✅", "caps": [Cap.DEATH_APPROVE, Cap.PATIENT_CORRECT]},
            {"label": "Clocking locations", "url": "clocking:locations", "icon": "📍", "caps": [Cap.LOCATIONS_MANAGE]},
            {"label": "Authorised browsers", "url": "access:browsers", "icon": "🔐", "caps": [Cap.BROWSERS_MANAGE]},
            {"label": "Audit log", "url": "core:audit_log", "icon": "📜", "caps": [Cap.AUDIT_VIEW]},
            {"label": "System settings", "url": "core:settings", "icon": "⚙️", "caps": [Cap.RULES_EDIT]},
            {"label": "Rules (read only)", "url": "dashboards:rules", "icon": "⚖️", "caps": [Cap.RULES_VIEW]},
        ],
    },
]

def build_nav(request, caps):
    """Return visible navigation groups with resolved hrefs and active state."""
    path = request.path
    groups = []

    for group in GROUPS:
        items = []
        for item in group["items"]:
            required_caps = item.get("caps", ())
            if required_caps and not any(cap in caps for cap in required_caps):
                continue

            href = reverse(item["url"])
            active = path == href or (href != "/" and path.startswith(href))
            items.append({**item, "href": href, "active": active})

        if items:
            groups.append({
                "label": group["label"],
                "items": items,
                "open": any(item["active"] for item in items),
            })

    return groups
