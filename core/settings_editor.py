"""Settings page: edits the editable sections of rules/rules.py. Saves immediately and is audited."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils import timezone

import rules
from rules import Cap, writer
from core.audit import log_action
from core.forms import TailwindFormMixin
from staff.permissions import has_capability


def _can_edit(user, section):
    if user.is_superuser:
        return True
    if rules.editable_section(section)["editable_by"] == "superuser":
        return False
    return has_capability(user, Cap.RULES_EDIT)


def _field(spec, initial):
    kind, label = spec["type"], spec["label"]
    help_text = spec.get("help", "")
    if kind == "int":
        return forms.IntegerField(label=label, min_value=spec["min"], max_value=spec["max"], initial=initial,
                                  help_text=help_text)
    if kind == "bool":
        return forms.BooleanField(label=label, required=False, initial=initial, help_text=help_text)
    if kind == "choice":
        return forms.ChoiceField(label=label, choices=[(c, c) for c in spec["choices"]], initial=initial)
    if kind == "email":
        return forms.EmailField(label=label, initial=initial)
    return forms.CharField(label=label, required=not spec.get("blank", False),
                           max_length=spec.get("max_length", 255), initial=initial)


def _form_class(section):
    spec = rules.editable_section(section)
    current = rules.current_section(section)
    attrs = {key: _field(field, current.get(key)) for key, field in spec["fields"].items()}
    return type(f"{section.title()}SettingsForm", (TailwindFormMixin, forms.Form), attrs)


def _cross_check(section, cleaned):
    if section == "EMAIL" and cleaned.get("mode") == "smtp" and not cleaned.get("relay_host", "").strip():
        return "Enter a relay host before choosing smtp delivery."
    return None


def _save(request, section, cleaned):
    changes = dict(cleaned)
    if section == "REGISTRATION" and changes.get("open") and not rules.current_section(section)["open"]:
        changes["opened_at"] = timezone.now().replace(microsecond=0).isoformat()
    before, after = writer.apply(section, changes)
    log_action(request.user, "rules.changed", None, {"section": section, "before": before, "after": after})


def can_open_settings(user):
    """True when the user can edit at least one rules section, so the settings page will open for them."""
    return any(_can_edit(user, name) for name in rules.editable_section_names())


@login_required(login_url="staff:login")
def settings_view(request):
    visible = [name for name in rules.editable_section_names() if _can_edit(request.user, name)]
    if not visible:
        raise PermissionDenied
    error = None
    posted = None
    if request.method == "POST":
        section = request.POST.get("section", "")
        if section not in visible:
            raise PermissionDenied
        posted = _form_class(section)(request.POST)
        if posted.is_valid():
            error = _cross_check(section, posted.cleaned_data)
            if error is None:
                _save(request, section, posted.cleaned_data)
                messages.success(request, f"{rules.editable_section(section)['label']} saved.")
                return redirect("core:settings")
    sections = []
    for name in visible:
        bound = posted is not None and request.POST.get("section") == name
        spec = rules.editable_section(name)
        sections.append({"name": name, "label": spec["label"],
                         "superuser_only": spec["editable_by"] == "superuser",
                         "form": posted if bound else _form_class(name)()})
    active = request.POST.get("section") if posted is not None else None
    if active not in visible:
        active = visible[0]
    return render(request, "core/settings.html", {
        "sections": sections, "error": error, "registration_open": rules.registration_open(),
        "active_section": active,
    })
