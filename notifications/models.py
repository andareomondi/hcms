import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

import rules


class Notification(models.Model):
    """One row per recipient, so each person has their own read state."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=40, choices=rules.notification_kind_choices, db_index=True)
    message = models.TextField()
    link = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "read_at"], name="notif_recipient_unread_idx")]

    def __str__(self):
        return f"{rules.notification_kind_label(self.kind)} to {self.recipient}"
