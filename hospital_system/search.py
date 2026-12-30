"""
Global search for the floating search box. It finds the screens the signed-in person can open (the same
list as the sidebar, so nothing hidden by a capability is shown) and the patients they may view.
Patient results use the registry search, which already honours who can see which records.
"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_GET

from patients import services as patient_services
from rules import Cap
from staff.permissions import capabilities_for_user, has_capability

from .navigation import ADMIN_HUB_CAPS, build_nav

LIMIT = 8
MIN_CHARS = 2

# Places that are not in the sidebar but are worth finding by name. Each entry needs one of its capabilities
# (or none, for every signed-in user). "superuser" entries show only to superusers. Keywords widen what a
# search matches. Terminal-only features (such as demo mode) are deliberately not listed.
PLACES = [
    {"label": "Licence and terms of use", "url": "licence:install", "group": "System",
     "keywords": "licence license terms expiry subscription agreement"},
    {"label": "Settings", "url": "core:settings", "group": "Administration", "caps": [Cap.RULES_VIEW],
     "keywords": "settings maker-checker verification approvals schedule limits configuration"},
    {"label": "Email settings", "url": "core:email_settings", "group": "Administration", "superuser": True,
     "keywords": "email mail smtp outgoing notifications server"},
    {"label": "Audit log", "url": "core:audit_log", "group": "Administration", "caps": [Cap.AUDIT_VIEW],
     "keywords": "audit log history trail who changed what"},
    {"label": "Administration hub", "url": "administration:hub", "group": "Administration",
     "caps": list(ADMIN_HUB_CAPS), "keywords": "administration admin hub catalogues configuration"},
    {"label": "Data manager", "url": "administration:data_index", "group": "Administration",
     "caps": [Cap.DATA_MANAGE], "keywords": "data manager database records tables edit"},
]


@login_required
@require_GET
def global_search(request):
    query = (request.GET.get("q") or "").strip()[:80]
    if len(query) < MIN_CHARS:
        return JsonResponse({"screens": [], "patients": []})
    words = query.lower().split()

    screens = []
    for group in build_nav(request, capabilities_for_user(request.user)):
        for item in group["items"]:
            haystack = f"{item['label']} {group['label']}".lower()
            if all(word in haystack for word in words):
                screens.append({"label": item["label"], "group": group["label"], "href": item["href"]})

    user_caps = capabilities_for_user(request.user)
    for place in PLACES:
        if place.get("superuser") and not request.user.is_superuser:
            continue
        if place.get("caps") and not any(c in user_caps for c in place["caps"]):
            continue
        haystack = f"{place['label']} {place['group']} {place.get('keywords', '')}".lower()
        if all(word in haystack for word in words):
            screens.append({"label": place["label"], "group": place["group"], "href": reverse(place["url"])})

    patients = []
    if has_capability(request.user, Cap.PATIENT_VIEW):
        for patient in patient_services.search_patients(request.user, query)[:LIMIT]:
            profile = patient_services.current_profile(patient)
            name = f"{profile.first_name} {profile.last_name}".strip() if profile else ""
            patients.append({"label": name or patient.hospital_number, "group": f"Patient · {patient.hospital_number}",
                             "href": reverse("patients:file", args=[patient.pk])})
    return JsonResponse({"screens": screens[:LIMIT], "patients": patients})
