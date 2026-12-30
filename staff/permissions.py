"""
The only place that answers "can this person do X?". Everything reads from
the role assignments that are current today, through the capability map in rules.
"""
from django.db.models import Q
from django.utils import timezone

import rules
from rules import Cap, Role


def _profile(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    try:
        return user.staff_profile
    except Exception:
        return None


def current_assignments(profile, today=None):
    today = today or timezone.localdate()
    return profile.role_assignments.filter(
        revoked_at__isnull=True, starts_on__lte=today,
    ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today))


def active_role_codes(profile, today=None):
    if profile is None:
        return []
    return list(current_assignments(profile, today).values_list("role", flat=True))


def primary_role_code(profile, today=None):
    """The first current role. Used for employee ID prefixes and audit snapshots."""
    roles = active_role_codes(profile, today)
    return roles[0] if roles else None


def _demo_active(user):
    from access.demo_mode import is_active
    return is_active(user)


def has_capability(user, capability):
    """
    A capability is granted by a current role. Superusers are not clinical users,
    so they receive only the administrative capabilities, never clinical or clocking ones.
    """
    if user is not None and getattr(user, "is_superuser", False) and capability in rules.capabilities_for(Role.ADMIN):
        return True
    if _demo_active(user):
        return True
    profile = _profile(user)
    for role in active_role_codes(profile):
        if capability in rules.capabilities_for(role):
            return True
    return False


def clocks_in(user):
    return has_capability(user, Cap.SHIFT_CLOCK)


def can_view_admin_dashboard(user):
    return has_capability(user, Cap.DASHBOARD_ADMIN)


def capabilities_for_user(user):
    """Every capability the user holds today. Superusers hold the administrative set only."""
    caps = set()
    profile = _profile(user)
    for role in active_role_codes(profile):
        caps |= rules.capabilities_for(role)
    if user is not None and getattr(user, "is_superuser", False):
        caps |= rules.capabilities_for(Role.ADMIN)
    if _demo_active(user):
        caps |= {value for name, value in vars(Cap).items() if not name.startswith("_") and isinstance(value, str)}
    return caps


def users_with_capability(capability):
    """Active users holding the capability through a current role. Administrative capabilities also include superusers."""
    from django.contrib.auth import get_user_model
    from .models import RoleAssignment

    User = get_user_model()
    roles = [r for r in vars(Role).values() if isinstance(r, str) and capability in rules.capabilities_for(r)]
    today = timezone.localdate()
    current = (RoleAssignment.objects.filter(role__in=roles, revoked_at__isnull=True, starts_on__lte=today)
               .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=today)))
    user_ids = set(current.values_list("staff__user_id", flat=True))
    if capability in rules.capabilities_for(Role.ADMIN):
        user_ids |= set(User.objects.filter(is_superuser=True).values_list("pk", flat=True))
    return User.objects.filter(pk__in=user_ids, is_active=True)
