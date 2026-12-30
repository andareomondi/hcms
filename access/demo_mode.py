"""
Demo mode: a hidden, time-limited grant for one superuser. Created and revoked only from the terminal
(`manage.py demo_mode`). While active, the user holds every capability, including doctor-level ones.

Clinical and payment gates (admission by the assigned doctor, billing settled checks) are not bypassed here.
Every non-GET request made in demo mode is written to the audit log.
"""
import getpass
from datetime import timedelta

from django.utils import timezone

from core.audit import log_action

from .audit_actions import AuditAction
from .models import DemoModeGrant

MAX_HOURS = 48


class DemoModeError(Exception):
    pass


def _operator():
    try:
        return getpass.getuser()
    except Exception:
        return "unknown"


def active_grant(user):
    """The current grant for this user, or None. Expiry is checked on every call."""
    if user is None or not getattr(user, "is_authenticated", False) or not user.is_superuser or not user.is_active:
        return None
    return (DemoModeGrant.objects.filter(user=user, revoked_at__isnull=True, expires_at__gt=timezone.now())
            .order_by("-granted_at").first())


def is_active(user):
    return active_grant(user) is not None


def grant(user, hours=MAX_HOURS, operator=None):
    if not user.is_superuser:
        raise DemoModeError("Demo mode can only be granted to a superuser.")
    if not user.is_active:
        raise DemoModeError("The account is not active.")
    if not 1 <= hours <= MAX_HOURS:
        raise DemoModeError(f"Hours must be between 1 and {MAX_HOURS}.")
    operator = operator or _operator()
    now = timezone.now()
    # Only one grant at a time: a new grant replaces any earlier one and is audited.
    DemoModeGrant.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now, revoked_by=operator)
    row = DemoModeGrant.objects.create(user=user, expires_at=now + timedelta(hours=hours), granted_by=operator)
    log_action(user, AuditAction.DEMO_MODE_GRANTED, user,
               {"reason": f"Granted for {hours} hours by terminal user {operator}; expires {row.expires_at:%Y-%m-%d %H:%M} UTC."})
    return row


def revoke(user, operator=None):
    operator = operator or _operator()
    now = timezone.now()
    rows = DemoModeGrant.objects.filter(user=user, revoked_at__isnull=True, expires_at__gt=now)
    count = rows.update(revoked_at=now, revoked_by=operator)
    if count:
        log_action(user, AuditAction.DEMO_MODE_REVOKED, user, {"reason": f"Revoked by terminal user {operator}."})
    return count


class DemoModeAuditMiddleware:
    """Writes one audit row for every change (non-GET request) made while demo mode is active."""

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if request.method not in self.SAFE_METHODS and is_active(user):
            log_action(user, AuditAction.DEMO_MODE_ACTION, None,
                       {"reason": f"{request.method} {request.path} -> {response.status_code}"})
        return response
