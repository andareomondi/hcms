"""
The system handbook: how each part of HCMS works, for staff. Narrative lives in content.py. The screen
list and the role table are built at request time from the navigation map and the rules file, so they
match what the system actually does.
"""
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

import rules
from hospital_system.navigation import GROUPS

from . import content


def _sections():
    return content.SECTIONS


@login_required(login_url="staff:login")
def index(request):
    return render(request, "handbook/index.html", {"sections": _sections()})


@login_required(login_url="staff:login")
def section(request, slug):
    found = next((s for s in _sections() if s["slug"] == slug), None)
    if found is None:
        raise Http404("No such handbook section.")
    return render(request, "handbook/section.html", {
        "section": found, "sections": _sections(), "screens": _section_screens(found)})


def _section_screens(found):
    """Only the screens this section names, resolved to their live paths and labels."""
    wanted = set(found.get("screens", []))
    rows = []
    for group in GROUPS:
        for item in group["items"]:
            if item["url"] in wanted:
                rows.append({"label": item["label"], "group": group["label"],
                             "path": _path(item), "caps": item.get("caps", [])})
    return rows


def _path(item):
    try:
        return reverse(item["url"], kwargs=item.get("kwargs"))
    except NoReverseMatch:
        return ""


@login_required(login_url="staff:login")
def screens(request):
    rows = []
    for group in GROUPS:
        for item in group["items"]:
            rows.append({"label": item["label"], "group": group["label"], "path": _path(item),
                         "caps": item.get("caps", [])})
    return render(request, "handbook/screens.html", {"rows": rows, "sections": _sections()})


@login_required(login_url="staff:login")
def roles(request):
    rows = []
    for role, meta in rules.role_catalogue().items():
        rows.append({
            "label": meta["label"], "code": meta["code"], "requestable": meta["requestable"],
            "caps": sorted(rules.capabilities_for(role)),
            "kinds": [rules.department_kind_label(k) for k in rules.role_department_kinds(role)],
        })
    return render(request, "handbook/roles.html", {"rows": rows, "sections": _sections()})
