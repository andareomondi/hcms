from rules import NotifKind

from .services import unread_for


def notifications(request):
    """Bell badge and dropdown data, on every page, for the signed-in user only."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    qs = unread_for(user)
    recent = list(qs.order_by("-created_at")[:8])
    for row in recent:
        row.needs_ack = row.kind == NotifKind.CRITICAL_RESULT and row.acknowledged_at is None
    return {
        "unread_notification_count": qs.count(),
        "recent_notifications": recent,
    }
