from .permissions import _profile, active_role_codes
import rules


def capabilities(request):
    """Exposes the caller's current capabilities to templates as `caps`. Templates never check roles."""
    user = getattr(request, "user", None)
    caps = set()
    if user is not None and user.is_authenticated:
        for role in active_role_codes(_profile(user)):
            caps |= rules.capabilities_for(role)
        if user.is_superuser:
            caps |= set(rules.capabilities_for(rules.Role.ADMIN))
    return {"caps": caps, "can_admin": rules.Cap.DASHBOARD_ADMIN in caps}
