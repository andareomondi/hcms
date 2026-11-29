from django.utils import timezone

from .models import Notification


def notify(recipients, kind, message, link=""):
    """Writes one row per recipient. recipients is any iterable of users."""
    rows = [Notification(recipient=user, kind=kind, message=message, link=link) for user in recipients]
    if rows:
        Notification.objects.bulk_create(rows)
    return len(rows)


def unread_for(user):
    return Notification.objects.filter(recipient=user, read_at__isnull=True)


def mark_read(user, notification_id):
    unread_for(user).filter(pk=notification_id).update(read_at=timezone.now())


def mark_all_read(user):
    unread_for(user).update(read_at=timezone.now())
