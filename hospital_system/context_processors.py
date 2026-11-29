import rules
from staff.permissions import capabilities_for_user, primary_role_code

from .navigation import build_nav


def permissions(request):
    user = request.user
    if not user.is_authenticated:
        return {"caps": set(), "can_admin": False, "can_audit": False, "nav_groups": [], "primary_role_label": "",
                "show_trusted_device": False}
    caps = capabilities_for_user(user)
    profile = getattr(user, "staff_profile", None)
    role = primary_role_code(profile) if profile else None
    if role:
        label = rules.role_label(role)
    elif user.is_superuser:
        label = "System administrator"
    else:
        label = "Staff"
    return {
        "caps": caps,
        "can_admin": rules.Cap.DASHBOARD_ADMIN in caps,
        "can_audit": rules.Cap.AUDIT_VIEW in caps,
        "nav_groups": build_nav(request, caps),
        "primary_role_label": label,
        "show_trusted_device": False,  # the browser-trust check is not part of this version yet
    }
