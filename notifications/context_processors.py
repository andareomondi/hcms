from .services import unread_for


def notifications(request):
    """Bell badge and dropdown data, on every page, for the signed-in user only."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    qs = unread_for(user)
    return {
        "unread_notification_count": qs.count(),
        "recent_notifications": list(qs.order_by("-created_at")[:8]),
    }
