"""The one way the system records a state change. Call log_action from every service."""
from .models import AuditEvent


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
    snap = _snapshot(actor)
    return AuditEvent.objects.create(
        action=action,
        actor_user_id=snap["user_id"],
        actor_name=snap["name"],
        actor_employee_id=snap["employee_id"],
        actor_role=snap["role"],
        target_type=type(target).__name__ if target is not None else "",
        target_id=str(getattr(target, "pk", "")) if target is not None else "",
        detail=detail or {},
    )
