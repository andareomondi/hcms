"""
Read-only access to rules/rules.py. Code imports from here, not from rules.py directly,
so the shape of the data can change in one place.
"""
from datetime import datetime, timedelta

from django.utils import timezone

import copy
from pathlib import Path

from . import rules as _rules_module

_RULES_FILE = Path(__file__).with_name("rules.py")
_loaded_mtime = [None]


def _m():
    """The rules module. Reloaded when rules.py changes on disk, so every worker sees an edit."""
    try:
        mtime = _RULES_FILE.stat().st_mtime_ns
    except OSError:
        return _rules_module
    if mtime != _loaded_mtime[0]:
        # Execute the source directly. A cached .pyc can be stale when an edit lands in the same second.
        source = _RULES_FILE.read_text(encoding="utf-8")
        exec(compile(source, str(_RULES_FILE), "exec"), _rules_module.__dict__)
        _loaded_mtime[0] = mtime
    return _rules_module


def reload_rules():
    """Forces a reload after this process writes rules.py."""
    _loaded_mtime[0] = None
    return _m()


def current_section(name):
    """A copy of one rules section, safe to change before saving."""
    return copy.deepcopy(getattr(_m(), name))


def self_approval_allowed():
    """Maker-checker: whether the person who asked for a change may also approve it."""
    return bool(current_section("CHECKER")["self_approval_allowed"])


def editable_section_names():
    return list(_m().EDITABLE)


def editable_section(name):
    return _m().EDITABLE[name]
from .rules import Cap, DeptKind, LocKind, NotifKind, Role  # re-exported constants

__all__ = ["Cap", "DeptKind", "LocKind", "Role"]


def role_choices():
    return [(code, meta["label"]) for code, meta in _m().ROLES.items()]


def role_code(role):
    return _m().ROLES[role]["code"]


def role_label(role):
    return _m().ROLES[role]["label"]


def role_for_code(code):
    for role, meta in _m().ROLES.items():
        if meta["code"] == code:
            return role
    raise KeyError(code)


def requestable_roles():
    return [role for role, meta in _m().ROLES.items() if meta["requestable"]]


def capabilities_for(role):
    return set(_m().CAPABILITIES.get(role, []))


def role_allowed_in_department_kind(role, kind):
    return kind in _m().ROLE_DEPARTMENT_KINDS.get(role, [])


def department_kind_label(kind):
    return _m().DEPARTMENT_KINDS[kind]


def department_kind_choices():
    return list(_m().DEPARTMENT_KINDS.items())


def location_kind_choices():
    return [(code, meta["label"]) for code, meta in _m().LOCATION_KINDS.items()]


def suggested_capacity(kind):
    return _m().LOCATION_KINDS[kind]["suggested_capacity"]


def shift_max_hours():
    return _m().SHIFT["max_hours"]


def shift_min_rest_hours():
    return _m().SHIFT["min_rest_hours"]


def changelog_prefixes():
    return _m().CHANGELOG_PREFIXES


def standard_shift_hours():
    return _m().SHIFT["standard_hours"]


def max_locations_at_once():
    return _m().SHIFT["max_locations_at_once"]


def registration_open(now=None):
    """True only if an unexpired opening exists. Closed by default."""
    cfg = _m().REGISTRATION
    if not cfg["open"] or not cfg["opened_at"]:
        return False
    now = now or timezone.now()
    opened = datetime.fromisoformat(cfg["opened_at"])
    if timezone.is_naive(opened):
        opened = timezone.make_aware(opened)
    return now < opened + timedelta(hours=cfg["auto_close_hours"])


def notification_kind_choices():
    return list(_m().NOTIFICATION_KINDS)


def notification_kind_label(kind):
    return dict(_m().NOTIFICATION_KINDS).get(kind, kind)


def password_min_length():
    return _m().PASSWORD["min_length"]


def schedule(job_id):
    return dict(_m().SCHEDULE[job_id])


def schedule_setting(name):
    return _m().SCHEDULE[name]


def email_settings():
    return dict(_m().EMAIL)


def otp_minutes():
    return _m().EMAIL["otp_minutes"]


def charts_for(model_label):
    return list(_m().CHART_DECLARATIONS.get(model_label, []))


def declared_chart_ids():
    return {cid for ids in _m().CHART_DECLARATIONS.values() for cid in ids}


def declared_models():
    return set(_m().CHART_DECLARATIONS)


def superuser_only_sections():
    return set(_m().SUPERUSER_ONLY_SECTIONS)


def snapshot():
    """Every rule section as plain data, for the read-only rules page. Never writes."""
    return {name: getattr(_m(), name) for name in dir(_m()) if name.isupper()}



def role_catalogue():
    """Role definitions keyed by role code (label, code, requestable)."""
    return _m().ROLES


def role_department_kinds(role):
    """Department kinds a role may be placed in."""
    return list(_m().ROLE_DEPARTMENT_KINDS.get(role, []))


def patient_settings():
    """The PATIENTS section as a copy, read fresh so a change in the Settings page applies at once."""
    return current_section("PATIENTS")


def catalogue(name):
    """A plain catalogue from rules.py (sexes, identifier kinds, statuses, allergy lists)."""
    return copy.deepcopy(getattr(_m(), name))


def page_size():
    """Rows per page for every table. Capped at 30 whatever the Settings page holds."""
    return min(int(current_section("PAGINATION")["PAGE_SIZE"]), 30)


def encounter_types():
    return _m().ENCOUNTER_TYPES


def queue_priorities():
    return _m().QUEUE_PRIORITIES


def triage_vitals():
    return _m().TRIAGE_VITALS

