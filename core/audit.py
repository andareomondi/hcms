"""The one way the system records a state change. Call log_action from every service."""
import logging

from .models import AuditEvent
from .ip_crypto import encrypt_ip

logger = logging.getLogger(__name__)


def _snapshot(actor):
    if actor is None:
        return {"user_id": None, "name": "system", "employee_id": "", "role": ""}
    profile = getattr(actor, "staff_profile", None) if getattr(actor, "is_authenticated", False) else None
    role = ""
    if profile is not None:
        from staff.permissions import primary_role_code
        role = primary_role_code(profile) or ""
    return {
        "user_id": getattr(actor, "pk", None),
        "name": actor.get_full_name() if hasattr(actor, "get_full_name") else str(actor),
        "employee_id": profile.employee_id if profile is not None else "",
        "role": role,
    }


def log_action(actor, action, target=None, detail=None):
    """Writes one audit row. If the write fails, superusers are alerted (a failed audit cannot audit itself)."""
    snap = _snapshot(actor)
    detail = dict(detail or {})
    if "ip" in detail:
        detail["ip"] = encrypt_ip(detail["ip"])
    try:
        return _create(snap, action, target, detail)
    except Exception:
        logger.exception("Audit write failed for %s", action)
        _alert_superusers(action)
        return None


def _create(snap, action, target, detail):
    return AuditEvent.objects.create(
        action=action,
        actor_user_id=snap["user_id"],
        actor_name=snap["name"],
        actor_employee_id=snap["employee_id"],
        actor_role=snap["role"],
        target_type=type(target).__name__ if target is not None else "",
        target_id=str(getattr(target, "pk", "")) if target is not None else "",
        detail=detail,
    )


def _alert_superusers(action):
    try:
        from django.contrib.auth import get_user_model
        from notifications.services import notify
        from rules import NotifKind
        notify(get_user_model().objects.filter(is_superuser=True, is_active=True),
               kind=NotifKind.SECURITY_ALERT,
               message=f"An audit write failed for '{action}'. Check the server log.")
    except Exception:  # never let the alert itself break the request
        logger.exception("Could not alert superusers about a failed audit write.")


def verify_chain():
    """Walks every audit row in order and recomputes its checksum. Returns (ok, first_bad_id or None)."""
    previous = ""
    for row in AuditEvent.objects.order_by("created_at", "id").iterator():
        if row.prev_checksum != previous or row.checksum != row.compute_checksum(row.prev_checksum):
            return False, str(row.pk)
        previous = row.checksum
    return True, None
