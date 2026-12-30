from . import keys


def licence_banner(request):
    """A warning for admins in the last days before the licence expires."""
    if not keys.configured_public_key() or not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    status = keys.current_status()
    if status.state == keys.ACTIVE and status.message:
        return {"licence_banner": status.message}
    if status.state in (keys.GRACE, keys.READ_ONLY):
        return {"licence_banner": status.message}
    return {}
